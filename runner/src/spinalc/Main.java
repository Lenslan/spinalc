package spinalc;

import java.io.BufferedReader;
import java.io.IOException;
import java.net.URISyntaxException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.InvalidPathException;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.Properties;
import java.util.TreeSet;
import java.util.stream.Stream;

public final class Main {
    private static final String USAGE = """
            Usage: spinalc <source1.scala | dir1> [source2...] [options] [-- <app-args...>]

            Options:
              --main <ClassName>    Entry class/object name (auto-detected if unique)
              --out <dir>           Output working directory for generated RTL (default: .)
              --compile-only        Compile sources without executing entry class
              --no-cache            Force recompilation, bypassing cached classes
              --clean-cache         Remove cached build artifacts for sources (or all if no sources)
              --scalac-opt <opt>    Extra option passed to scalac (repeatable)
              --verbose             Print cache status and toolchain commands
              --version             Print bundled SpinalHDL, Scala, JDK versions and BUILD_ID
              -h, --help            Show this help message
            """;

    private static final class UsageException extends Exception {
        UsageException(String message) {
            super(message);
        }
    }

    public static void main(String[] args) {
        int code = run(args);
        System.exit(code);
    }

    public static int run(String[] args) {
        try {
            return execute(args);
        } catch (UsageException e) {
            System.err.println("spinalc: " + e.getMessage());
            return 2;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            System.err.println("spinalc error: interrupted");
            return 1;
        } catch (Exception e) {
            System.err.println("spinalc error: " + e.getMessage());
            return 1;
        }
    }

    private static int execute(String[] args) throws IOException, InterruptedException, UsageException {
        Path runtimeHome = resolveRuntimeHome();
        Properties manifest = loadManifest(runtimeHome);
        Path cacheRoot = resolveCacheRoot();

        List<String> inputPaths = new ArrayList<>();
        List<String> scalacOpts = new ArrayList<>();
        List<String> appArgs = new ArrayList<>();
        String mainClass = null;
        Path outDir = Path.of(".");
        boolean compileOnly = false;
        boolean noCache = false;
        boolean cleanCache = false;
        boolean verbose = false;
        boolean showVersion = false;
        boolean showHelp = false;

        boolean parsingOptions = true;
        for (int i = 0; i < args.length; i++) {
            String arg = args[i];
            if (!parsingOptions) {
                appArgs.add(arg);
                continue;
            }
            switch (arg) {
                case "--" -> parsingOptions = false;
                case "-h", "--help" -> showHelp = true;
                case "--version" -> showVersion = true;
                case "--compile-only" -> compileOnly = true;
                case "--no-cache" -> noCache = true;
                case "--clean-cache" -> cleanCache = true;
                case "--verbose" -> verbose = true;
                case "--main" -> {
                    if (i + 1 >= args.length) {
                        System.err.println("spinalc: --main requires a class name");
                        return 2;
                    }
                    String value = args[++i];
                    if (value.isBlank() || value.startsWith("-")) {
                        System.err.println("spinalc: invalid --main class name: " + value);
                        return 2;
                    }
                    mainClass = value;
                }
                case "--out" -> {
                    if (i + 1 >= args.length) {
                        System.err.println("spinalc: --out requires a directory path");
                        return 2;
                    }
                    String value = args[++i];
                    if (value.isBlank()) {
                        System.err.println("spinalc: --out requires a non-empty directory path");
                        return 2;
                    }
                    try {
                        outDir = Path.of(value);
                    } catch (InvalidPathException e) {
                        throw new UsageException("Invalid --out directory path: " + value);
                    }
                }
                case "--scalac-opt" -> {
                    if (i + 1 >= args.length) {
                        System.err.println("spinalc: --scalac-opt requires an argument");
                        return 2;
                    }
                    scalacOpts.add(args[++i]);
                }
                default -> {
                    if (arg.startsWith("-")) {
                        System.err.println("spinalc: unknown option: " + arg);
                        System.err.print(USAGE);
                        return 2;
                    }
                    inputPaths.add(arg);
                }
            }
        }

        if (showHelp) {
            System.out.print(USAGE);
            return 0;
        }
        if (showVersion) {
            System.out.println("spinalc (offline SpinalHDL compiler)");
            System.out.println("  SpinalHDL : " + manifest.getProperty("spinal_version", "unknown"));
            System.out.println("  Scala     : " + manifest.getProperty("scala_version", "unknown"));
            System.out.println("  JDK       : " + manifest.getProperty("jdk_version", "unknown"));
            System.out.println("  Target    : " + manifest.getProperty("target", "unknown"));
            System.out.println("  Build ID  : " + manifest.getProperty("build_id", "unknown"));
            return 0;
        }

        SourceCache cache = new SourceCache(cacheRoot);

        if (cleanCache && inputPaths.isEmpty()) {
            cache.cleanAll();
            System.out.println("[spinalc] Cleared all cached builds.");
            return 0;
        }

        if (inputPaths.isEmpty()) {
            System.err.println("spinalc: no source files or directories specified.");
            System.err.print(USAGE);
            return 2;
        }

        List<Path> sources = collectScalaSources(inputPaths);
        if (sources.isEmpty()) {
            System.err.println("spinalc: no .scala files found in specified inputs.");
            return 2;
        }

        if (cleanCache) {
            cache.cleanProject(sources);
            if (verbose) {
                System.err.println("[spinalc] Cleared project build cache.");
            }
        }

        String buildId = manifest.getProperty("build_id", "dev");
        Path projectCacheDir = cache.projectCacheDir(sources);
        String fingerprint = cache.computeFingerprint(buildId, scalacOpts, sources);
        ScalaToolchain toolchain = new ScalaToolchain(runtimeHome);

        if (!noCache && cache.isCacheHit(projectCacheDir, fingerprint)) {
            if (verbose) {
                System.err.println("[spinalc] Cache HIT (" + fingerprint.substring(0, 12) + "), skipping scalac.");
            }
        } else {
            if (verbose) {
                System.err.println("[spinalc] Cache MISS (" + fingerprint.substring(0, 12) + "), compiling...");
            }
            Path staging = cache.prepareStagingDir(projectCacheDir);
            boolean committed = false;
            try {
                int compileRc = toolchain.compile(sources, staging, scalacOpts, verbose);
                if (compileRc != 0) {
                    return compileRc;
                }
                cache.commitBuild(projectCacheDir, staging, fingerprint);
                committed = true;
            } finally {
                if (!committed) {
                    try {
                        SourceCache.deleteRecursively(staging);
                    } catch (IOException ignored) {
                    }
                }
            }
        }

        if (compileOnly) {
            return 0;
        }

        Path classesDir = cache.classesDir(projectCacheDir);
        String resolvedMain = mainClass;
        if (resolvedMain == null) {
            List<String> mains = MainClassFinder.findMainClasses(classesDir);
            if (mains.isEmpty()) {
                System.err.println("spinalc: no main class found in compiled sources.");
                System.err.println("Add an entry object (e.g. `object MyTopVerilog extends App { SpinalVerilog(new MyTop) }`) or pass --compile-only.");
                return 2;
            }
            if (mains.size() > 1) {
                System.err.println("spinalc: multiple main classes found; specify one with --main <ClassName>:");
                for (String m : mains) {
                    System.err.println("  - " + m);
                }
                return 2;
            }
            resolvedMain = mains.get(0);
            if (verbose) {
                System.err.println("[spinalc] Auto-detected main class: " + resolvedMain);
            }
        }

        return toolchain.runMain(classesDir, resolvedMain, outDir, appArgs, verbose);
    }

    static List<Path> collectScalaSources(List<String> rawInputs) throws IOException, UsageException {
        TreeSet<Path> result = new TreeSet<>(Comparator.comparing(Path::toString));
        for (String raw : rawInputs) {
            Path p;
            try {
                p = Path.of(raw);
            } catch (InvalidPathException e) {
                throw new UsageException("Invalid input path: " + raw);
            }
            if (!Files.exists(p)) {
                throw new UsageException("Input path does not exist: " + raw);
            }
            Path canonical = p.toRealPath();
            if (Files.isRegularFile(canonical)) {
                if (!canonical.getFileName().toString().endsWith(".scala")) {
                    throw new UsageException("Expected a .scala file or directory, got: " + raw);
                }
                result.add(canonical);
            } else if (Files.isDirectory(canonical)) {
                try (Stream<Path> walk = Files.walk(canonical)) {
                    walk.filter(f -> Files.isRegularFile(f) && f.getFileName().toString().endsWith(".scala"))
                            .forEach(f -> {
                                try {
                                    result.add(f.toRealPath());
                                } catch (IOException e) {
                                    result.add(f.toAbsolutePath().normalize());
                                }
                            });
                }
            }
        }
        return new ArrayList<>(result);
    }

    private static Path resolveRuntimeHome() {
        String prop = System.getProperty("spinalc.home");
        if (prop != null && !prop.isBlank()) {
            return Path.of(prop).toAbsolutePath().normalize();
        }
        try {
            Path jarPath = Path.of(Main.class.getProtectionDomain().getCodeSource().getLocation().toURI())
                    .toAbsolutePath()
                    .normalize();
            Path parent = jarPath.getParent();
            Path grandParent = parent == null ? null : parent.getParent();
            if (grandParent == null) {
                throw new IllegalStateException("Cannot resolve spinalc runtime home from " + jarPath);
            }
            return grandParent;
        } catch (URISyntaxException e) {
            throw new IllegalStateException("Cannot resolve spinalc runtime home", e);
        }
    }

    private static Path resolveCacheRoot() {
        String prop = System.getProperty("spinalc.cache");
        if (prop != null && !prop.isBlank()) {
            return Path.of(prop).toAbsolutePath().normalize();
        }
        String env = System.getenv("SPINALC_CACHE_DIR");
        if (env != null && !env.isBlank()) {
            return Path.of(env).toAbsolutePath().normalize();
        }
        boolean isWindows = System.getProperty("os.name", "").toLowerCase(Locale.ROOT).contains("win");
        if (isWindows) {
            String localAppData = System.getenv("LOCALAPPDATA");
            if (localAppData != null && !localAppData.isBlank()) {
                return Path.of(localAppData, "spinalc");
            }
        }
        String xdg = System.getenv("XDG_CACHE_HOME");
        if (xdg != null && !xdg.isBlank()) {
            return Path.of(xdg, "spinalc");
        }
        return Path.of(System.getProperty("user.home"), ".cache", "spinalc");
    }

    private static Properties loadManifest(Path runtimeHome) {
        Properties props = new Properties();
        Path mf = runtimeHome.resolve("manifest.properties");
        if (Files.isRegularFile(mf)) {
            try (BufferedReader reader = Files.newBufferedReader(mf, StandardCharsets.UTF_8)) {
                props.load(reader);
            } catch (IOException ignored) {
            }
        }
        return props;
    }
}

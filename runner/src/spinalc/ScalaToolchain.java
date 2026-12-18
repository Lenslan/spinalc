package spinalc;

import java.io.File;
import java.io.IOException;
import java.nio.charset.Charset;
import java.nio.charset.IllegalCharsetNameException;
import java.nio.charset.StandardCharsets;
import java.nio.charset.UnsupportedCharsetException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.TimeUnit;
import java.util.stream.Collectors;
import java.util.stream.Stream;

public final class ScalaToolchain {
    private final Path runtimeHome;

    public ScalaToolchain(Path runtimeHome) {
        this.runtimeHome = runtimeHome.toAbsolutePath().normalize();
    }

    public Path javaExecutable() {
        boolean isWindows = System.getProperty("os.name", "").toLowerCase(Locale.ROOT).contains("win");
        Path exe = runtimeHome.resolve("jre").resolve("bin").resolve(isWindows ? "java.exe" : "java");
        if (!Files.isRegularFile(exe)) {
            throw new IllegalStateException("Bundled java executable not found: " + exe);
        }
        return exe;
    }

    public List<Path> listJars(Path dir) throws IOException {
        if (!Files.isDirectory(dir)) {
            return List.of();
        }
        try (Stream<Path> s = Files.list(dir)) {
            return s.filter(p -> Files.isRegularFile(p) && p.getFileName().toString().endsWith(".jar"))
                    .sorted(Comparator.comparing(p -> p.getFileName().toString()))
                    .toList();
        }
    }

    public static Charset argFileCharset() {
        String nativeEnc = System.getProperty("native.encoding");
        if (nativeEnc != null && !nativeEnc.isBlank()) {
            try {
                return Charset.forName(nativeEnc);
            } catch (IllegalCharsetNameException | UnsupportedCharsetException ignored) {
            }
        }
        return StandardCharsets.UTF_8;
    }

    public static String quoteArgFileToken(String token) {
        boolean needsQuotes = token.isEmpty();
        if (!needsQuotes) {
            for (int i = 0; i < token.length(); i++) {
                char c = token.charAt(i);
                if (Character.isWhitespace(c)
                        || c == '\r'
                        || c == '\n'
                        || c == '"'
                        || c == '\''
                        || c == '\\'
                        || c == '#') {
                    needsQuotes = true;
                    break;
                }
            }
        }
        if (!needsQuotes) {
            return token;
        }
        StringBuilder sb = new StringBuilder(token.length() + 4);
        sb.append('"');
        for (int i = 0; i < token.length(); i++) {
            char c = token.charAt(i);
            switch (c) {
                case '\\' -> sb.append("\\\\");
                case '"' -> sb.append("\\\"");
                case '\n' -> sb.append("\\n");
                case '\r' -> sb.append("\\r");
                case '\t' -> sb.append("\\t");
                case '\f' -> sb.append("\\f");
                default -> sb.append(c);
            }
        }
        sb.append('"');
        return sb.toString();
    }

    public static Path writeArgFile(String prefix, List<String> args) throws IOException {
        Path tmp = Files.createTempFile(prefix, ".args");
        String content = args.stream()
                .map(ScalaToolchain::quoteArgFileToken)
                .collect(Collectors.joining(System.lineSeparator())) + System.lineSeparator();
        Files.writeString(tmp, content, argFileCharset());
        return tmp;
    }

    public int compile(
            List<Path> sources,
            Path outputClassesDir,
            List<String> extraScalacOpts,
            boolean verbose) throws IOException, InterruptedException {
        List<Path> runtimeJars = listJars(runtimeHome.resolve("libs").resolve("runtime"));
        List<Path> compilerJars = listJars(runtimeHome.resolve("libs").resolve("compiler"));
        List<Path> pluginJars = listJars(runtimeHome.resolve("libs").resolve("plugins"));

        if (runtimeJars.isEmpty()) {
            throw new IllegalStateException("SpinalHDL runtime JARs missing from runtime libs/runtime");
        }
        if (compilerJars.isEmpty()) {
            throw new IllegalStateException("Scala compiler JARs missing from runtime libs/compiler");
        }
        if (pluginJars.isEmpty()) {
            throw new IllegalStateException("SpinalHDL idsl-plugin JAR missing from runtime libs/plugins");
        }

        List<Path> compilerJvmCp = new ArrayList<>();
        compilerJvmCp.addAll(compilerJars);
        compilerJvmCp.addAll(runtimeJars);

        List<String> allArgs = new ArrayList<>();
        allArgs.add("-classpath");
        allArgs.add(joinClasspath(compilerJvmCp));
        allArgs.add("scala.tools.nsc.Main");
        allArgs.add("-classpath");
        allArgs.add(joinClasspath(runtimeJars));
        for (Path plugin : pluginJars) {
            allArgs.add("-Xplugin:" + plugin.toAbsolutePath());
        }
        allArgs.add("-encoding");
        allArgs.add("UTF-8");
        allArgs.add("-language:reflectiveCalls");
        allArgs.add("-Ymacro-annotations");
        allArgs.add("-d");
        allArgs.add(outputClassesDir.toAbsolutePath().toString());
        allArgs.addAll(extraScalacOpts);
        for (Path src : sources) {
            allArgs.add(src.toAbsolutePath().toString());
        }

        Path compileArgFile = writeArgFile("spinalc-compile-", allArgs);
        try {
            List<String> cmd = List.of(
                    javaExecutable().toString(),
                    "@" + compileArgFile.toAbsolutePath()
            );
            if (verbose) {
                System.err.println("[spinalc] Compiling " + sources.size() + " file(s) with scalac...");
                System.err.println("[spinalc] Classpath: " + joinClasspath(compilerJvmCp));
                System.err.println("[spinalc] Runtime classpath: " + joinClasspath(runtimeJars));
                System.err.println("[spinalc] Plugins: " + joinClasspath(pluginJars));
                System.err.println("[spinalc] Command: " + String.join(" ", cmd));
            }
            ProcessBuilder pb = new ProcessBuilder(cmd);
            pb.inheritIO();
            return runChildProcess(pb);
        } finally {
            Files.deleteIfExists(compileArgFile);
        }
    }

    public int runMain(
            Path classesDir,
            String mainClass,
            Path workDir,
            List<String> appArgs,
            boolean verbose) throws IOException, InterruptedException {
        Files.createDirectories(workDir);
        List<Path> runtimeJars = listJars(runtimeHome.resolve("libs").resolve("runtime"));
        List<Path> fullCp = new ArrayList<>();
        fullCp.add(classesDir.toAbsolutePath());
        fullCp.addAll(runtimeJars);

        List<String> jvmArgs = new ArrayList<>();
        jvmArgs.add("-classpath");
        jvmArgs.add(joinClasspath(fullCp));
        jvmArgs.add(mainClass);
        jvmArgs.addAll(appArgs);

        Path runArgFile = writeArgFile("spinalc-run-", jvmArgs);
        try {
            List<String> cmd = List.of(
                    javaExecutable().toString(),
                    "@" + runArgFile.toAbsolutePath()
            );
            if (verbose) {
                System.err.println("[spinalc] Running " + mainClass + " in " + workDir.toAbsolutePath());
                System.err.println("[spinalc] Classpath: " + joinClasspath(fullCp));
                System.err.println("[spinalc] Command: " + String.join(" ", cmd));
            }
            ProcessBuilder pb = new ProcessBuilder(cmd);
            pb.directory(workDir.toFile());
            pb.inheritIO();
            return runChildProcess(pb);
        } finally {
            Files.deleteIfExists(runArgFile);
        }
    }

    private static int runChildProcess(ProcessBuilder pb) throws IOException, InterruptedException {
        Process proc = pb.start();
        try {
            return proc.waitFor();
        } catch (InterruptedException e) {
            proc.destroyForcibly();
            try {
                proc.waitFor(5, TimeUnit.SECONDS);
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
            }
            throw e;
        }
    }

    private static String joinClasspath(List<Path> entries) {
        return entries.stream()
                .map(p -> p.toAbsolutePath().toString())
                .collect(Collectors.joining(File.pathSeparator));
    }
}

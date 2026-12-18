package spinalc;

import java.io.IOException;
import java.io.InputStream;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HexFormat;
import java.util.List;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;

public final class SourceCache {
    private static final String FINGERPRINT_FILE = "fingerprint.txt";
    private static final String CLASSES_DIR = "classes";
    private static final AtomicLong SEQ = new AtomicLong();
    private static final ConcurrentHashMap<Path, Object> IN_JVM_LOCKS = new ConcurrentHashMap<>();

    private final Path buildsRoot;

    public SourceCache(Path cacheRoot) {
        this.buildsRoot = cacheRoot.resolve("builds");
    }

    public Path projectCacheDir(List<Path> sortedCanonicalSources) {
        String key = computeSourceSetKey(sortedCanonicalSources);
        return buildsRoot.resolve(key);
    }

    public String computeSourceSetKey(List<Path> sortedCanonicalSources) {
        MessageDigest md = sha256();
        for (Path p : sortedCanonicalSources) {
            md.update(p.toString().getBytes(StandardCharsets.UTF_8));
            md.update((byte) '\n');
        }
        return HexFormat.of().formatHex(md.digest()).substring(0, 16);
    }

    public String computeFingerprint(
            String buildId,
            List<String> scalacOpts,
            List<Path> sortedCanonicalSources) throws IOException {
        MessageDigest md = sha256();
        md.update(("build_id=" + buildId + "\n").getBytes(StandardCharsets.UTF_8));
        List<String> sortedOpts = new ArrayList<>(scalacOpts);
        Collections.sort(sortedOpts);
        for (String opt : sortedOpts) {
            md.update(("opt=" + opt + "\n").getBytes(StandardCharsets.UTF_8));
        }
        byte[] buf = new byte[65536];
        for (Path src : sortedCanonicalSources) {
            md.update(src.toString().getBytes(StandardCharsets.UTF_8));
            md.update((byte) 0);
            MessageDigest fileMd = sha256();
            try (InputStream in = Files.newInputStream(src)) {
                int n;
                while ((n = in.read(buf)) != -1) {
                    fileMd.update(buf, 0, n);
                }
            }
            md.update(HexFormat.of().formatHex(fileMd.digest()).getBytes(StandardCharsets.UTF_8));
            md.update((byte) '\n');
        }
        return HexFormat.of().formatHex(md.digest());
    }

    public boolean isCacheHit(Path projectDir, String expectedFingerprint) {
        Path fpFile = projectDir.resolve(FINGERPRINT_FILE);
        Path classesDir = projectDir.resolve(CLASSES_DIR);
        if (!Files.isRegularFile(fpFile) || !Files.isDirectory(classesDir)) {
            return false;
        }
        try {
            String stored = Files.readString(fpFile, StandardCharsets.UTF_8).trim();
            return expectedFingerprint.equals(stored);
        } catch (IOException e) {
            return false;
        }
    }

    public Path classesDir(Path projectDir) {
        return projectDir.resolve(CLASSES_DIR);
    }

    public Path prepareStagingDir(Path projectDir) throws IOException {
        Files.createDirectories(projectDir);
        long pid = ProcessHandle.current().pid();
        Path staging = projectDir.resolve("classes.tmp." + pid + "." + System.nanoTime() + "." + SEQ.incrementAndGet());
        deleteRecursively(staging);
        Files.createDirectories(staging);
        return staging;
    }

    public void commitBuild(Path projectDir, Path stagingDir, String fingerprint) throws IOException {
        Files.createDirectories(buildsRoot);
        Files.createDirectories(projectDir);

        Path lockFile = buildsRoot.resolve(projectDir.getFileName().toString() + ".lock").toAbsolutePath().normalize();
        Object jvmLock = IN_JVM_LOCKS.computeIfAbsent(lockFile, k -> new Object());

        synchronized (jvmLock) {
            try (FileChannel channel = FileChannel.open(
                    lockFile,
                    StandardOpenOption.CREATE,
                    StandardOpenOption.WRITE);
                 FileLock ignoredLock = channel.lock()) {
                commitBuildLocked(projectDir, stagingDir, fingerprint);
            }
        }
    }

    private void commitBuildLocked(Path projectDir, Path stagingDir, String fingerprint) throws IOException {
        Path targetClasses = projectDir.resolve(CLASSES_DIR);
        Path oldBackup = projectDir.resolve(
                "classes.old." + ProcessHandle.current().pid() + "." + System.nanoTime() + "." + SEQ.incrementAndGet());
        Path fpFile = projectDir.resolve(FINGERPRINT_FILE);

        String previousFingerprint = null;
        if (Files.isRegularFile(fpFile)) {
            try {
                previousFingerprint = Files.readString(fpFile, StandardCharsets.UTF_8);
            } catch (IOException ignored) {
            }
        }

        // Invalidate fingerprint first so an interrupted swap is never mistaken for a valid hit
        Files.deleteIfExists(fpFile);

        boolean hadOld = Files.exists(targetClasses, LinkOption.NOFOLLOW_LINKS);
        boolean movedOld = false;
        try {
            if (hadOld) {
                Files.move(targetClasses, oldBackup, StandardCopyOption.REPLACE_EXISTING);
                movedOld = true;
            }
            Files.move(stagingDir, targetClasses, StandardCopyOption.REPLACE_EXISTING);
            writeFileAtomically(fpFile, fingerprint + "\n");
        } catch (IOException e) {
            if (movedOld
                    && Files.exists(oldBackup, LinkOption.NOFOLLOW_LINKS)
                    && !Files.exists(targetClasses, LinkOption.NOFOLLOW_LINKS)) {
                try {
                    Files.move(oldBackup, targetClasses, StandardCopyOption.REPLACE_EXISTING);
                    if (previousFingerprint != null) {
                        writeFileAtomically(fpFile, previousFingerprint);
                    }
                } catch (IOException ignored) {
                }
            } else if (!movedOld
                    && hadOld
                    && Files.exists(targetClasses, LinkOption.NOFOLLOW_LINKS)
                    && previousFingerprint != null) {
                try {
                    writeFileAtomically(fpFile, previousFingerprint);
                } catch (IOException ignored) {
                }
            }
            throw e;
        } finally {
            try {
                deleteRecursively(oldBackup);
            } catch (IOException ignored) {
            }
        }
    }

    private static void writeFileAtomically(Path targetFile, String content) throws IOException {
        Path parent = targetFile.getParent();
        Path tmp = parent.resolve(
                targetFile.getFileName().toString()
                        + ".tmp."
                        + ProcessHandle.current().pid()
                        + "."
                        + System.nanoTime()
                        + "."
                        + SEQ.incrementAndGet());
        try {
            Files.writeString(tmp, content, StandardCharsets.UTF_8);
            try {
                Files.move(tmp, targetFile, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            } catch (AtomicMoveNotSupportedException e) {
                Files.move(tmp, targetFile, StandardCopyOption.REPLACE_EXISTING);
            }
        } catch (IOException e) {
            try {
                Files.deleteIfExists(tmp);
            } catch (IOException ignored) {
            }
            throw e;
        }
    }

    public void cleanProject(List<Path> sortedCanonicalSources) throws IOException {
        deleteRecursively(projectCacheDir(sortedCanonicalSources));
    }

    public void cleanAll() throws IOException {
        deleteRecursively(buildsRoot);
    }

    public static void deleteRecursively(Path path) throws IOException {
        if (path == null || !Files.exists(path, LinkOption.NOFOLLOW_LINKS)) {
            return;
        }
        Files.walkFileTree(path, new SimpleFileVisitor<>() {
            @Override
            public FileVisitResult visitFile(Path file, BasicFileAttributes attrs) throws IOException {
                Files.deleteIfExists(file);
                return FileVisitResult.CONTINUE;
            }

            @Override
            public FileVisitResult postVisitDirectory(Path dir, IOException exc) throws IOException {
                if (exc != null) {
                    throw exc;
                }
                Files.deleteIfExists(dir);
                return FileVisitResult.CONTINUE;
            }
        });
    }

    private static MessageDigest sha256() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }
}

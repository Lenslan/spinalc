import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from builder.jdk import (
    detect_host_arch,
    detect_host_os,
    ensure_jdk,
    jdk_tool,
    resolve_pinned_jdk_release,
)
from builder.packager import compile_runner_jar

REPO_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = REPO_ROOT / ".build-cache"
RUNNER_SRC = REPO_ROOT / "runner" / "src"


class TestJavaRunner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        host_os = detect_host_os()
        host_arch = detect_host_arch()
        release = resolve_pinned_jdk_release(21, host_os=host_os)
        cls.host_jdk = ensure_jdk(CACHE_DIR, release, target_os=host_os, arch=host_arch)
        cls.java_exe = jdk_tool(cls.host_jdk, "java")
        cls.javac_exe = jdk_tool(cls.host_jdk, "javac")
        cls._jar_tmp_dir = Path(tempfile.mkdtemp(prefix="spinalc-runner-test-"))
        cls.runner_jar = cls._jar_tmp_dir / "spinalc-runner.jar"
        compile_runner_jar(cls.host_jdk, RUNNER_SRC, cls.runner_jar)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "_jar_tmp_dir") and cls._jar_tmp_dir.exists():
            shutil.rmtree(cls._jar_tmp_dir, ignore_errors=True)

    def _compile_and_run_harness(
        self,
        root: Path,
        class_name: str,
        java_source: str,
        extra_args: list[str] | None = None,
        jvm_props: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess:
        src_file = root / f"{class_name}.java"
        src_file.write_text(java_source, encoding="utf-8")
        cls_dir = root / f"{class_name}_classes"
        cls_dir.mkdir(parents=True, exist_ok=True)
        compile_proc = subprocess.run(
            [
                str(self.javac_exe),
                "--release",
                "21",
                "-encoding",
                "UTF-8",
                "-cp",
                str(self.runner_jar),
                "-d",
                str(cls_dir),
                str(src_file),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(
            compile_proc.returncode,
            0,
            f"Harness javac failed:\nSTDOUT:\n{compile_proc.stdout}\nSTDERR:\n{compile_proc.stderr}",
        )

        cp = f"{cls_dir}{os.pathsep}{self.runner_jar}"
        cmd = [str(self.java_exe)]
        for k, v in (jvm_props or {}).items():
            cmd.append(f"-D{k}={v}")
        cmd.extend(["-cp", cp, class_name, *(extra_args or [])])
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def test_quote_argfile_token_and_jvm_argfile_roundtrip(self):
        harness_src = r"""
        import spinalc.ScalaToolchain;
        import java.nio.charset.Charset;
        import java.nio.charset.CharsetEncoder;
        import java.nio.charset.StandardCharsets;
        import java.nio.file.*;
        import java.util.*;

        public class ArgFileTest {
            public static void main(String[] args) throws Exception {
                if (args.length > 0 && "--echo".equals(args[0])) {
                    for (int i = 1; i < args.length; i++) {
                        System.out.println("ARG[" + (i - 1) + "]=" + args[i].replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t"));
                    }
                    return;
                }

                // 1. Plain token
                assertEq("simple.scala", ScalaToolchain.quoteArgFileToken("simple.scala"), "plain");

                // 2. Spaces
                assertEq("\"my dir/Top.scala\"", ScalaToolchain.quoteArgFileToken("my dir/Top.scala"), "spaces");

                // 3. Windows backslashes
                assertEq("\"C:\\\\work\\\\Top.scala\"", ScalaToolchain.quoteArgFileToken("C:\\work\\Top.scala"), "backslashes");

                // 4. Spaces + backslashes + double quotes
                assertEq(
                    "\"C:\\\\my dir\\\\Top \\\"1\\\".scala\"",
                    ScalaToolchain.quoteArgFileToken("C:\\my dir\\Top \"1\".scala"),
                    "mixed-quotes"
                );

                // 5. Single quote
                assertEq("\"it's.scala\"", ScalaToolchain.quoteArgFileToken("it's.scala"), "single-quote");

                // 6. Hash character (comment start in @argfile if unquoted)
                assertEq("\"foo#bar.scala\"", ScalaToolchain.quoteArgFileToken("foo#bar.scala"), "hash");

                // 7. Empty string
                assertEq("\"\"", ScalaToolchain.quoteArgFileToken(""), "empty");

                // 8. Newline and carriage return escaping
                assertEq("\"a\\nb\"", ScalaToolchain.quoteArgFileToken("a\nb"), "newline");
                assertEq("\"a\\rb\"", ScalaToolchain.quoteArgFileToken("a\rb"), "cr");

                // 9. Round-trip through real Java 21 @argfile parser (using native.encoding)
                String javaExe = args[0];
                String cp = args[1];
                List<String> payloads = new ArrayList<>(List.of(
                    "plain.scala",
                    "dir with spaces/My Top.scala",
                    "C:\\Users\\dev\\Top \"1\".scala",
                    "it's#comment",
                    "",
                    "a\tb",
                    "line1\nline2",
                    "cr1\rcr2"
                ));

                Charset argCharset = ScalaToolchain.argFileCharset();
                CharsetEncoder enc = argCharset.newEncoder();
                for (String candidate : List.of("中文路径/Top.scala", "café/Top.scala", "über/Top.scala")) {
                    if (enc.canEncode(candidate)) {
                        payloads.add(candidate);
                        break;
                    }
                }

                List<String> jvmArgs = new ArrayList<>();
                jvmArgs.add("-Dstdout.encoding=UTF-8");
                jvmArgs.add("-cp");
                jvmArgs.add(cp);
                jvmArgs.add("ArgFileTest");
                jvmArgs.add("--echo");
                jvmArgs.addAll(payloads);

                Path argFile = ScalaToolchain.writeArgFile("spinalc-test-", jvmArgs);
                try {
                    Process proc = new ProcessBuilder(javaExe, "@" + argFile.toAbsolutePath())
                        .redirectErrorStream(true)
                        .start();
                    String output = new String(proc.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
                    int rc = proc.waitFor();
                    if (rc != 0) {
                        throw new AssertionError("Child java @argfile exited " + rc + ":\n" + output);
                    }
                    String[] lines = output.replace("\r\n", "\n").split("\n");
                    if (lines.length != payloads.size()) {
                        throw new AssertionError("Expected " + payloads.size() + " echoed args, got " + lines.length + ":\n" + output);
                    }
                    for (int i = 0; i < payloads.size(); i++) {
                        String expected = "ARG[" + i + "]=" + payloads.get(i).replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t");
                        assertEq(expected, lines[i], "roundtrip[" + i + "]");
                    }
                } finally {
                    Files.deleteIfExists(argFile);
                }

                System.out.println("ARGFILE_TEST_OK");
            }

            private static void assertEq(String expected, String actual, String label) {
                if (!Objects.equals(expected, actual)) {
                    throw new AssertionError(label + ": expected <" + expected + "> but got <" + actual + ">");
                }
            }
        }
        """
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cls_dir = root / "ArgFileTest_classes"
            cp = f"{cls_dir}{os.pathsep}{self.runner_jar}"
            proc = self._compile_and_run_harness(
                root, "ArgFileTest", harness_src, extra_args=[str(self.java_exe), cp]
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ARGFILE_TEST_OK", proc.stdout)

    def test_source_cache_lifecycle_invalidation_rollback_and_clean(self):
        harness_src = r"""
        import spinalc.SourceCache;
        import java.io.IOException;
        import java.nio.file.*;
        import java.util.*;

        public class SourceCacheTest {
            public static void main(String[] args) throws Exception {
                Path tmp = Path.of(args[0]);
                Files.createDirectories(tmp);

                Path cacheRoot = tmp.resolve("cache");
                SourceCache cache = new SourceCache(cacheRoot);

                Path srcA = tmp.resolve("A.scala");
                Path srcB = tmp.resolve("B.scala");
                Files.writeString(srcA, "object A {}");
                Files.writeString(srcB, "object B {}");
                List<Path> sourcesA = List.of(srcA.toRealPath());
                List<Path> sourcesB = List.of(srcB.toRealPath());

                // 1. Key format (16 hex chars) and determinism
                String key1 = cache.computeSourceSetKey(sourcesA);
                String key2 = cache.computeSourceSetKey(sourcesA);
                if (!key1.equals(key2) || !key1.matches("^[0-9a-f]{16}$")) {
                    throw new AssertionError("Bad sourceSetKey: " + key1);
                }

                // 2. Cache miss -> prepareStagingDir -> commitBuild -> cache hit
                Path projA = cache.projectCacheDir(sourcesA);
                String fp1 = cache.computeFingerprint("build-1", List.of("-deprecation"), sourcesA);
                if (cache.isCacheHit(projA, fp1)) {
                    throw new AssertionError("Expected initial cache miss");
                }

                Path staging1 = cache.prepareStagingDir(projA);
                Files.writeString(staging1.resolve("A.class"), "v1-bytecode");
                cache.commitBuild(projA, staging1, fp1);
                if (!cache.isCacheHit(projA, fp1)) {
                    throw new AssertionError("Expected cache hit after commitBuild");
                }
                if (Files.exists(staging1)) {
                    throw new AssertionError("Staging dir should have been moved");
                }
                if (!"v1-bytecode".equals(Files.readString(cache.classesDir(projA).resolve("A.class")))) {
                    throw new AssertionError("Committed class content mismatch");
                }

                // 3. Simulated failed compile leaves previous valid cache untouched
                Path failedStaging = cache.prepareStagingDir(projA);
                Files.writeString(failedStaging.resolve("Partial.class"), "broken");
                SourceCache.deleteRecursively(failedStaging);
                if (!cache.isCacheHit(projA, fp1)) {
                    throw new AssertionError("Failed compile should not corrupt previous valid cache");
                }
                if (!"v1-bytecode".equals(Files.readString(cache.classesDir(projA).resolve("A.class")))) {
                    throw new AssertionError("Previous valid classes should remain intact");
                }

                // 4. Failed commitBuild rolls back old classes and fingerprint
                Path missingStaging = projA.resolve("does-not-exist-staging");
                boolean threw = false;
                try {
                    cache.commitBuild(projA, missingStaging, "new-fp");
                } catch (IOException expected) {
                    threw = true;
                }
                if (!threw) {
                    throw new AssertionError("Expected IOException when staging dir is missing");
                }
                if (!cache.isCacheHit(projA, fp1)) {
                    throw new AssertionError("Rollback should restore previous valid cache hit");
                }
                if (!"v1-bytecode".equals(Files.readString(cache.classesDir(projA).resolve("A.class")))) {
                    throw new AssertionError("Rollback should restore previous classes content");
                }

                // 5. scalac-opt change invalidates cache; reordered identical flags yield same fingerprint
                String fpOptChanged = cache.computeFingerprint("build-1", List.of("-feature"), sourcesA);
                if (fp1.equals(fpOptChanged)) {
                    throw new AssertionError("Expected fingerprint change when scalac-opt changes");
                }
                if (cache.isCacheHit(projA, fpOptChanged)) {
                    throw new AssertionError("Expected cache miss when scalac-opt changes");
                }
                String fpOrderA = cache.computeFingerprint("build-1", List.of("-deprecation", "-feature"), sourcesA);
                String fpOrderB = cache.computeFingerprint("build-1", List.of("-feature", "-deprecation"), sourcesA);
                if (!fpOrderA.equals(fpOrderB)) {
                    throw new AssertionError("Reordered identical scalac-opt flags should produce same fingerprint");
                }

                // 6. buildId change invalidates cache
                String fpBuildChanged = cache.computeFingerprint("build-2", List.of("-deprecation"), sourcesA);
                if (fp1.equals(fpBuildChanged) || cache.isCacheHit(projA, fpBuildChanged)) {
                    throw new AssertionError("Expected cache miss when buildId changes");
                }

                // 7. Source file edit invalidates cache, and re-commit replaces old classes
                Files.writeString(srcA, "object A { val x = 42 }");
                String fpEdited = cache.computeFingerprint("build-1", List.of("-deprecation"), sourcesA);
                if (fp1.equals(fpEdited) || cache.isCacheHit(projA, fpEdited)) {
                    throw new AssertionError("Expected cache miss after editing source file");
                }
                Path staging2 = cache.prepareStagingDir(projA);
                Files.writeString(staging2.resolve("A.class"), "v2-bytecode");
                cache.commitBuild(projA, staging2, fpEdited);
                if (!cache.isCacheHit(projA, fpEdited)) {
                    throw new AssertionError("Expected cache hit after second commit");
                }
                if (!"v2-bytecode".equals(Files.readString(cache.classesDir(projA).resolve("A.class")))) {
                    throw new AssertionError("Second commit did not replace classes");
                }

                // 8. Concurrent commitBuild calls serialize cleanly and leave consistent classes/ + fingerprint.txt
                int numThreads = 6;
                List<Throwable> errors = Collections.synchronizedList(new ArrayList<>());
                java.util.concurrent.CountDownLatch startGate = new java.util.concurrent.CountDownLatch(1);
                List<Thread> threads = new ArrayList<>();
                for (int t = 0; t < numThreads; t++) {
                    final int idx = t;
                    Thread th = new Thread(() -> {
                        try {
                            startGate.await();
                            String fpT = "concurrent-fp-" + idx;
                            Path st = cache.prepareStagingDir(projA);
                            Files.writeString(st.resolve("Version.txt"), fpT);
                            cache.commitBuild(projA, st, fpT);
                        } catch (Throwable ex) {
                            errors.add(ex);
                        }
                    });
                    threads.add(th);
                    th.start();
                }
                startGate.countDown();
                for (Thread th : threads) {
                    th.join();
                }
                if (!errors.isEmpty()) {
                    throw new AssertionError("Concurrent commitBuild failed: " + errors.get(0), errors.get(0));
                }
                String finalFp = Files.readString(projA.resolve("fingerprint.txt")).trim();
                String finalVer = Files.readString(cache.classesDir(projA).resolve("Version.txt")).trim();
                if (!finalFp.equals(finalVer) || !cache.isCacheHit(projA, finalFp)) {
                    throw new AssertionError("Inconsistent state after concurrent commits: fp=" + finalFp + ", ver=" + finalVer);
                }

                // 9. Commit a second project B, test cleanProject(A) only removes A
                Path projB = cache.projectCacheDir(sourcesB);
                String fpB = cache.computeFingerprint("build-1", List.of(), sourcesB);
                Path stagingB = cache.prepareStagingDir(projB);
                Files.writeString(stagingB.resolve("B.class"), "b-bytecode");
                cache.commitBuild(projB, stagingB, fpB);

                cache.cleanProject(sourcesA);
                if (Files.exists(projA)) {
                    throw new AssertionError("cleanProject should delete projA");
                }
                if (!cache.isCacheHit(projB, fpB)) {
                    throw new AssertionError("cleanProject(A) must not affect projB");
                }

                // 10. cleanAll removes all builds
                cache.cleanAll();
                if (Files.exists(cacheRoot.resolve("builds"))) {
                    throw new AssertionError("cleanAll should delete builds root");
                }

                System.out.println("SOURCE_CACHE_TEST_OK");
            }
        }
        """
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proc = self._compile_and_run_harness(
                root, "SourceCacheTest", harness_src, extra_args=[str(root / "work")]
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("SOURCE_CACHE_TEST_OK", proc.stdout)

    def test_main_class_finder_bytecode_scanner(self):
        sample_classes = {
            "pkg/ExplicitMain.java": """
                package pkg;
                public class ExplicitMain {
                    static {
                        if (true) {
                            throw new RuntimeException("MUST NOT RUN CLINIT");
                        }
                    }
                    public static void main(String[] args) {}
                }
            """,
            "pkg/AppMain.java": """
                package pkg;
                public class AppMain {
                    public static void main(String[] args) {}
                }
            """,
            "pkg/AppMain$.java": """
                package pkg;
                public class AppMain$ {
                    public static void main(String[] args) {}
                }
            """,
            "pkg/SoloModule$.java": """
                package pkg;
                public class SoloModule$ {
                    public static void main(String[] args) {}
                }
            """,
            "pkg/HelperOnly.java": """
                package pkg;
                public class HelperOnly {
                    public void main(String[] args) {}
                }
            """,
            "pkg/WrongMains.java": """
                package pkg;
                public class WrongMains {
                    private static void main(String[] args) {}
                    public static void main(int x) {}
                    public static int main(String arg) { return 0; }
                }
            """,
            "pkg/RichConstantPoolMain.java": """
                package pkg;
                import java.io.Serializable;
                public class RichConstantPoolMain implements Runnable, Serializable {
                    private static final long BIG_LONG = 0x123456789ABCDEF0L;
                    private static final double BIG_DOUBLE = 3.141592653589793d;
                    private static final float BIG_FLOAT = 2.71828f;
                    private static final int BIG_INT = 987654321;
                    private static final String LABEL = "hello";
                    @Override public void run() {}
                    public static void main(String[] args) {
                        Runnable r = () -> System.out.println(BIG_LONG + BIG_DOUBLE + BIG_FLOAT + BIG_INT + LABEL);
                        r.run();
                    }
                }
            """,
        }

        harness_src = r"""
        import spinalc.MainClassFinder;
        import java.nio.file.*;
        import java.util.*;

        public class MainFinderTest {
            public static void main(String[] args) throws Exception {
                Path classesDir = Path.of(args[0]);
                Path emptyDir = Path.of(args[1]);
                Path missingDir = Path.of(args[2]);

                List<String> mains = MainClassFinder.findMainClasses(classesDir);
                List<String> expected = List.of(
                    "pkg.AppMain",
                    "pkg.ExplicitMain",
                    "pkg.RichConstantPoolMain",
                    "pkg.SoloModule$"
                );
                if (!mains.equals(expected)) {
                    throw new AssertionError("Expected " + expected + " but got " + mains);
                }

                // Verify empty directory returns empty list
                List<String> emptyMains = MainClassFinder.findMainClasses(emptyDir);
                if (!emptyMains.isEmpty()) {
                    throw new AssertionError("Expected empty list for empty dir, got " + emptyMains);
                }

                // Verify missing directory returns empty list
                List<String> missingMains = MainClassFinder.findMainClasses(missingDir);
                if (!missingMains.isEmpty()) {
                    throw new AssertionError("Expected empty list for missing dir, got " + missingMains);
                }

                // Verify non-classfile and truncated (<4 bytes) files return null from inspectClassFile
                Path bogus = emptyDir.resolve("Bogus.class");
                Files.write(bogus, new byte[] {0x01, 0x02, 0x03, 0x04});
                if (MainClassFinder.inspectClassFile(bogus) != null) {
                    throw new AssertionError("Expected null for non-CAFEBABE file");
                }
                Path truncated = emptyDir.resolve("Short.class");
                Files.write(truncated, new byte[] {0x01, 0x02});
                if (MainClassFinder.inspectClassFile(truncated) != null) {
                    throw new AssertionError("Expected null for <4-byte class file");
                }
                if (!MainClassFinder.findMainClasses(emptyDir).isEmpty()) {
                    throw new AssertionError("Expected empty list when dir contains only invalid .class files");
                }

                System.out.println("MAIN_FINDER_TEST_OK");
            }
        }
        """

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sample_src_dir = root / "sample_src"
            sample_cls_dir = root / "sample_cls"
            sample_cls_dir.mkdir()
            sample_files = []
            for rel, content in sample_classes.items():
                p = sample_src_dir / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
                sample_files.append(str(p))

            compile_proc = subprocess.run(
                [
                    str(self.javac_exe),
                    "--release",
                    "21",
                    "-encoding",
                    "UTF-8",
                    "-d",
                    str(sample_cls_dir),
                    *sample_files,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(
                compile_proc.returncode,
                0,
                f"Sample javac failed:\nSTDOUT:\n{compile_proc.stdout}\nSTDERR:\n{compile_proc.stderr}",
            )

            empty_dir = root / "empty_cls"
            empty_dir.mkdir()
            missing_dir = root / "missing_cls"

            proc = self._compile_and_run_harness(
                root,
                "MainFinderTest",
                harness_src,
                extra_args=[str(sample_cls_dir), str(empty_dir), str(missing_dir)],
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("MAIN_FINDER_TEST_OK", proc.stdout)

    def test_main_cli_handling(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            runtime_home = root / "runtime"
            cache_root = root / "cache"
            runtime_home.mkdir()
            (runtime_home / "manifest.properties").write_text(
                "build_id=deadbeef01234567\n"
                "target=windows-x64\n"
                "spinal_version=1.12.1\n"
                "scala_version=2.13.16\n"
                "jdk_version=jdk-21.0.6+7\n",
                encoding="utf-8",
            )

            def run_cli(*cli_args: str) -> subprocess.CompletedProcess:
                return subprocess.run(
                    [
                        str(self.java_exe),
                        f"-Dspinalc.home={runtime_home}",
                        f"-Dspinalc.cache={cache_root}",
                        "-jar",
                        str(self.runner_jar),
                        *cli_args,
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )

            # 1. --help and -h exit 0
            p_help = run_cli("--help")
            self.assertEqual(p_help.returncode, 0, p_help.stderr)
            self.assertIn("Usage: spinalc", p_help.stdout)
            self.assertIn("--compile-only", p_help.stdout)

            p_h = run_cli("-h")
            self.assertEqual(p_h.returncode, 0, p_h.stderr)
            self.assertIn("Usage: spinalc", p_h.stdout)

            # 2. --version prints manifest fields & exits 0
            p_ver = run_cli("--version")
            self.assertEqual(p_ver.returncode, 0, p_ver.stderr)
            self.assertIn("1.12.1", p_ver.stdout)
            self.assertIn("2.13.16", p_ver.stdout)
            self.assertIn("jdk-21.0.6+7", p_ver.stdout)
            self.assertIn("windows-x64", p_ver.stdout)
            self.assertIn("deadbeef01234567", p_ver.stdout)

            # 3. Unknown flag exits 2
            p_unknown = run_cli("--not-a-real-flag")
            self.assertEqual(p_unknown.returncode, 2)
            self.assertIn("unknown option", p_unknown.stderr)

            # 4. Missing or invalid option values exit 2
            for flag in ("--main", "--out", "--scalac-opt"):
                p_missing_val = run_cli(flag)
                self.assertEqual(p_missing_val.returncode, 2, f"Expected exit 2 for bare {flag}")

            for bad_args in (
                ("--main", ""),
                ("--main", "   "),
                ("--main", "-version"),
                ("--out", ""),
                ("--out", "   "),
            ):
                p_bad_val = run_cli(*bad_args)
                self.assertEqual(
                    p_bad_val.returncode,
                    2,
                    f"Expected exit 2 for {bad_args}, got {p_bad_val.returncode}:\n{p_bad_val.stderr}",
                )

            if os.name == "nt":
                p_bad_win_path = run_cli("bad<path>.scala")
                self.assertEqual(p_bad_win_path.returncode, 2)
                p_bad_win_out = run_cli("--out", "bad<dir>", "Top.scala")
                self.assertEqual(p_bad_win_out.returncode, 2)

            # 5. No source arguments exits 2
            p_no_src = run_cli("--compile-only")
            self.assertEqual(p_no_src.returncode, 2)
            self.assertIn("no source", p_no_src.stderr.lower())

            # 6. Missing source path exits 2 (non-zero)
            p_missing = run_cli(str(root / "does_not_exist.scala"))
            self.assertEqual(p_missing.returncode, 2)
            self.assertIn("does not exist", p_missing.stderr)

            # 7. Non-.scala regular file exits 2
            txt_file = root / "notes.txt"
            txt_file.write_text("hello", encoding="utf-8")
            p_txt = run_cli(str(txt_file))
            self.assertEqual(p_txt.returncode, 2)
            self.assertIn(".scala", p_txt.stderr)

            # 8. Directory with 0 .scala files exits 2
            empty_src_dir = root / "empty_src"
            empty_src_dir.mkdir()
            p_empty = run_cli(str(empty_src_dir))
            self.assertEqual(p_empty.returncode, 2)
            self.assertIn("no .scala files", p_empty.stderr)

            # 9. --clean-cache without sources clears cache & exits 0
            stale_build = cache_root / "builds" / "0123456789abcdef" / "classes"
            stale_build.mkdir(parents=True)
            (stale_build / "Old.class").write_bytes(b"old")
            p_clean = run_cli("--clean-cache")
            self.assertEqual(p_clean.returncode, 0, p_clean.stderr)
            self.assertFalse((cache_root / "builds").exists())

            # 10. Pre-populated cache hit exercises --compile-only, 0-main (exit 2), and multi-main (exit 2)
            scala_src = root / "Top.scala"
            scala_src.write_text("object Top {}\n", encoding="utf-8")
            # Compile two Java main classes to place into the cache for multi-main test
            main_src_dir = root / "mains_src"
            main_src_dir.mkdir()
            (main_src_dir / "MainA.java").write_text(
                "public class MainA { public static void main(String[] args) {} }",
                encoding="utf-8",
            )
            (main_src_dir / "MainB.java").write_text(
                "public class MainB { public static void main(String[] args) {} }",
                encoding="utf-8",
            )
            mains_cls = root / "mains_cls"
            mains_cls.mkdir()
            subprocess.run(
                [
                    str(self.javac_exe),
                    "--release",
                    "21",
                    "-d",
                    str(mains_cls),
                    str(main_src_dir / "MainA.java"),
                    str(main_src_dir / "MainB.java"),
                ],
                check=True,
                capture_output=True,
                text=True,
            )

            cli_harness = r"""
            import spinalc.Main;
            import spinalc.SourceCache;
            import java.nio.file.*;
            import java.util.*;

            public class MainRunTest {
                public static void main(String[] args) throws Exception {
                    Path cacheRoot = Path.of(args[0]);
                    Path scalaFile = Path.of(args[1]).toRealPath();
                    Path mainsClsDir = Path.of(args[2]);

                    SourceCache cache = new SourceCache(cacheRoot);
                    List<Path> sources = List.of(scalaFile);
                    Path projDir = cache.projectCacheDir(sources);
                    String fp = cache.computeFingerprint("deadbeef01234567", List.of(), sources);

                    // Commit empty classes -> --compile-only exits 0 (cache HIT), normal run exits 2 (0 mains)
                    Path staging0 = cache.prepareStagingDir(projDir);
                    cache.commitBuild(projDir, staging0, fp);

                    int rcCompileOnly = Main.run(new String[] { scalaFile.toString(), "--compile-only", "--verbose" });
                    if (rcCompileOnly != 0) {
                        throw new AssertionError("Expected 0 for cache-hit --compile-only, got " + rcCompileOnly);
                    }

                    int rcZeroMains = Main.run(new String[] { scalaFile.toString() });
                    if (rcZeroMains != 2) {
                        throw new AssertionError("Expected 2 for 0 main classes, got " + rcZeroMains);
                    }

                    // Commit two main classes -> normal run without --main exits 2 (multiple mains)
                    Path staging2 = cache.prepareStagingDir(projDir);
                    Files.copy(mainsClsDir.resolve("MainA.class"), staging2.resolve("MainA.class"));
                    Files.copy(mainsClsDir.resolve("MainB.class"), staging2.resolve("MainB.class"));
                    cache.commitBuild(projDir, staging2, fp);

                    int rcMultiMains = Main.run(new String[] { scalaFile.toString() });
                    if (rcMultiMains != 2) {
                        throw new AssertionError("Expected 2 for multiple main classes, got " + rcMultiMains);
                    }

                    // Invalid path characters (NUL byte fails Path.of on all OSes) must exit 2
                    int rcBadInputPath = Main.run(new String[] { "bad\0path.scala" });
                    if (rcBadInputPath != 2) {
                        throw new AssertionError("Expected 2 for invalid input path, got " + rcBadInputPath);
                    }
                    int rcBadOutPath = Main.run(new String[] { scalaFile.toString(), "--out", "bad\0dir" });
                    if (rcBadOutPath != 2) {
                        throw new AssertionError("Expected 2 for invalid --out path, got " + rcBadOutPath);
                    }

                    System.out.println("MAIN_RUN_TEST_OK");
                }
            }
            """
            p_harness = self._compile_and_run_harness(
                root,
                "MainRunTest",
                cli_harness,
                extra_args=[str(cache_root), str(scala_src), str(mains_cls)],
                jvm_props={
                    "spinalc.home": str(runtime_home),
                    "spinalc.cache": str(cache_root),
                },
            )
            self.assertEqual(
                p_harness.returncode,
                0,
                f"STDOUT:\n{p_harness.stdout}\nSTDERR:\n{p_harness.stderr}",
            )
            self.assertIn("MAIN_RUN_TEST_OK", p_harness.stdout)
            self.assertIn("Cache HIT", p_harness.stderr)
            self.assertIn("no main class found", p_harness.stderr)
            self.assertIn("multiple main classes found", p_harness.stderr)
            self.assertIn("MainA", p_harness.stderr)
            self.assertIn("MainB", p_harness.stderr)

    def test_toolchain_compile_missing_plugin_and_run_main_forwarding(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            runtime_home = root / "runtime"
            cache_root = root / "cache"
            (runtime_home / "libs" / "runtime").mkdir(parents=True)
            (runtime_home / "libs" / "compiler").mkdir(parents=True)
            (runtime_home / "libs" / "plugins").mkdir(parents=True)
            (runtime_home / "manifest.properties").write_text(
                "build_id=feedface12345678\n", encoding="utf-8"
            )

            # Link runtime_home/jre -> host_jdk (junction on Windows requires no admin privilege)
            jre_link = runtime_home / "jre"
            if os.name == "nt":
                subprocess.run(
                    ["cmd.exe", "/c", "mklink", "/J", str(jre_link), str(self.host_jdk)],
                    check=True,
                    capture_output=True,
                )
            else:
                os.symlink(self.host_jdk, jre_link)

            try:
                # Compile a sample app that writes its CWD and args to output.txt and exits 42
                app_src_dir = root / "app_src"
                app_src_dir.mkdir()
                (app_src_dir / "EchoApp.java").write_text(
                    """
                    import java.nio.file.*;
                    public class EchoApp {
                        public static void main(String[] args) throws Exception {
                            StringBuilder sb = new StringBuilder();
                            sb.append("CWD=").append(Path.of(".").toRealPath()).append("\\n");
                            for (int i = 0; i < args.length; i++) {
                                sb.append("ARG").append(i).append("=").append(args[i]).append("\\n");
                            }
                            Files.writeString(Path.of("output.txt"), sb.toString());
                            System.exit(42);
                        }
                    }
                    """,
                    encoding="utf-8",
                )
                app_cls_dir = root / "app_cls"
                app_cls_dir.mkdir()
                subprocess.run(
                    [
                        str(self.javac_exe),
                        "--release",
                        "21",
                        "-d",
                        str(app_cls_dir),
                        str(app_src_dir / "EchoApp.java"),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )

                scala_src = root / "Echo.scala"
                scala_src.write_text("object EchoApp {}\n", encoding="utf-8")
                out_dir = root / "rtl out" / "nested"

                harness_src = r"""
                import spinalc.Main;
                import spinalc.ScalaToolchain;
                import spinalc.SourceCache;
                import java.nio.file.*;
                import java.util.*;

                public class ToolchainAndForwardingTest {
                    public static void main(String[] args) throws Exception {
                        Path runtimeHome = Path.of(args[0]);
                        Path cacheRoot = Path.of(args[1]);
                        Path scalaFile = Path.of(args[2]).toRealPath();
                        Path appClsDir = Path.of(args[3]);
                        Path outDir = Path.of(args[4]);

                        // 1. ScalaToolchain.compile checks missing runtime, compiler, and plugin JARs
                        ScalaToolchain tc = new ScalaToolchain(runtimeHome);
                        assertCompileFailsWith(tc, scalaFile, cacheRoot, "libs/runtime");

                        Path dummyRt = runtimeHome.resolve("libs/runtime/dummy-rt.jar");
                        Files.writeString(dummyRt, "dummy");
                        assertCompileFailsWith(tc, scalaFile, cacheRoot, "libs/compiler");

                        Path dummyComp = runtimeHome.resolve("libs/compiler/dummy-comp.jar");
                        Files.writeString(dummyComp, "dummy");
                        assertCompileFailsWith(tc, scalaFile, cacheRoot, "idsl-plugin");

                        Files.deleteIfExists(dummyRt);
                        Files.deleteIfExists(dummyComp);

                        // 2. Pre-populate cache with EchoApp.class, run Main.run with --out and -- <app-args>
                        SourceCache cache = new SourceCache(cacheRoot);
                        List<Path> sources = List.of(scalaFile);
                        Path projDir = cache.projectCacheDir(sources);
                        String fp = cache.computeFingerprint("feedface12345678", List.of(), sources);
                        Path staging = cache.prepareStagingDir(projDir);
                        Files.copy(appClsDir.resolve("EchoApp.class"), staging.resolve("EchoApp.class"));
                        cache.commitBuild(projDir, staging, fp);

                        int rc = Main.run(new String[] {
                            scalaFile.toString(),
                            "--out", outDir.toString(),
                            "--verbose",
                            "--",
                            "--help",
                            "arg with spaces",
                            "--version"
                        });
                        if (rc != 42) {
                            throw new AssertionError("Expected propagated exit code 42, got " + rc);
                        }

                        Path outputFile = outDir.resolve("output.txt");
                        if (!Files.isRegularFile(outputFile)) {
                            throw new AssertionError("Expected output.txt inside --out directory");
                        }
                        String content = Files.readString(outputFile);
                        if (!content.contains("CWD=" + outDir.toRealPath())) {
                            throw new AssertionError("Wrong CWD in output.txt:\n" + content);
                        }
                        if (!content.contains("ARG0=--help\n")
                                || !content.contains("ARG1=arg with spaces\n")
                                || !content.contains("ARG2=--version\n")) {
                            throw new AssertionError("Wrong forwarded args in output.txt:\n" + content);
                        }

                        System.out.println("TOOLCHAIN_AND_FORWARDING_OK");
                    }

                    private static void assertCompileFailsWith(
                            ScalaToolchain tc, Path scalaFile, Path cacheRoot, String expectedMsg) throws Exception {
                        try {
                            tc.compile(List.of(scalaFile), cacheRoot.resolve("dummy"), List.of(), false);
                        } catch (IllegalStateException e) {
                            if (e.getMessage() != null && e.getMessage().contains(expectedMsg)) {
                                return;
                            }
                            throw new AssertionError("Expected message containing '" + expectedMsg + "', got: " + e.getMessage());
                        }
                        throw new AssertionError("Expected IllegalStateException containing '" + expectedMsg + "'");
                    }
                }
                """
                proc = self._compile_and_run_harness(
                    root,
                    "ToolchainAndForwardingTest",
                    harness_src,
                    extra_args=[
                        str(runtime_home),
                        str(cache_root),
                        str(scala_src),
                        str(app_cls_dir),
                        str(out_dir),
                    ],
                    jvm_props={
                        "spinalc.home": str(runtime_home),
                        "spinalc.cache": str(cache_root),
                    },
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
                )
                self.assertIn("TOOLCHAIN_AND_FORWARDING_OK", proc.stdout)
                self.assertIn("[spinalc] Classpath:", proc.stderr)
                self.assertIn("[spinalc] Command:", proc.stderr)
            finally:
                # Remove junction cleanly before TemporaryDirectory cleanup on Windows
                if os.name == "nt" and jre_link.exists():
                    subprocess.run(["cmd.exe", "/c", "rmdir", str(jre_link)], check=False)


if __name__ == "__main__":
    unittest.main()

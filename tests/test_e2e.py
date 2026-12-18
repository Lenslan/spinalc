import fnmatch
import os
import re
import shutil
import struct
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

import build

REPO_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = REPO_ROOT / "dist"


def sanitized_windows_env(cache_dir: Path) -> dict[str, str]:
    sys_root = os.environ.get("SystemRoot", r"C:\Windows")
    local_app_data = cache_dir / "localappdata"
    user_profile = cache_dir / "profile"
    spinalc_cache = cache_dir / "spinalc_cache"
    local_app_data.mkdir(parents=True, exist_ok=True)
    user_profile.mkdir(parents=True, exist_ok=True)
    return {
        "SystemRoot": sys_root,
        "ComSpec": os.path.join(sys_root, "System32", "cmd.exe"),
        "PATH": os.pathsep.join(
            [
                os.path.join(sys_root, "System32"),
                sys_root,
                os.path.join(sys_root, "System32", "WindowsPowerShell", "v1.0"),
            ]
        ),
        "TEMP": os.environ.get("TEMP", tempfile.gettempdir()),
        "TMP": os.environ.get("TMP", tempfile.gettempdir()),
        "LOCALAPPDATA": str(local_app_data),
        "USERPROFILE": str(user_profile),
        "SPINALC_CACHE_DIR": str(spinalc_cache),
    }


class TestOfflineE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.outputs = build.build_artifacts(targets=["linux", "windows"])
        cls.win_script = cls.outputs["windows"]
        cls.linux_script = cls.outputs["linux"]

    def _run(self, cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    @unittest.skipUnless(os.name == "nt", "Windows .cmd execution test requires Windows host")
    def test_windows_single_file_and_cache_in_zero_java_env(self):
        with tempfile.TemporaryDirectory(prefix="spinalc-e2e-win1-") as td:
            root = Path(td)
            env = sanitized_windows_env(root)
            self.assertNotIn("JAVA_HOME", env)
            self.assertNotIn("SCALA_HOME", env)

            # 1. --version works with zero pre-installed Java/Scala
            ver = self._run([str(self.win_script), "--version"], env=env)
            self.assertEqual(
                ver.returncode,
                0,
                f"--version failed:\nSTDOUT:\n{ver.stdout}\nSTDERR:\n{ver.stderr}",
            )
            self.assertIn("SpinalHDL", ver.stdout)
            self.assertIn("Scala", ver.stdout)
            self.assertIn("Build ID", ver.stdout)

            # 2. First run: Cache MISS -> compiles & generates Verilog
            out_dir = root / "rtl"
            src_copy = root / "SingleCounter.scala"
            shutil.copy2(REPO_ROOT / "examples" / "SingleCounter.scala", src_copy)

            r1 = self._run(
                [str(self.win_script), str(src_copy), "--out", str(out_dir), "--verbose"],
                env=env,
            )
            self.assertEqual(r1.returncode, 0, f"STDOUT:\n{r1.stdout}\nSTDERR:\n{r1.stderr}")
            self.assertIn("Cache MISS", r1.stderr)
            verilog_file = out_dir / "SingleCounter.v"
            self.assertTrue(verilog_file.is_file(), "SingleCounter.v not generated")
            self.assertIn("module SingleCounter", verilog_file.read_text(encoding="utf-8"))

            # 3. Second run with forwarded app arg (16-bit): Cache HIT -> skips scalac & emits 16-bit RTL
            out_dir2 = root / "rtl16"
            r2 = self._run(
                [str(self.win_script), str(src_copy), "--out", str(out_dir2), "--verbose", "--", "16"],
                env=env,
            )
            self.assertEqual(r2.returncode, 0, f"STDOUT:\n{r2.stdout}\nSTDERR:\n{r2.stderr}")
            self.assertIn("Cache HIT", r2.stderr)
            verilog16 = out_dir2 / "SingleCounter.v"
            self.assertTrue(verilog16.is_file(), "16-bit SingleCounter.v not generated")
            self.assertIn("[15:0]", verilog16.read_text(encoding="utf-8"))

            # 4. Edit source -> Cache MISS -> recompiles with updated port name
            edited = src_copy.read_text(encoding="utf-8").replace("val value", "val countOut")
            edited = edited.replace("io.value", "io.countOut")
            src_copy.write_text(edited, encoding="utf-8")

            out_dir3 = root / "rtl_edited"
            r3 = self._run(
                [str(self.win_script), str(src_copy), "--out", str(out_dir3), "--verbose"],
                env=env,
            )
            self.assertEqual(r3.returncode, 0, f"STDOUT:\n{r3.stdout}\nSTDERR:\n{r3.stderr}")
            self.assertIn("Cache MISS", r3.stderr)
            verilog_edited = out_dir3 / "SingleCounter.v"
            self.assertTrue(verilog_edited.is_file(), "Edited SingleCounter.v not generated")
            self.assertIn("io_countOut", verilog_edited.read_text(encoding="utf-8"))

            # 5. Broken .scala syntax error -> returns non-zero exit code
            broken = root / "Broken.scala"
            broken.write_text("object Broken extends App { val x = \n", encoding="utf-8")
            r_broken = self._run(
                [str(self.win_script), str(broken), "--out", str(root / "rtl_broken")],
                env=env,
            )
            self.assertNotEqual(
                r_broken.returncode,
                0,
                f"Expected non-zero exit code for syntax error.\nSTDOUT:\n{r_broken.stdout}\nSTDERR:\n{r_broken.stderr}",
            )

    @unittest.skipUnless(os.name == "nt", "Windows .cmd execution test requires Windows host")
    def test_windows_multi_file_spinal_lib_verilog_and_vhdl(self):
        with tempfile.TemporaryDirectory(prefix="spinalc-e2e-win2-") as td:
            root = Path(td)
            env = sanitized_windows_env(root)
            multi_dir = REPO_ROOT / "examples" / "multi_fifo"

            # Without --main, multiple mains should report candidates and return 2
            r_ambig = self._run([str(self.win_script), str(multi_dir)], env=env)
            self.assertEqual(
                r_ambig.returncode,
                2,
                f"Expected exit code 2.\nSTDOUT:\n{r_ambig.stdout}\nSTDERR:\n{r_ambig.stderr}",
            )
            self.assertIn("demo.FifoVerilog", r_ambig.stderr)
            self.assertIn("demo.FifoVhdl", r_ambig.stderr)

            # With --main demo.FifoVerilog
            out_v = root / "out_v"
            r_v = self._run(
                [
                    str(self.win_script),
                    str(multi_dir),
                    "--main",
                    "demo.FifoVerilog",
                    "--out",
                    str(out_v),
                ],
                env=env,
            )
            self.assertEqual(r_v.returncode, 0, f"STDOUT:\n{r_v.stdout}\nSTDERR:\n{r_v.stderr}")
            fifo_v = out_v / "FifoCore.v"
            self.assertTrue(fifo_v.is_file(), "FifoCore.v not generated")
            self.assertIn("module FifoCore", fifo_v.read_text(encoding="utf-8"))

            # With --main demo.FifoVhdl (hits cache from previous compile)
            out_vhd = root / "out_vhd"
            r_vhd = self._run(
                [
                    str(self.win_script),
                    str(multi_dir),
                    "--main",
                    "demo.FifoVhdl",
                    "--out",
                    str(out_vhd),
                    "--verbose",
                ],
                env=env,
            )
            self.assertEqual(r_vhd.returncode, 0, f"STDOUT:\n{r_vhd.stdout}\nSTDERR:\n{r_vhd.stderr}")
            self.assertIn("Cache HIT", r_vhd.stderr)
            fifo_vhd = out_vhd / "FifoCore.vhd"
            self.assertTrue(fifo_vhd.is_file(), "FifoCore.vhd not generated")
            self.assertIn("entity FifoCore", fifo_vhd.read_text(encoding="utf-8"))

    def test_linux_script_header_syntax_and_elf_payload_integrity(self):
        raw = self.linux_script.read_bytes()
        m = re.search(rb"PAYLOAD_OFFSET=(\d+)\s*\n", raw[:4096])
        self.assertIsNotNone(m, "PAYLOAD_OFFSET not found in Linux header")
        offset = int(m.group(1))
        header = raw[:offset]
        self.assertNotIn(b"\r\n", header, "Linux launcher header must use LF line endings")

        with tempfile.TemporaryDirectory(prefix="spinalc-e2e-linux-") as td:
            root = Path(td)
            hdr_file = root / "header.sh"
            hdr_file.write_bytes(header)

            sh_exe = shutil.which("sh")
            self.assertIsNotNone(sh_exe, "POSIX 'sh' executable not found on PATH for sh -n check")
            sh_check = self._run([sh_exe, "-n", str(hdr_file)])
            self.assertEqual(
                sh_check.returncode,
                0,
                f"sh -n failed:\nSTDOUT:\n{sh_check.stdout}\nSTDERR:\n{sh_check.stderr}",
            )

            tar_file = root / "payload.tar.gz"
            tar_file.write_bytes(raw[offset:])
            with tarfile.open(tar_file, "r:gz") as tf:
                names = set(tf.getnames())
                self.assertIn("manifest.properties", names)
                self.assertIn("runner/spinalc-runner.jar", names)
                self.assertIn("jre/bin/java", names)

                runtime_jars = [n for n in names if fnmatch.fnmatch(n, "libs/runtime/*.jar")]
                compiler_jars = [n for n in names if fnmatch.fnmatch(n, "libs/compiler/*.jar")]
                plugin_jars = [
                    n for n in names if fnmatch.fnmatch(n, "libs/plugins/spinalhdl-idsl-plugin*.jar")
                ]
                self.assertTrue(runtime_jars, "Missing libs/runtime/*.jar in Linux payload")
                self.assertTrue(compiler_jars, "Missing libs/compiler/*.jar in Linux payload")
                self.assertTrue(
                    plugin_jars,
                    "Missing libs/plugins/spinalhdl-idsl-plugin*.jar in Linux payload",
                )

                java_member = tf.getmember("jre/bin/java")
                self.assertTrue(
                    java_member.mode & 0o111,
                    f"jre/bin/java must have executable bits set, got {oct(java_member.mode)}",
                )
                java_fp = tf.extractfile(java_member)
                self.assertIsNotNone(java_fp, "Could not extract jre/bin/java from tar payload")
                elf_hdr = java_fp.read(20)
                self.assertEqual(len(elf_hdr), 20, "jre/bin/java ELF header truncated")
                self.assertEqual(elf_hdr[:4], b"\x7fELF", "jre/bin/java must be a Linux ELF binary")
                self.assertEqual(elf_hdr[4], 2, "jre/bin/java must be 64-bit ELF (ELFCLASS64)")
                self.assertEqual(elf_hdr[5], 1, "jre/bin/java must be little-endian ELF (ELFDATA2LSB)")
                e_machine = struct.unpack("<H", elf_hdr[18:20])[0]
                self.assertEqual(
                    e_machine,
                    62,
                    f"jre/bin/java must target x86-64 (EM_X86_64=62), got {e_machine}",
                )


if __name__ == "__main__":
    unittest.main()

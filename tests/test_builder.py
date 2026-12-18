import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import build
from builder.deps import (
    ResolvedDeps,
    _coursier_fetch,
    download_file,
    extract_scala_version_from_jars,
    parse_latest_release_from_metadata,
    partition_compiler_jars,
    resolve_spinal_dependencies,
)
from builder.jdk import (
    BASELINE_JRE_MODULES,
    JdkAsset,
    build_minimal_jre,
    compute_required_modules,
    ensure_jdk,
    fetch_adoptium_asset_for_release,
    find_jdk_home_in_dir,
    jdk_tool,
    merge_jre_modules,
    parse_adoptium_release_asset,
    resolve_pinned_jdk_release,
)
from builder.packager import (
    OFFSET_FIELD_WIDTH,
    assemble_runtime_staging,
    compile_runner_jar,
    compute_build_id,
    emit_linux_script,
    emit_windows_script,
    format_offset_field,
    render_launcher_header,
)


class TestDeps(unittest.TestCase):
    def test_parse_latest_release_ignores_snapshots_and_prereleases(self):
        xml_data = """<?xml version="1.0" encoding="UTF-8"?>
        <metadata>
          <versioning>
            <latest>1.12.2-SNAPSHOT</latest>
            <release>1.12.1</release>
            <versions>
              <version>1.10.2</version>
              <version>1.11.0</version>
              <version>1.12.0</version>
              <version>1.12.1</version>
              <version>1.12.2-SNAPSHOT</version>
            </versions>
          </versioning>
        </metadata>
        """
        self.assertEqual(parse_latest_release_from_metadata(xml_data), "1.12.1")

    def test_parse_latest_release_falls_back_to_versions_list(self):
        xml_data = """<?xml version="1.0" encoding="UTF-8"?>
        <metadata>
          <versioning>
            <versions>
              <version>1.10.0</version>
              <version>1.11.0</version>
              <version>1.12.0-RC1</version>
            </versions>
          </versioning>
        </metadata>
        """
        self.assertEqual(parse_latest_release_from_metadata(xml_data), "1.11.0")

    def test_parse_latest_release_skips_unstable_release_tag_and_milestones(self):
        xml_data = """<?xml version="1.0" encoding="UTF-8"?>
        <metadata>
          <versioning>
            <release>1.13.0-M1</release>
            <versions>
              <version>1.11.0</version>
              <version>1.12.0</version>
              <version>1.12.1-alpha1</version>
              <version>1.12.1-BETA2</version>
              <version>1.13.0.M2</version>
              <version>1.13.0-M1</version>
            </versions>
          </versioning>
        </metadata>
        """
        self.assertEqual(parse_latest_release_from_metadata(xml_data), "1.12.0")

    def test_parse_latest_release_raises_when_no_stable_versions(self):
        xml_data = """<?xml version="1.0" encoding="UTF-8"?>
        <metadata>
          <versioning>
            <versions>
              <version>1.12.0-SNAPSHOT</version>
              <version>1.12.0-RC1</version>
            </versions>
          </versioning>
        </metadata>
        """
        with self.assertRaises(ValueError):
            parse_latest_release_from_metadata(xml_data)

    def test_parse_latest_release_raises_when_missing_versioning(self):
        with self.assertRaises(ValueError):
            parse_latest_release_from_metadata("<metadata></metadata>")

    def test_extract_scala_version_from_jars(self):
        jars = [
            Path("/cache/spinalhdl-core_2.13-1.12.1.jar"),
            Path("/cache/scala-library-2.13.16.jar"),
            Path("/cache/scala-reflect-2.13.16.jar"),
        ]
        self.assertEqual(extract_scala_version_from_jars(jars), "2.13.16")

    def test_extract_scala_version_from_jars_raises_if_missing(self):
        jars = [Path("/cache/spinalhdl-core_2.13-1.12.1.jar")]
        with self.assertRaises(ValueError):
            extract_scala_version_from_jars(jars)

    def test_partition_compiler_jars_excludes_runtime_duplicates(self):
        runtime = [
            Path("/a/scala-library-2.13.16.jar"),
            Path("/a/scala-reflect-2.13.16.jar"),
            Path("/a/spinalhdl-core_2.13-1.12.1.jar"),
        ]
        compiler_all = [
            Path("/b/scala-library-2.13.16.jar"),
            Path("/a/scala-reflect-2.13.16.jar"),
            Path("/a/scala-compiler-2.13.16.jar"),
            Path("/a/jna-5.15.0.jar"),
            Path("/b/jna-5.15.0.jar"),
        ]
        compiler_only = partition_compiler_jars(compiler_all, runtime)
        self.assertEqual(
            [p.name for p in compiler_only],
            ["scala-compiler-2.13.16.jar", "jna-5.15.0.jar"],
        )


class _FakeResponse:
    def __init__(self, chunks: list[bytes], headers: dict[str, str] | None = None, fail_exc: BaseException | None = None):
        self._chunks = list(chunks)
        self.headers = headers or {}
        self._fail_exc = fail_exc

    def read(self, _size: int = -1) -> bytes:
        if self._chunks:
            return self._chunks.pop(0)
        if self._fail_exc is not None:
            exc = self._fail_exc
            self._fail_exc = None
            raise exc
        return b""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestDownloadFile(unittest.TestCase):
    def test_cache_hit_skips_network(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "cached.jar"
            dest.write_bytes(b"existing-content")
            with mock.patch("builder.deps.urllib.request.urlopen") as mock_open:
                result = download_file("https://example.invalid/cached.jar", dest)
            self.assertEqual(result, dest)
            self.assertEqual(dest.read_bytes(), b"existing-content")
            mock_open.assert_not_called()

    def test_redownloads_zero_byte_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "empty.jar"
            dest.write_bytes(b"")
            fake_resp = _FakeResponse([b"hello ", b"world"], headers={"Content-Length": "11"})
            with mock.patch("builder.deps.urllib.request.urlopen", return_value=fake_resp) as mock_open:
                result = download_file("https://example.invalid/empty.jar", dest)
            self.assertEqual(result, dest)
            self.assertEqual(dest.read_bytes(), b"hello world")
            self.assertFalse(dest.with_suffix(".jar.part").exists())
            mock_open.assert_called_once()

    def test_part_file_cleaned_up_on_interrupt_or_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "interrupted.jar"
            fake_resp = _FakeResponse([b"partial"], fail_exc=KeyboardInterrupt("aborted"))
            with mock.patch("builder.deps.urllib.request.urlopen", return_value=fake_resp):
                with self.assertRaises(KeyboardInterrupt):
                    download_file("https://example.invalid/interrupted.jar", dest)
            self.assertFalse(dest.exists())
            self.assertFalse(dest.with_suffix(".jar.part").exists())

    def test_content_length_truncation_raises_and_cleans_part(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "truncated.jar"
            fake_resp = _FakeResponse([b"short"], headers={"Content-Length": "100"})
            with mock.patch("builder.deps.urllib.request.urlopen", return_value=fake_resp):
                with self.assertRaises(IOError):
                    download_file("https://example.invalid/truncated.jar", dest)
            self.assertFalse(dest.exists())
            self.assertFalse(dest.with_suffix(".jar.part").exists())

    def test_zero_byte_response_raises_and_cleans_part(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "zero.jar"
            fake_resp = _FakeResponse([], headers={"Content-Length": "0"})
            with mock.patch("builder.deps.urllib.request.urlopen", return_value=fake_resp):
                with self.assertRaises(IOError):
                    download_file("https://example.invalid/zero.jar", dest)
            self.assertFalse(dest.exists())
            self.assertFalse(dest.with_suffix(".jar.part").exists())


class TestCoursierFetch(unittest.TestCase):
    def test_crlf_stdout_parsing_and_utf8_options(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            jar1 = root / "a.jar"
            jar2 = root / "b.jar"
            jar1.write_bytes(b"1")
            jar2.write_bytes(b"2")
            java_exe = root / "java"
            cs_jar = root / "coursier.jar"
            cs_cache = root / "cs_cache"

            fake_proc = subprocess.CompletedProcess(
                args=[], returncode=0, stdout=f"{jar1}\r\n\r\n  {jar2}  \r\n", stderr=""
            )
            with mock.patch("builder.deps.subprocess.run", return_value=fake_proc) as mock_run:
                result = _coursier_fetch(java_exe, cs_jar, cs_cache, ["org:art:1.0"])

            self.assertEqual(result, [jar1, jar2])
            cmd = mock_run.call_args[0][0]
            jar_idx = cmd.index("-jar")
            self.assertIn("-Dstdout.encoding=UTF-8", cmd[:jar_idx])
            self.assertIn("-Dstderr.encoding=UTF-8", cmd[:jar_idx])
            kwargs = mock_run.call_args[1]
            self.assertEqual(kwargs.get("encoding"), "utf-8")
            self.assertEqual(kwargs.get("errors"), "replace")

    def test_nonzero_exit_raises_runtime_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            fake_proc = subprocess.CompletedProcess(
                args=[], returncode=1, stdout="", stderr="resolution error"
            )
            with mock.patch("builder.deps.subprocess.run", return_value=fake_proc):
                with self.assertRaises(RuntimeError):
                    _coursier_fetch(root / "java", root / "cs.jar", root / "cache", ["bad:coord:1.0"])

    def test_missing_jar_raises_file_not_found(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            missing = root / "does-not-exist.jar"
            fake_proc = subprocess.CompletedProcess(
                args=[], returncode=0, stdout=f"{missing}\n", stderr=""
            )
            with mock.patch("builder.deps.subprocess.run", return_value=fake_proc):
                with self.assertRaises(FileNotFoundError):
                    _coursier_fetch(root / "java", root / "cs.jar", root / "cache", ["org:art:1.0"])

    def test_empty_stdout_raises_runtime_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            fake_proc = subprocess.CompletedProcess(
                args=[], returncode=0, stdout="   \r\n  ", stderr=""
            )
            with mock.patch("builder.deps.subprocess.run", return_value=fake_proc):
                with self.assertRaises(RuntimeError):
                    _coursier_fetch(root / "java", root / "cs.jar", root / "cache", ["org:art:1.0"])


class TestResolveSpinalDependencies(unittest.TestCase):
    def test_auto_scala_skips_extra_reflect_fetch_when_already_present(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            runtime_jars = [
                root / "spinalhdl-core_2.13-1.12.1.jar",
                root / "spinalhdl-lib_2.13-1.12.1.jar",
                root / "scala-library-2.13.16.jar",
                root / "scala-reflect-2.13.16.jar",
            ]
            compiler_all = [
                root / "scala-library-2.13.16.jar",
                root / "scala-reflect-2.13.16.jar",
                root / "scala-compiler-2.13.16.jar",
                root / "jna-5.15.0.jar",
            ]
            plugin_jars = [root / "spinalhdl-idsl-plugin_2.13-1.12.1.jar"]

            calls: list[tuple[list[str], list[str] | None]] = []

            def fake_fetch(_java, _cs, _cache, coords, extra_args=None):
                calls.append((list(coords), list(extra_args) if extra_args is not None else None))
                if len(calls) == 1:
                    return runtime_jars
                if len(calls) == 2:
                    return compiler_all
                return plugin_jars

            with (
                mock.patch("builder.deps.fetch_latest_spinal_version", return_value="1.12.1"),
                mock.patch("builder.deps.ensure_coursier_jar", return_value=root / "coursier.jar"),
                mock.patch("builder.deps._coursier_fetch", side_effect=fake_fetch),
            ):
                resolved = resolve_spinal_dependencies(root / "java", root / "cache")

            self.assertEqual(len(calls), 3)
            self.assertIn("com.github.spinalhdl:spinalhdl-idsl-payload_2.13:1.12.1", calls[0][0])
            self.assertEqual(
                calls[0][1],
                ["--exclude", "com.github.spinalhdl:spinalhdl-idsl-plugin_2.13"],
            )
            self.assertEqual(resolved.spinal_version, "1.12.1")
            self.assertEqual(resolved.scala_version, "2.13.16")
            self.assertEqual(
                [p.name for p in resolved.runtime_jars],
                sorted(p.name for p in runtime_jars),
            )
            self.assertEqual(
                [p.name for p in resolved.compiler_jars],
                ["jna-5.15.0.jar", "scala-compiler-2.13.16.jar"],
            )
            self.assertEqual(resolved.plugin_jar, plugin_jars[0])
            self.assertEqual(calls[2][1], ["--intransitive"])

    def test_auto_scala_fetches_reflect_when_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            runtime_initial = [
                root / "spinalhdl-core_2.13-1.12.1.jar",
                root / "scala-library-2.13.16.jar",
            ]
            reflect_jars = [
                root / "scala-library-2.13.16.jar",
                root / "scala-reflect-2.13.16.jar",
            ]
            compiler_all = [
                root / "scala-library-2.13.16.jar",
                root / "scala-reflect-2.13.16.jar",
                root / "scala-compiler-2.13.16.jar",
            ]
            plugin_jars = [root / "spinalhdl-idsl-plugin_2.13-1.12.1.jar"]

            calls: list[list[str]] = []

            def fake_fetch(_java, _cs, _cache, coords, extra_args=None):
                calls.append(list(coords))
                return [runtime_initial, reflect_jars, compiler_all, plugin_jars][len(calls) - 1]

            with (
                mock.patch("builder.deps.ensure_coursier_jar", return_value=root / "coursier.jar"),
                mock.patch("builder.deps._coursier_fetch", side_effect=fake_fetch),
            ):
                resolved = resolve_spinal_dependencies(
                    root / "java", root / "cache", spinal_version="1.12.1", scala_version="auto"
                )

            self.assertEqual(len(calls), 4)
            self.assertEqual(calls[1], ["org.scala-lang:scala-reflect:2.13.16"])
            self.assertEqual(
                [p.name for p in resolved.runtime_jars],
                [
                    "scala-library-2.13.16.jar",
                    "scala-reflect-2.13.16.jar",
                    "spinalhdl-core_2.13-1.12.1.jar",
                ],
            )

    def test_explicit_scala_version_forces_versions_without_duplicates(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            target_scala = "2.13.15"
            expected_force = [
                "--force-version",
                f"org.scala-lang:scala-library:{target_scala}",
                "--force-version",
                f"org.scala-lang:scala-reflect:{target_scala}",
            ]
            runtime_jars = [
                root / "spinalhdl-core_2.13-1.12.1.jar",
                root / "spinalhdl-lib_2.13-1.12.1.jar",
                root / f"scala-library-{target_scala}.jar",
                root / f"scala-reflect-{target_scala}.jar",
            ]
            compiler_all = [
                root / f"scala-library-{target_scala}.jar",
                root / f"scala-reflect-{target_scala}.jar",
                root / f"scala-compiler-{target_scala}.jar",
            ]
            plugin_jars = [root / "spinalhdl-idsl-plugin_2.13-1.12.1.jar"]

            calls: list[tuple[list[str], list[str] | None]] = []

            def fake_fetch(_java, _cs, _cache, coords, extra_args=None):
                calls.append((list(coords), list(extra_args) if extra_args is not None else None))
                return [runtime_jars, compiler_all, plugin_jars][len(calls) - 1]

            with (
                mock.patch("builder.deps.ensure_coursier_jar", return_value=root / "coursier.jar"),
                mock.patch("builder.deps._coursier_fetch", side_effect=fake_fetch),
            ):
                resolved = resolve_spinal_dependencies(
                    root / "java",
                    root / "cache",
                    spinal_version="1.12.1",
                    scala_version=target_scala,
                )

            self.assertEqual(len(calls), 3)
            # Runtime fetch includes idsl-payload, scala-reflect, plugin exclusion, and force-version args
            self.assertIn("com.github.spinalhdl:spinalhdl-idsl-payload_2.13:1.12.1", calls[0][0])
            self.assertIn(f"org.scala-lang:scala-reflect:{target_scala}", calls[0][0])
            self.assertEqual(
                calls[0][1],
                ["--exclude", "com.github.spinalhdl:spinalhdl-idsl-plugin_2.13", *expected_force],
            )
            # Compiler fetch also gets force-version args
            self.assertEqual(calls[1][0], [f"org.scala-lang:scala-compiler:{target_scala}"])
            self.assertEqual(calls[1][1], expected_force)
            # No duplicate scala-library / scala-reflect JARs across runtime or compiler
            scala_libs = [p for p in resolved.runtime_jars if p.name.startswith("scala-library-")]
            scala_reflects = [p for p in resolved.runtime_jars if p.name.startswith("scala-reflect-")]
            self.assertEqual([p.name for p in scala_libs], [f"scala-library-{target_scala}.jar"])
            self.assertEqual([p.name for p in scala_reflects], [f"scala-reflect-{target_scala}.jar"])
            self.assertEqual([p.name for p in resolved.compiler_jars], [f"scala-compiler-{target_scala}.jar"])

    def test_plugin_jar_count_not_one_raises_runtime_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            runtime_jars = [
                root / "scala-library-2.13.16.jar",
                root / "scala-reflect-2.13.16.jar",
            ]
            compiler_all = [
                root / "scala-library-2.13.16.jar",
                root / "scala-reflect-2.13.16.jar",
                root / "scala-compiler-2.13.16.jar",
            ]
            bad_plugins = [
                root / "plugin-a.jar",
                root / "plugin-b.jar",
            ]
            responses = [runtime_jars, compiler_all, bad_plugins]

            with (
                mock.patch("builder.deps.ensure_coursier_jar", return_value=root / "coursier.jar"),
                mock.patch("builder.deps._coursier_fetch", side_effect=responses),
            ):
                with self.assertRaises(RuntimeError):
                    resolve_spinal_dependencies(
                        root / "java", root / "cache", spinal_version="1.12.1", scala_version="auto"
                    )

    def test_empty_compiler_jars_after_partition_raises_runtime_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            runtime_jars = [
                root / "scala-library-2.13.16.jar",
                root / "scala-reflect-2.13.16.jar",
                root / "scala-compiler-2.13.16.jar",
            ]
            compiler_all = [
                root / "scala-library-2.13.16.jar",
                root / "scala-reflect-2.13.16.jar",
                root / "scala-compiler-2.13.16.jar",
            ]
            responses = [runtime_jars, compiler_all]

            with (
                mock.patch("builder.deps.ensure_coursier_jar", return_value=root / "coursier.jar"),
                mock.patch("builder.deps._coursier_fetch", side_effect=responses),
            ):
                with self.assertRaisesRegex(RuntimeError, "empty after partitioning"):
                    resolve_spinal_dependencies(
                        root / "java", root / "cache", spinal_version="1.15.1", scala_version="auto"
                    )


class TestJdk(unittest.TestCase):
    def test_parse_adoptium_release_asset_picks_matching_os_and_jdk(self):
        payload = [
            {
                "release_name": "jdk-21.0.6+7",
                "version": {"semver": "21.0.6+7"},
                "binary": {
                    "os": "linux",
                    "architecture": "x64",
                    "image_type": "jre",
                    "package": {
                        "name": "OpenJDK21U-jre_x64_linux_hotspot_21.0.6_7.tar.gz",
                        "link": "https://example.invalid/linux-jre.tar.gz",
                    },
                },
            },
            {
                "release_name": "jdk-21.0.6+7",
                "version": {"semver": "21.0.6+7"},
                "binary": {
                    "os": "windows",
                    "architecture": "x64",
                    "image_type": "jdk",
                    "package": {
                        "name": "OpenJDK21U-jdk_x64_windows_hotspot_21.0.6_7.zip",
                        "link": "https://example.invalid/windows.zip",
                    },
                },
            },
            {
                "release_name": "jdk-21.0.6+7",
                "version": {"semver": "21.0.6+7"},
                "binary": {
                    "os": "linux",
                    "architecture": "x64",
                    "image_type": "jdk",
                    "package": {
                        "name": "OpenJDK21U-jdk_x64_linux_hotspot_21.0.6_7.tar.gz",
                        "link": "https://example.invalid/linux.tar.gz",
                    },
                },
            },
        ]
        asset = parse_adoptium_release_asset(payload, target_os="linux")
        self.assertEqual(asset.release_name, "jdk-21.0.6+7")
        self.assertEqual(asset.semver, "21.0.6+7")
        self.assertEqual(asset.target_os, "linux")
        self.assertEqual(asset.filename, "OpenJDK21U-jdk_x64_linux_hotspot_21.0.6_7.tar.gz")
        self.assertEqual(asset.url, "https://example.invalid/linux.tar.gz")

    def test_parse_adoptium_release_asset_raises_when_missing(self):
        payload = [
            {
                "release_name": "jdk-21.0.6+7",
                "version": {"semver": "21.0.6+7"},
                "binary": {
                    "os": "windows",
                    "architecture": "x64",
                    "image_type": "jre",
                    "package": {
                        "name": "OpenJDK21U-jre_x64_windows_hotspot_21.0.6_7.zip",
                        "link": "https://example.invalid/windows-jre.zip",
                    },
                },
            }
        ]
        with self.assertRaises(ValueError):
            parse_adoptium_release_asset(payload, target_os="windows")
        with self.assertRaises(ValueError):
            parse_adoptium_release_asset(payload, target_os="linux")
        with self.assertRaises(ValueError):
            parse_adoptium_release_asset([], target_os="linux")

    def test_parse_adoptium_release_asset_skips_mismatched_arch_jvm_impl_and_missing_release(self):
        payload = [
            {
                "version": {"semver": "21.0.6+7"},
                "binary": {
                    "os": "linux",
                    "architecture": "x64",
                    "image_type": "jdk",
                    "jvm_impl": "hotspot",
                    "package": {
                        "name": "missing-release.tar.gz",
                        "link": "https://example.invalid/missing-release.tar.gz",
                    },
                },
            },
            {
                "release_name": "jdk-21.0.6+7",
                "version": {"semver": "21.0.6+7"},
                "binary": {
                    "os": "linux",
                    "architecture": "aarch64",
                    "image_type": "jdk",
                    "jvm_impl": "hotspot",
                    "package": {
                        "name": "OpenJDK21U-jdk_aarch64_linux_hotspot_21.0.6_7.tar.gz",
                        "link": "https://example.invalid/linux-aarch64.tar.gz",
                    },
                },
            },
            {
                "release_name": "jdk-21.0.6+7",
                "version": {"semver": "21.0.6+7"},
                "binary": {
                    "os": "linux",
                    "architecture": "x64",
                    "image_type": "jdk",
                    "jvm_impl": "openj9",
                    "package": {
                        "name": "OpenJDK21U-jdk_x64_linux_openj9_21.0.6_7.tar.gz",
                        "link": "https://example.invalid/linux-openj9.tar.gz",
                    },
                },
            },
            {
                "release_name": "jdk-21.0.6+7",
                "version": {"semver": "21.0.6+7"},
                "binary": {
                    "os": "linux",
                    "architecture": "x64",
                    "image_type": "jdk",
                    "jvm_impl": "hotspot",
                    "package": {
                        "name": "OpenJDK21U-jdk_x64_linux_hotspot_21.0.6_7.tar.gz",
                        "link": "https://example.invalid/linux-x64.tar.gz",
                    },
                },
            },
        ]
        asset = parse_adoptium_release_asset(payload, target_os="linux", target_arch="x64")
        self.assertEqual(asset.filename, "OpenJDK21U-jdk_x64_linux_hotspot_21.0.6_7.tar.gz")
        self.assertEqual(asset.url, "https://example.invalid/linux-x64.tar.gz")

        with self.assertRaises(ValueError):
            parse_adoptium_release_asset(payload, target_os="linux", target_arch="s390x")

    def test_merge_jre_modules_unions_baseline_ignores_unnamed_and_blanks_sorted(self):
        raw = "java.sql, unnamed module, , java.xml\r\n  jdk.zipfs , , unnamed module \n"
        merged = merge_jre_modules(raw)
        expected = sorted(set(BASELINE_JRE_MODULES) | {"java.sql", "jdk.zipfs"})
        self.assertEqual(merged, expected)
        self.assertNotIn("unnamed module", merged)
        self.assertNotIn("", merged)

    def test_merge_jre_modules_ignores_jdeps_warnings_and_invalid_tokens(self):
        raw = (
            "Warning: split package: scala.collection\n"
            "Error: missing dependency foo.bar\r\n"
            "java.sql, com.example.app, java..bad, jdk.crypto.ec, --not-a-module, java.net.http\n"
        )
        merged = merge_jre_modules(raw)
        expected = sorted(
            set(BASELINE_JRE_MODULES) | {"java.sql", "jdk.crypto.ec", "java.net.http"}
        )
        self.assertEqual(merged, expected)

    def test_find_jdk_home_in_dir_direct_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "jmods").mkdir()
            (root / "bin").mkdir()
            self.assertEqual(find_jdk_home_in_dir(root), root)

    def test_find_jdk_home_in_dir_nested_root(self):
        with tempfile.TemporaryDirectory() as td:
            nested = Path(td) / "jdk-21.0.6+7"
            (nested / "jmods").mkdir(parents=True)
            (nested / "bin").mkdir(parents=True)
            self.assertEqual(find_jdk_home_in_dir(Path(td)), nested)

    def test_find_jdk_home_in_dir_macos_contents_home(self):
        with tempfile.TemporaryDirectory() as td:
            mac_home = Path(td) / "jdk-21.0.6+7" / "Contents" / "Home"
            (mac_home / "jmods").mkdir(parents=True)
            (mac_home / "bin").mkdir(parents=True)
            self.assertEqual(find_jdk_home_in_dir(Path(td)), mac_home)

    def test_find_jdk_home_in_dir_raises_when_missing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "other").mkdir()
            with self.assertRaises(FileNotFoundError):
                find_jdk_home_in_dir(root)

    def test_jdk_tool_windows_and_posix(self):
        with tempfile.TemporaryDirectory() as td:
            jdk_home = Path(td)
            bin_dir = jdk_home / "bin"
            bin_dir.mkdir()
            (bin_dir / "jdeps.exe").write_bytes(b"exe")
            (bin_dir / "jdeps").write_bytes(b"elf")

            with mock.patch("builder.jdk.detect_host_os", return_value="windows"):
                self.assertEqual(jdk_tool(jdk_home, "jdeps"), bin_dir / "jdeps.exe")
                with self.assertRaises(FileNotFoundError):
                    jdk_tool(jdk_home, "jlink")

            with mock.patch("builder.jdk.detect_host_os", return_value="linux"):
                self.assertEqual(jdk_tool(jdk_home, "jdeps"), bin_dir / "jdeps")
                with self.assertRaises(FileNotFoundError):
                    jdk_tool(jdk_home, "jlink")

    def test_compute_required_modules_success_merges_and_uses_utf8(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            host_jdk = root / "host-jdk"
            jars = [root / "a.jar", root / "b.jar"]
            fake_jdeps = host_jdk / "bin" / "jdeps"
            fake_proc = subprocess.CompletedProcess(
                args=[], returncode=0, stdout="java.base,java.sql,unnamed module\r\n", stderr=""
            )
            with (
                mock.patch("builder.jdk.jdk_tool", return_value=fake_jdeps),
                mock.patch("builder.jdk.subprocess.run", return_value=fake_proc) as mock_run,
            ):
                modules = compute_required_modules(host_jdk, jars, jdk_major=21)

            expected = sorted(set(BASELINE_JRE_MODULES) | {"java.sql"})
            self.assertEqual(modules, expected)
            cmd = mock_run.call_args[0][0]
            self.assertEqual(cmd[0], str(fake_jdeps))
            self.assertIn("--multi-release", cmd)
            self.assertEqual(cmd[cmd.index("--multi-release") + 1], "21")
            self.assertIn("--ignore-missing-deps", cmd)
            self.assertIn("--print-module-deps", cmd)
            self.assertIn("--class-path", cmd)
            self.assertEqual(
                cmd[cmd.index("--class-path") + 1], os.pathsep.join(str(j) for j in jars)
            )
            for j in jars:
                self.assertIn(str(j), cmd)
            kwargs = mock_run.call_args[1]
            self.assertEqual(kwargs.get("encoding"), "utf-8")
            self.assertEqual(kwargs.get("errors"), "replace")

    def test_compute_required_modules_nonzero_falls_back_to_baseline(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            host_jdk = root / "host-jdk"
            jars = [root / "a.jar"]
            fake_proc = subprocess.CompletedProcess(
                args=[], returncode=1, stdout="", stderr="jdeps error"
            )
            with (
                mock.patch("builder.jdk.jdk_tool", return_value=host_jdk / "bin" / "jdeps"),
                mock.patch("builder.jdk.subprocess.run", return_value=fake_proc),
            ):
                modules = compute_required_modules(host_jdk, jars, jdk_major=21)

            self.assertEqual(modules, sorted(BASELINE_JRE_MODULES))

    def test_compute_required_modules_empty_jars_returns_baseline_without_running_jdeps(self):
        with tempfile.TemporaryDirectory() as td:
            host_jdk = Path(td) / "host-jdk"
            with (
                mock.patch("builder.jdk.jdk_tool") as mock_tool,
                mock.patch("builder.jdk.subprocess.run") as mock_run,
            ):
                modules = compute_required_modules(host_jdk, [], jdk_major=21)
            self.assertEqual(modules, sorted(BASELINE_JRE_MODULES))
            mock_tool.assert_not_called()
            mock_run.assert_not_called()

    def test_build_minimal_jre_invokes_jlink_with_expected_flags(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            host_jdk = root / "host-jdk"
            target_jdk = root / "target-jdk"
            out_dir = root / "out" / "jre"
            fake_jlink = host_jdk / "bin" / "jlink"
            modules = ["java.base", "java.logging"]

            def fake_run(cmd, **_kwargs):
                staged = Path(cmd[cmd.index("--output") + 1])
                (staged / "bin").mkdir(parents=True, exist_ok=True)
                (staged / "bin" / "java").write_bytes(b"jre")
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

            with (
                mock.patch("builder.jdk.jdk_tool", return_value=fake_jlink),
                mock.patch("builder.jdk.subprocess.run", side_effect=fake_run) as mock_run,
            ):
                result = build_minimal_jre(host_jdk, target_jdk, modules, out_dir)

            self.assertEqual(result, out_dir)
            self.assertTrue(out_dir.is_dir())
            self.assertTrue((out_dir / "bin" / "java").is_file())
            tmp_dir = out_dir.with_name(out_dir.name + ".tmp")
            self.assertFalse(tmp_dir.exists())

            cmd = mock_run.call_args[0][0]
            self.assertEqual(cmd[0], str(fake_jlink))
            self.assertEqual(cmd[cmd.index("--module-path") + 1], str(target_jdk / "jmods"))
            self.assertEqual(cmd[cmd.index("--add-modules") + 1], "java.base,java.logging")
            self.assertIn("--strip-debug", cmd)
            self.assertIn("--no-man-pages", cmd)
            self.assertIn("--no-header-files", cmd)
            self.assertIn("--compress=zip-6", cmd)
            output_arg = cmd[cmd.index("--output") + 1]
            self.assertTrue(output_arg.endswith(".tmp"))
            self.assertEqual(output_arg, str(tmp_dir))
            kwargs = mock_run.call_args[1]
            self.assertEqual(kwargs.get("encoding"), "utf-8")
            self.assertEqual(kwargs.get("errors"), "replace")

    def test_build_minimal_jre_rejects_empty_modules(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with self.assertRaises(ValueError):
                build_minimal_jre(root / "host-jdk", root / "target-jdk", [], root / "out" / "jre")

    def test_build_minimal_jre_raises_runtime_error_and_cleans_tmp_on_failure(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            host_jdk = root / "host-jdk"
            target_jdk = root / "target-jdk"
            out_dir = root / "out" / "jre"
            out_dir.mkdir(parents=True)
            (out_dir / "existing").write_text("keep", encoding="utf-8")

            def fake_fail(cmd, **_kwargs):
                staged = Path(cmd[cmd.index("--output") + 1])
                staged.mkdir(parents=True, exist_ok=True)
                (staged / "partial").write_text("partial", encoding="utf-8")
                return subprocess.CompletedProcess(
                    args=cmd, returncode=2, stdout="", stderr="jlink failed"
                )

            with (
                mock.patch("builder.jdk.jdk_tool", return_value=host_jdk / "bin" / "jlink"),
                mock.patch("builder.jdk.subprocess.run", side_effect=fake_fail),
            ):
                with self.assertRaises(RuntimeError):
                    build_minimal_jre(host_jdk, target_jdk, ["java.base"], out_dir)

            self.assertFalse(out_dir.with_name(out_dir.name + ".tmp").exists())
            self.assertTrue((out_dir / "existing").is_file())

    def test_adoptium_api_urls_and_release_encoding(self):
        latest_payload = [
            {
                "release_name": "jdk-21.0.6+7",
                "version": {"semver": "21.0.6+7"},
                "binary": {
                    "os": "linux",
                    "architecture": "x64",
                    "image_type": "jdk",
                    "package": {
                        "name": "OpenJDK21U-jdk_x64_linux_hotspot_21.0.6_7.tar.gz",
                        "link": "https://example.invalid/linux.tar.gz",
                    },
                },
            }
        ]
        with (
            mock.patch("builder.jdk.detect_host_arch", return_value="x64"),
            mock.patch("builder.jdk._fetch_json", return_value=latest_payload) as mock_fetch,
        ):
            rel = resolve_pinned_jdk_release(jdk_major=21, host_os="linux")
        self.assertEqual(rel, "jdk-21.0.6+7")
        self.assertEqual(
            mock_fetch.call_args[0][0],
            "https://api.adoptium.net/v3/assets/latest/21/hotspot?os=linux&architecture=x64&image_type=jdk",
        )

        release_payload = {
            "release_name": None,
            "version_data": {"semver": "21.0.6+7"},
            "binaries": [
                {
                    "os": "windows",
                    "architecture": "aarch64",
                    "image_type": "jdk",
                    "package": {
                        "name": "OpenJDK21U-jdk_aarch64_windows_hotspot_21.0.6_7.zip",
                        "link": "https://example.invalid/windows-aarch64.zip",
                    },
                },
                {
                    "os": "windows",
                    "architecture": "x64",
                    "image_type": "jdk",
                    "package": {
                        "name": "OpenJDK21U-jdk_x64_windows_hotspot_21.0.6_7.zip",
                        "link": "https://example.invalid/windows.zip",
                    },
                },
            ],
        }
        with mock.patch("builder.jdk._fetch_json", return_value=release_payload) as mock_fetch:
            asset = fetch_adoptium_asset_for_release("jdk-21.0.6+7", target_os="windows", arch="x64")
        self.assertEqual(asset.release_name, "jdk-21.0.6+7")
        self.assertEqual(asset.filename, "OpenJDK21U-jdk_x64_windows_hotspot_21.0.6_7.zip")
        self.assertEqual(
            mock_fetch.call_args[0][0],
            "https://api.adoptium.net/v3/assets/release_name/eclipse/jdk-21.0.6%2B7"
            "?os=windows&architecture=x64&image_type=jdk&jvm_impl=hotspot",
        )

        with mock.patch("builder.jdk._fetch_json", return_value={"binaries": None}):
            with self.assertRaises(ValueError):
                fetch_adoptium_asset_for_release("jdk-21.0.6+7", target_os="windows", arch="x64")

    def test_ensure_jdk_extracts_zip_and_caches_with_sentinel(self):
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            archive_path = cache_dir / "downloads" / "temurin.zip"
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(archive_path, "w") as zf:
                zf.writestr("jdk-21.0.6+7/bin/java.exe", b"bin")
                zf.writestr("jdk-21.0.6+7/jmods/java.base.jmod", b"jmod")

            asset = JdkAsset(
                release_name="jdk-21.0.6+7",
                semver="21.0.6+7",
                target_os="windows",
                filename="temurin.zip",
                url="https://example.invalid/temurin.zip",
            )
            with (
                mock.patch("builder.jdk.fetch_adoptium_asset_for_release", return_value=asset) as mock_api,
                mock.patch("builder.jdk.download_file", return_value=archive_path) as mock_dl,
            ):
                jdk_home = ensure_jdk(cache_dir, "jdk-21.0.6+7", target_os="windows", arch="x64")

            self.assertEqual(jdk_home.name, "jdk-21.0.6+7")
            self.assertTrue((jdk_home / "jmods").is_dir())
            self.assertTrue((cache_dir / "jdks" / "jdk-21.0.6_7-windows-x64" / ".extracted").is_file())
            mock_api.assert_called_once()
            mock_dl.assert_called_once()

            # Second call hits sentinel cache and skips API + download
            with (
                mock.patch("builder.jdk.fetch_adoptium_asset_for_release") as mock_api2,
                mock.patch("builder.jdk.download_file") as mock_dl2,
            ):
                jdk_home2 = ensure_jdk(cache_dir, "jdk-21.0.6+7", target_os="windows", arch="x64")
            self.assertEqual(jdk_home2, jdk_home)
            mock_api2.assert_not_called()
            mock_dl2.assert_not_called()

    def test_ensure_jdk_reextracts_over_incomplete_dir_without_sentinel(self):
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            extract_dir = cache_dir / "jdks" / "jdk-21.0.6_7-windows-x64"
            extract_dir.mkdir(parents=True)
            stale_file = extract_dir / "stale.txt"
            stale_file.write_text("incomplete", encoding="utf-8")

            archive_path = cache_dir / "downloads" / "TEMURIN.ZIP"
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(archive_path, "w") as zf:
                zf.writestr("jdk-21.0.6+7/bin/java.exe", b"fresh-bin")
                zf.writestr("jdk-21.0.6+7/jmods/java.base.jmod", b"fresh-jmod")

            asset = JdkAsset(
                release_name="jdk-21.0.6+7",
                semver="21.0.6+7",
                target_os="windows",
                filename="TEMURIN.ZIP",
                url="https://example.invalid/TEMURIN.ZIP",
            )
            with (
                mock.patch("builder.jdk.fetch_adoptium_asset_for_release", return_value=asset),
                mock.patch("builder.jdk.download_file", return_value=archive_path),
            ):
                jdk_home = ensure_jdk(cache_dir, "jdk-21.0.6+7", target_os="windows", arch="x64")

            self.assertEqual(jdk_home, extract_dir / "jdk-21.0.6+7")
            self.assertFalse(stale_file.exists())
            self.assertTrue((extract_dir / ".extracted").is_file())
            self.assertEqual((jdk_home / "bin" / "java.exe").read_bytes(), b"fresh-bin")

    def test_ensure_jdk_extracts_targz_with_relative_symlinks_and_symlink_privilege_error(self):
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            archive_path = cache_dir / "downloads" / "temurin.tar.gz"
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            with tarfile.open(archive_path, "w:gz") as tf:
                for rel_path, content in [
                    ("jdk-21.0.6+7/bin/java", b"bin"),
                    ("jdk-21.0.6+7/jmods/java.base.jmod", b"jmod"),
                    ("jdk-21.0.6+7/lib/libfoo.so.1", b"libfoo"),
                    ("jdk-21.0.6+7/lib/libjsig.so", b"libjsig"),
                ]:
                    info = tarfile.TarInfo(rel_path)
                    info.size = len(content)
                    tf.addfile(info, io.BytesIO(content))

                sym_same = tarfile.TarInfo("jdk-21.0.6+7/lib/libfoo.so")
                sym_same.type = tarfile.SYMTYPE
                sym_same.linkname = "libfoo.so.1"
                tf.addfile(sym_same)

                sym_parent = tarfile.TarInfo("jdk-21.0.6+7/lib/server/libjsig.so")
                sym_parent.type = tarfile.SYMTYPE
                sym_parent.linkname = "../libjsig.so"
                tf.addfile(sym_parent)

            asset = JdkAsset(
                release_name="jdk-21.0.6+7",
                semver="21.0.6+7",
                target_os="linux",
                filename="temurin.tar.gz",
                url="https://example.invalid/temurin.tar.gz",
            )
            with (
                mock.patch("builder.jdk.fetch_adoptium_asset_for_release", return_value=asset),
                mock.patch("builder.jdk.download_file", return_value=archive_path),
                mock.patch(
                    "os.symlink",
                    side_effect=OSError(1314, "A required privilege is not held by the client"),
                ),
            ):
                jdk_home = ensure_jdk(cache_dir, "jdk-21.0.6+7", target_os="linux", arch="x64")

            self.assertTrue((jdk_home / "jmods").is_dir())
            self.assertEqual((jdk_home / "lib" / "libfoo.so").read_bytes(), b"libfoo")
            self.assertEqual((jdk_home / "lib" / "server" / "libjsig.so").read_bytes(), b"libjsig")
            self.assertTrue((cache_dir / "jdks" / "jdk-21.0.6_7-linux-x64" / ".extracted").is_file())

    def test_ensure_jdk_extracts_targz_and_cleans_tmp_on_interrupt(self):
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            archive_path = cache_dir / "downloads" / "temurin.tar.gz"
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            with tarfile.open(archive_path, "w:gz") as tf:
                for rel_path, content in [
                    ("jdk-21.0.6+7/bin/java", b"bin"),
                    ("jdk-21.0.6+7/jmods/java.base.jmod", b"jmod"),
                ]:
                    info = tarfile.TarInfo(rel_path)
                    info.size = len(content)
                    tf.addfile(info, io.BytesIO(content))

            asset = JdkAsset(
                release_name="jdk-21.0.6+7",
                semver="21.0.6+7",
                target_os="linux",
                filename="temurin.tar.gz",
                url="https://example.invalid/temurin.tar.gz",
            )
            with (
                mock.patch("builder.jdk.fetch_adoptium_asset_for_release", return_value=asset),
                mock.patch("builder.jdk.download_file", return_value=archive_path),
            ):
                jdk_home = ensure_jdk(cache_dir, "jdk-21.0.6+7", target_os="linux", arch="x64")
            self.assertTrue((jdk_home / "jmods").is_dir())
            self.assertTrue((cache_dir / "jdks" / "jdk-21.0.6_7-linux-x64" / ".extracted").is_file())

            # Test cleanup of .tmp on BaseException during extraction
            cache_dir2 = Path(td) / "interrupt_test"
            with (
                mock.patch("builder.jdk.fetch_adoptium_asset_for_release", return_value=asset),
                mock.patch("builder.jdk.download_file", return_value=archive_path),
                mock.patch("tarfile.TarFile.extractall", side_effect=KeyboardInterrupt("stop")),
            ):
                with self.assertRaises(KeyboardInterrupt):
                    ensure_jdk(cache_dir2, "jdk-21.0.6+7", target_os="linux", arch="x64")
            extract_dir = cache_dir2 / "jdks" / "jdk-21.0.6_7-linux-x64"
            self.assertFalse(extract_dir.exists())
            self.assertFalse(extract_dir.with_name(extract_dir.name + ".tmp").exists())


REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = REPO_ROOT / "templates"


class TestPackager(unittest.TestCase):
    def test_format_offset_field_fixed_width_no_leading_zeros(self):
        self.assertEqual(OFFSET_FIELD_WIDTH, 12)
        field = format_offset_field(1842)
        self.assertEqual(len(field), 12)
        self.assertEqual(field, "1842        ")
        self.assertFalse(field.startswith("0"))

        zero_field = format_offset_field(0)
        self.assertEqual(len(zero_field), 12)
        self.assertEqual(zero_field, "0           ")

        max_field = format_offset_field(999_999_999_999)
        self.assertEqual(len(max_field), 12)
        self.assertEqual(max_field, "999999999999")

    def test_format_offset_field_rejects_negative_and_overflow(self):
        with self.assertRaises(ValueError):
            format_offset_field(-1)
        with self.assertRaises(ValueError):
            format_offset_field(1_000_000_000_000)

    def test_render_launcher_header_preserves_exact_byte_length_and_newlines(self):
        tpl = "BUILD_ID=@@BUILD_ID@@\r\nOFFSET=@@PAYLOAD_OFFSET@@"
        lf_bytes = render_launcher_header(tpl, build_id="0123456789abcdef", newline="\n")
        self.assertNotIn(b"\r", lf_bytes)
        self.assertTrue(lf_bytes.endswith(b"\n"))
        self.assertIn(f"OFFSET={len(lf_bytes)}".encode("utf-8"), lf_bytes)

        crlf_bytes = render_launcher_header(tpl, build_id="0123456789abcdef", newline="\r\n")
        self.assertTrue(crlf_bytes.endswith(b"\r\n"))
        self.assertNotIn(b"\n", crlf_bytes.replace(b"\r\n", b""))
        self.assertIn(f"OFFSET={len(crlf_bytes)}".encode("utf-8"), crlf_bytes)

        with self.assertRaises(ValueError):
            render_launcher_header("no placeholders here", build_id="abc", newline="\n")

    def test_emit_linux_script_payload_offset_sh_syntax_and_tar_permissions(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            staging = root / "staging"
            (staging / "runner").mkdir(parents=True)
            (staging / "jre" / "bin").mkdir(parents=True)
            (staging / "jre" / "lib" / "server").mkdir(parents=True)
            (staging / "manifest.properties").write_text("build_id=abc123\n", encoding="utf-8")
            (staging / "runner" / "spinalc-runner.jar").write_bytes(b"runner-jar-bytes")
            (staging / "jre" / "bin" / "java").write_bytes(b"\x7fELF-java")
            (staging / "jre" / "lib" / "jspawnhelper").write_bytes(b"\x7fELF-spawn")
            (staging / "jre" / "lib" / "jexec").write_bytes(b"\x7fELF-jexec")
            (staging / "jre" / "lib" / "server" / "libjvm.so").write_bytes(b"\x7fELF-jvm")
            out_sh = root / "dist" / "spinalc-linux-x64.sh"

            offset = emit_linux_script(
                staging_dir=staging,
                build_id="abc123def4567890",
                output_file=out_sh,
                template_path=TEMPLATES_DIR / "launcher.sh.in",
            )
            self.assertFalse(out_sh.with_name(out_sh.name + ".tmp").exists())

            raw = out_sh.read_bytes()
            header_bytes = raw[:offset]
            self.assertNotIn(b"\r", header_bytes)
            header = header_bytes.decode("utf-8")
            self.assertIn(f"PAYLOAD_OFFSET={offset}", header)
            self.assertIn('BUILD_ID="abc123def4567890"', header)

            # Verify POSIX sh syntax check passes on header
            sh_exe = shutil.which("sh")
            self.assertIsNotNone(sh_exe, "sh executable is required for syntax check")
            header_file = root / "header.sh"
            header_file.write_bytes(header_bytes)
            proc = subprocess.run(
                [sh_exe, "-n", str(header_file)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"sh -n failed on Linux launcher header:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )

            # Verify .tar.gz starts at exact byte offset and preserves files & permissions
            tar_path = root / "extracted.tar.gz"
            tar_path.write_bytes(raw[offset:])
            with tarfile.open(tar_path, "r:gz") as tf:
                members = {m.name: m for m in tf.getmembers()}
            self.assertIn("manifest.properties", members)
            self.assertIn("runner/spinalc-runner.jar", members)
            self.assertIn("jre/bin/java", members)
            self.assertIn("jre/lib/jspawnhelper", members)
            self.assertEqual(members["jre/bin/java"].mode & 0o777, 0o755)
            self.assertEqual(members["jre/lib/jspawnhelper"].mode & 0o777, 0o755)
            self.assertEqual(members["jre/lib/jexec"].mode & 0o777, 0o755)
            self.assertEqual(members["jre/lib/server/libjvm.so"].mode & 0o777, 0o755)
            self.assertEqual(members["manifest.properties"].mode & 0o777, 0o644)

    def test_emit_windows_script_payload_offset_goto_and_valid_zip(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            staging = root / "staging"
            (staging / "runner").mkdir(parents=True)
            (staging / "jre" / "bin").mkdir(parents=True)
            (staging / "libs" / "runtime").mkdir(parents=True)
            (staging / "manifest.properties").write_text("build_id=abc123\n", encoding="utf-8")
            (staging / "runner" / "spinalc-runner.jar").write_bytes(b"runner-jar-bytes")
            (staging / "jre" / "bin" / "java.exe").write_bytes(b"MZ-java")
            (staging / "libs" / "runtime" / "spinalhdl-core.jar").write_bytes(b"core-jar")
            out_cmd = root / "dist" / "spinalc-windows-x64.cmd"

            offset = emit_windows_script(
                staging_dir=staging,
                build_id="abc123def4567890",
                output_file=out_cmd,
                template_path=TEMPLATES_DIR / "launcher.cmd.in",
            )
            self.assertFalse(out_cmd.with_name(out_cmd.name + ".tmp").exists())

            raw = out_cmd.read_bytes()
            header_bytes = raw[:offset]
            self.assertIn(b"\r\n", header_bytes)
            self.assertNotIn(b"\n", header_bytes.replace(b"\r\n", b""))
            header = header_bytes.decode("utf-8")
            self.assertIn(f"set /a PAYLOAD_OFFSET={offset}", header)
            self.assertIn("set BUILD_ID=abc123def4567890", header)
            self.assertIn("goto :run", header)
            # Ensure %TMP_DIR% is never inside a parenthesized `if (...)` block
            parenthesized_if_blocks = re.findall(r"(?is)\bif\b[^\r\n]*\([^)]*\)", header)
            for block in parenthesized_if_blocks:
                self.assertNotIn("%TMP_DIR%", block)

            zip_path = root / "extracted.zip"
            zip_path.write_bytes(raw[offset:])
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertEqual(zf.read("runner/spinalc-runner.jar"), b"runner-jar-bytes")
            self.assertEqual(
                names,
                {
                    "manifest.properties",
                    "runner/spinalc-runner.jar",
                    "jre/bin/java.exe",
                    "libs/runtime/spinalhdl-core.jar",
                },
            )

    def test_compute_build_id_deterministic_and_sensitive_to_os_and_jars(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rt_jar = root / "scala-library-2.13.16.jar"
            comp_jar = root / "scala-compiler-2.13.16.jar"
            plugin_jar = root / "spinalhdl-idsl-plugin_2.13-1.12.1.jar"
            runner_jar = root / "spinalc-runner.jar"
            rt_jar.write_bytes(b"rt-v1")
            comp_jar.write_bytes(b"comp-v1")
            plugin_jar.write_bytes(b"plugin-v1")
            runner_jar.write_bytes(b"runner-v1")

            deps = ResolvedDeps(
                spinal_version="1.12.1",
                scala_version="2.13.16",
                runtime_jars=[rt_jar],
                compiler_jars=[comp_jar],
                plugin_jar=plugin_jar,
            )

            id_linux_1 = compute_build_id("linux", "jdk-21.0.6+7", deps, runner_jar)
            id_linux_2 = compute_build_id("linux", "jdk-21.0.6+7", deps, runner_jar)
            self.assertEqual(id_linux_1, id_linux_2)
            self.assertEqual(len(id_linux_1), 16)
            self.assertRegex(id_linux_1, r"^[0-9a-f]{16}$")

            id_windows = compute_build_id("windows", "jdk-21.0.6+7", deps, runner_jar)
            self.assertNotEqual(id_linux_1, id_windows)

            id_other_jdk = compute_build_id("linux", "jdk-21.0.7+1", deps, runner_jar)
            self.assertNotEqual(id_linux_1, id_other_jdk)

            runner_jar.write_bytes(b"runner-v2")
            id_new_runner = compute_build_id("linux", "jdk-21.0.6+7", deps, runner_jar)
            self.assertNotEqual(id_linux_1, id_new_runner)

            rt_jar.write_bytes(b"rt-v2")
            id_new_rt = compute_build_id("linux", "jdk-21.0.6+7", deps, runner_jar)
            self.assertNotEqual(id_new_runner, id_new_rt)

    def test_assemble_runtime_staging_copies_tree_and_writes_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rt1 = root / "src" / "scala-library-2.13.16.jar"
            rt2 = root / "src" / "spinalhdl-core_2.13-1.12.1.jar"
            comp1 = root / "src" / "scala-compiler-2.13.16.jar"
            plugin = root / "src" / "spinalhdl-idsl-plugin_2.13-1.12.1.jar"
            runner = root / "src" / "runner-built.jar"
            rt1.parent.mkdir(parents=True)
            rt1.write_bytes(b"scala-lib")
            rt2.write_bytes(b"spinal-core")
            comp1.write_bytes(b"scala-comp")
            plugin.write_bytes(b"idsl-plugin")
            runner.write_bytes(b"runner-jar")

            jre_src = root / "jre_src"
            (jre_src / "bin").mkdir(parents=True)
            (jre_src / "lib").mkdir(parents=True)
            (jre_src / "bin" / "java").write_bytes(b"fake-java")
            (jre_src / "lib" / "modules").write_bytes(b"fake-modules")

            staging = root / "staging"
            staging.mkdir()
            (staging / "stale.txt").write_text("old", encoding="utf-8")

            deps = ResolvedDeps(
                spinal_version="1.12.1",
                scala_version="2.13.16",
                runtime_jars=[rt1, rt2],
                compiler_jars=[comp1],
                plugin_jar=plugin,
            )

            result = assemble_runtime_staging(
                staging_dir=staging,
                target_os="linux",
                jdk_release="jdk-21.0.6+7",
                build_id="0123456789abcdef",
                deps=deps,
                runner_jar=runner,
                jre_dir=jre_src,
            )

            self.assertEqual(result, staging)
            self.assertFalse((staging / "stale.txt").exists())
            self.assertEqual((staging / "runner" / "spinalc-runner.jar").read_bytes(), b"runner-jar")
            self.assertEqual(
                (staging / "libs" / "runtime" / "scala-library-2.13.16.jar").read_bytes(),
                b"scala-lib",
            )
            self.assertEqual(
                (staging / "libs" / "runtime" / "spinalhdl-core_2.13-1.12.1.jar").read_bytes(),
                b"spinal-core",
            )
            self.assertEqual(
                (staging / "libs" / "compiler" / "scala-compiler-2.13.16.jar").read_bytes(),
                b"scala-comp",
            )
            self.assertEqual(
                (staging / "libs" / "plugins" / "spinalhdl-idsl-plugin_2.13-1.12.1.jar").read_bytes(),
                b"idsl-plugin",
            )
            self.assertEqual((staging / "jre" / "bin" / "java").read_bytes(), b"fake-java")
            self.assertEqual((staging / "jre" / "lib" / "modules").read_bytes(), b"fake-modules")

            manifest = (staging / "manifest.properties").read_text(encoding="utf-8")
            self.assertIn("build_id=0123456789abcdef\n", manifest)
            self.assertIn("target=linux-x64\n", manifest)
            self.assertIn("spinal_version=1.12.1\n", manifest)
            self.assertIn("scala_version=2.13.16\n", manifest)
            self.assertIn("jdk_version=jdk-21.0.6+7\n", manifest)

    def test_compile_runner_jar_invokes_javac_and_jar_atomically(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            host_jdk = root / "host-jdk"
            src_dir = root / "runner" / "src"
            (src_dir / "spinalc").mkdir(parents=True)
            main_java = src_dir / "spinalc" / "Main.java"
            main_java.write_text("package spinalc; public class Main {}", encoding="utf-8")
            out_jar = root / "out" / "spinalc-runner.jar"

            calls: list[tuple[list[str], dict]] = []

            def fake_tool(_jdk, name):
                return host_jdk / "bin" / name

            def fake_run(cmd, **kwargs):
                calls.append((list(cmd), dict(kwargs)))
                if Path(cmd[0]).name == "jar":
                    jar_file = Path(cmd[cmd.index("--file") + 1])
                    jar_file.write_bytes(b"PK-fake-jar")
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

            with (
                mock.patch("builder.packager.jdk_tool", side_effect=fake_tool),
                mock.patch("builder.packager.subprocess.run", side_effect=fake_run),
            ):
                result = compile_runner_jar(host_jdk, src_dir, out_jar)

            self.assertEqual(result, out_jar)
            self.assertEqual(out_jar.read_bytes(), b"PK-fake-jar")
            self.assertFalse(out_jar.with_name(out_jar.name + ".tmp").exists())
            self.assertEqual(len(calls), 2)

            javac_cmd, javac_kw = calls[0]
            self.assertIn("--release", javac_cmd)
            self.assertEqual(javac_cmd[javac_cmd.index("--release") + 1], "21")
            self.assertIn("-encoding", javac_cmd)
            self.assertEqual(javac_cmd[javac_cmd.index("-encoding") + 1], "UTF-8")
            self.assertIn(str(main_java), javac_cmd)
            self.assertEqual(javac_kw.get("encoding"), "utf-8")
            self.assertEqual(javac_kw.get("errors"), "replace")

            jar_cmd, jar_kw = calls[1]
            self.assertIn("--create", jar_cmd)
            self.assertIn("--main-class", jar_cmd)
            self.assertEqual(jar_cmd[jar_cmd.index("--main-class") + 1], "spinalc.Main")
            self.assertNotEqual(jar_cmd[jar_cmd.index("--file") + 1], str(out_jar))
            self.assertEqual(jar_kw.get("encoding"), "utf-8")
            self.assertEqual(jar_kw.get("errors"), "replace")

    def test_compile_runner_jar_raises_when_no_java_sources(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            empty_src = root / "empty"
            empty_src.mkdir()
            with (
                mock.patch("builder.packager.jdk_tool", return_value=root / "tool"),
                self.assertRaises(FileNotFoundError),
            ):
                compile_runner_jar(root / "jdk", empty_src, root / "out.jar")

    def test_tmp_cleanup_on_failure_for_compile_and_emit(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # 1. compile_runner_jar failure cleans .tmp and keeps existing output JAR
            host_jdk = root / "host-jdk"
            src_dir = root / "runner" / "src"
            (src_dir / "spinalc").mkdir(parents=True)
            (src_dir / "spinalc" / "Main.java").write_text(
                "package spinalc; public class Main {}", encoding="utf-8"
            )
            out_jar = root / "out" / "spinalc-runner.jar"
            out_jar.parent.mkdir(parents=True)
            out_jar.write_bytes(b"previous-good-jar")

            def fake_jar_fail(cmd, **_kwargs):
                if Path(cmd[0]).name == "jar":
                    Path(cmd[cmd.index("--file") + 1]).write_bytes(b"partial-jar")
                    return subprocess.CompletedProcess(
                        args=cmd, returncode=1, stdout="", stderr="jar failed"
                    )
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

            with (
                mock.patch("builder.packager.jdk_tool", side_effect=lambda _jdk, n: host_jdk / "bin" / n),
                mock.patch("builder.packager.subprocess.run", side_effect=fake_jar_fail),
            ):
                with self.assertRaises(RuntimeError):
                    compile_runner_jar(host_jdk, src_dir, out_jar)

            self.assertFalse(out_jar.with_name(out_jar.name + ".tmp").exists())
            self.assertEqual(out_jar.read_bytes(), b"previous-good-jar")

            # 2. emit_linux_script failure cleans .tmp and keeps existing output script
            staging = root / "staging"
            (staging / "runner").mkdir(parents=True)
            (staging / "manifest.properties").write_text("build_id=abc\n", encoding="utf-8")
            (staging / "runner" / "a.txt").write_text("data", encoding="utf-8")
            out_sh = root / "dist" / "spinalc-linux-x64.sh"
            out_sh.parent.mkdir(parents=True)
            out_sh.write_bytes(b"previous-good-sh")

            with mock.patch("tarfile.TarFile.add", side_effect=RuntimeError("tar boom")):
                with self.assertRaises(RuntimeError):
                    emit_linux_script(
                        staging_dir=staging,
                        build_id="abc123def4567890",
                        output_file=out_sh,
                        template_path=TEMPLATES_DIR / "launcher.sh.in",
                    )

            self.assertFalse(out_sh.with_name(out_sh.name + ".tmp").exists())
            self.assertEqual(out_sh.read_bytes(), b"previous-good-sh")

            # 3. emit_windows_script failure cleans .tmp and .zip.tmp and keeps existing output script
            out_cmd = root / "dist" / "spinalc-windows-x64.cmd"
            out_cmd.write_bytes(b"previous-good-cmd")

            with mock.patch("zipfile.ZipFile.write", side_effect=RuntimeError("zip boom")):
                with self.assertRaises(RuntimeError):
                    emit_windows_script(
                        staging_dir=staging,
                        build_id="abc123def4567890",
                        output_file=out_cmd,
                        template_path=TEMPLATES_DIR / "launcher.cmd.in",
                    )

            self.assertFalse(out_cmd.with_name(out_cmd.name + ".tmp").exists())
            self.assertEqual(list(out_cmd.parent.glob("*.zip.tmp")), [])
            self.assertEqual(out_cmd.read_bytes(), b"previous-good-cmd")

    def test_emit_linux_script_preserves_versioned_so_and_symlinks(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            staging = root / "staging"
            (staging / "jre" / "lib" / "server").mkdir(parents=True)
            (staging / "jre" / "lib" / "libfoo.so.1").write_bytes(b"\x7fELF-so1")
            (staging / "jre" / "lib" / "libjsig.so").write_bytes(b"\x7fELF-jsig")
            symlink_path = staging / "jre" / "lib" / "server" / "libjsig.so"

            used_real_symlink = False
            try:
                os.symlink("../libjsig.so", symlink_path)
                used_real_symlink = True
            except OSError:
                # Windows without symlink privilege: create placeholder file and
                # wrap gettarinfo so TarFile.add emits a genuine SYMTYPE member.
                symlink_path.write_bytes(b"placeholder")

            out_sh = root / "spinalc-linux-x64.sh"
            orig_gettarinfo = tarfile.TarFile.gettarinfo

            def fake_gettarinfo(tf_self, name=None, arcname=None, fileobj=None):
                info = orig_gettarinfo(tf_self, name=name, arcname=arcname, fileobj=fileobj)
                if not used_real_symlink and arcname == "jre/lib/server/libjsig.so":
                    info.type = tarfile.SYMTYPE
                    info.linkname = "../libjsig.so"
                    info.size = 0
                return info

            with mock.patch.object(tarfile.TarFile, "gettarinfo", new=fake_gettarinfo):
                offset = emit_linux_script(
                    staging_dir=staging,
                    build_id="abc123def4567890",
                    output_file=out_sh,
                    template_path=TEMPLATES_DIR / "launcher.sh.in",
                )

            raw = out_sh.read_bytes()
            tar_path = root / "payload.tar.gz"
            tar_path.write_bytes(raw[offset:])
            with tarfile.open(tar_path, "r:gz") as tf:
                members = {m.name: m for m in tf.getmembers()}

            self.assertIn("jre/lib/libfoo.so.1", members)
            self.assertEqual(members["jre/lib/libfoo.so.1"].mode & 0o777, 0o755)
            self.assertIn("jre/lib/server/libjsig.so", members)
            self.assertTrue(members["jre/lib/server/libjsig.so"].issym())
            self.assertEqual(members["jre/lib/server/libjsig.so"].linkname, "../libjsig.so")

    def test_linux_launcher_sh_invoked_from_cwd_and_split_traps(self):
        sh_exe = shutil.which("sh")
        if sh_exe is None:
            self.skipTest("sh executable not available")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            staging = root / "staging"
            (staging / "jre" / "bin").mkdir(parents=True)
            (staging / "runner").mkdir(parents=True)
            (staging / "manifest.properties").write_text("build_id=1111222233334444\n", encoding="utf-8")
            (staging / "runner" / "spinalc-runner.jar").write_bytes(b"fake-jar")
            (staging / "jre" / "bin" / "java").write_text(
                '#!/bin/sh\necho "JAVA_OK:$*"\n', encoding="utf-8", newline="\n"
            )

            out_sh = root / "spinalc-linux-x64.sh"
            offset = emit_linux_script(
                staging_dir=staging,
                build_id="1111222233334444",
                output_file=out_sh,
                template_path=TEMPLATES_DIR / "launcher.sh.in",
            )
            header = out_sh.read_bytes()[:offset].decode("utf-8")
            self.assertIn("trap 'rm -rf \"$TMP_DIR\"; exit 130' INT", header)
            self.assertIn("trap 'rm -rf \"$TMP_DIR\"; exit 143' TERM", header)

            cache_dir = root / "sh_cache"
            env = os.environ.copy()
            if os.name == "nt":
                # Convert drive path to POSIX path for MSYS tar
                env["SPINALC_CACHE_DIR"] = "/" + cache_dir.as_posix().replace(":", "")
            else:
                env["SPINALC_CACHE_DIR"] = str(cache_dir)

            # Invoke with bare filename from CWD (no '/' in $0)
            p1 = subprocess.run(
                [sh_exe, out_sh.name, "--version", "arg with spaces"],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            self.assertEqual(
                p1.returncode,
                0,
                f"sh from CWD failed:\nSTDOUT:\n{p1.stdout}\nSTDERR:\n{p1.stderr}",
            )
            self.assertIn("JAVA_OK:", p1.stdout)
            self.assertIn("--version arg with spaces", p1.stdout)
            self.assertTrue((cache_dir / "runtime" / "1111222233334444" / ".ready").is_file())

            # Second invocation hits cache
            p2 = subprocess.run(
                [sh_exe, out_sh.name, "--second"],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            self.assertEqual(p2.returncode, 0)
            self.assertIn("--second", p2.stdout)

    def test_windows_launcher_cmd_extracts_with_spaces_parens_and_trailing_backslash(self):
        if os.name != "nt":
            self.skipTest("cmd.exe test only runs on Windows")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            staging = root / "staging"
            (staging / "jre" / "bin").mkdir(parents=True)
            (staging / "runner").mkdir(parents=True)
            (staging / "manifest.properties").write_text("build_id=aaaabbbbccccdddd\n", encoding="utf-8")
            (staging / "runner" / "spinalc-runner.jar").write_bytes(b"fake-runner-jar")
            (staging / "jre" / "bin" / "java.exe").write_bytes(b"not-a-real-exe")

            out_cmd = root / "spinalc test (1).cmd"
            offset = emit_windows_script(
                staging_dir=staging,
                build_id="aaaabbbbccccdddd",
                output_file=out_cmd,
                template_path=TEMPLATES_DIR / "launcher.cmd.in",
            )
            header = out_cmd.read_bytes()[:offset].decode("utf-8")
            self.assertIn("if %ERRORLEVEL% neq 0 goto :extract_failed", header)
            self.assertIn("Directory]::Move", header)

            cache_dir = root / "win cache (1)"
            env = os.environ.copy()
            # Trailing backslash + spaces + parentheses
            env["SPINALC_CACHE_DIR"] = str(cache_dir) + "\\"

            subprocess.run(
                ["cmd.exe", "/c", str(out_cmd), "--version"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )

            runtime_parent = cache_dir / "runtime"
            runtime_dir = runtime_parent / "aaaabbbbccccdddd"
            self.assertTrue((runtime_dir / ".ready").is_file())
            self.assertEqual(
                (runtime_dir / "manifest.properties").read_text(encoding="utf-8"),
                "build_id=aaaabbbbccccdddd\n",
            )
            self.assertEqual(
                (runtime_dir / "runner" / "spinalc-runner.jar").read_bytes(),
                b"fake-runner-jar",
            )
            self.assertFalse((runtime_dir / "payload.zip").exists())
            self.assertEqual(list(runtime_parent.glob("*.tmp.*")), [])


class TestBuildEntrypoint(unittest.TestCase):
    def test_parse_args_defaults(self):
        args = build.parse_args([])
        self.assertEqual(args.target, "all")
        self.assertEqual(args.spinal_version, "latest")
        self.assertEqual(args.scala_version, "auto")
        self.assertEqual(args.jdk_major, 21)
        self.assertEqual(args.cache_dir, build.REPO_ROOT / ".build-cache")
        self.assertEqual(args.out_dir, build.REPO_ROOT / "dist")

    def test_parse_args_custom_options(self):
        args = build.parse_args(
            [
                "--target",
                "linux",
                "--spinal-version",
                "1.12.1",
                "--scala-version",
                "2.13.16",
                "--jdk-major",
                "21",
                "--cache-dir",
                "/tmp/my-cache",
                "--out-dir",
                "/tmp/my-dist",
            ]
        )
        self.assertEqual(args.target, "linux")
        self.assertEqual(args.spinal_version, "1.12.1")
        self.assertEqual(args.scala_version, "2.13.16")
        self.assertEqual(args.jdk_major, 21)
        self.assertEqual(args.cache_dir, Path("/tmp/my-cache"))
        self.assertEqual(args.out_dir, Path("/tmp/my-dist"))

    def test_build_artifacts_orchestrates_linux_and_windows(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cache_dir = root / "cache"
            out_dir = root / "dist"
            host_jdk = root / "jdks" / "win-x64"
            linux_jdk = root / "jdks" / "linux-x64"
            host_java = host_jdk / "bin" / "java.exe"

            deps = ResolvedDeps(
                spinal_version="1.12.1",
                scala_version="2.13.16",
                runtime_jars=[root / "scala-library-2.13.16.jar", root / "spinalhdl-core_2.13-1.12.1.jar"],
                compiler_jars=[root / "scala-compiler-2.13.16.jar"],
                plugin_jar=root / "spinalhdl-idsl-plugin_2.13-1.12.1.jar",
            )

            ensure_jdk_calls: list[tuple[Path, str, str, str]] = []

            def fake_ensure_jdk(cdir, rel, target_os, arch="x64"):
                ensure_jdk_calls.append((cdir, rel, target_os, arch))
                return host_jdk if target_os == "windows" else linux_jdk

            def fake_compile_runner(host_jdk, runner_src_dir, output_jar):
                output_jar.parent.mkdir(parents=True, exist_ok=True)
                output_jar.write_bytes(b"runner-jar")
                return output_jar

            def fake_build_jre(host_jdk, target_jdk, modules, output_jre_dir):
                output_jre_dir.mkdir(parents=True, exist_ok=True)
                return output_jre_dir

            def fake_assemble(staging_dir, target_os, jdk_release, build_id, deps, runner_jar, jre_dir):
                staging_dir.mkdir(parents=True, exist_ok=True)
                return staging_dir

            def fake_emit_linux(staging_dir, build_id, output_file, template_path):
                output_file.parent.mkdir(parents=True, exist_ok=True)
                output_file.write_bytes(b"linux-script-payload")
                return 20

            def fake_emit_windows(staging_dir, build_id, output_file, template_path):
                output_file.parent.mkdir(parents=True, exist_ok=True)
                output_file.write_bytes(b"windows-script-payload")
                return 22

            with (
                mock.patch("build.detect_host_os", return_value="windows"),
                mock.patch("build.detect_host_arch", return_value="x64"),
                mock.patch("build.resolve_pinned_jdk_release", return_value="jdk-21.0.6+7") as mock_pin,
                mock.patch("build.ensure_jdk", side_effect=fake_ensure_jdk),
                mock.patch("build.jdk_tool", return_value=host_java) as mock_tool,
                mock.patch("build.resolve_spinal_dependencies", return_value=deps) as mock_deps,
                mock.patch("build.compile_runner_jar", side_effect=fake_compile_runner) as mock_compile,
                mock.patch("build.compute_required_modules", return_value=["java.base", "java.logging"]) as mock_mods,
                mock.patch("build.build_minimal_jre", side_effect=fake_build_jre) as mock_jre,
                mock.patch(
                    "build.compute_build_id",
                    side_effect=lambda target_os, jdk_release, deps, runner_jar: f"id-{target_os}",
                ) as mock_bid,
                mock.patch("build.assemble_runtime_staging", side_effect=fake_assemble) as mock_stage,
                mock.patch("build.emit_linux_script", side_effect=fake_emit_linux) as mock_linux,
                mock.patch("build.emit_windows_script", side_effect=fake_emit_windows) as mock_win,
            ):
                outputs = build.build_artifacts(
                    targets=["linux", "windows"],
                    spinal_version="1.12.1",
                    scala_version="auto",
                    jdk_major=21,
                    cache_dir=cache_dir,
                    out_dir=out_dir,
                )

            self.assertEqual(
                outputs,
                {
                    "linux": out_dir.resolve() / "spinalc-linux-x64.sh",
                    "windows": out_dir.resolve() / "spinalc-windows-x64.cmd",
                },
            )
            mock_pin.assert_called_once_with(jdk_major=21, host_os="windows")
            # Host Windows JDK fetched once and reused for windows target; Linux JDK fetched once
            self.assertEqual(
                ensure_jdk_calls,
                [
                    (cache_dir.resolve(), "jdk-21.0.6+7", "windows", "x64"),
                    (cache_dir.resolve(), "jdk-21.0.6+7", "linux", "x64"),
                ],
            )
            mock_tool.assert_called_once_with(host_jdk, "java")
            mock_deps.assert_called_once_with(
                java_exe=host_java,
                cache_dir=cache_dir.resolve(),
                spinal_version="1.12.1",
                scala_version="auto",
            )
            self.assertEqual(mock_compile.call_count, 1)
            self.assertEqual(mock_compile.call_args.kwargs["runner_src_dir"], build.REPO_ROOT / "runner" / "src")
            # compute_required_modules gets all runtime + compiler + plugin + runner JARs
            mod_jars = mock_mods.call_args[0][1]
            self.assertEqual(len(mod_jars), 5)
            self.assertEqual(mock_mods.call_args.kwargs["jdk_major"], 21)

            self.assertEqual(mock_jre.call_count, 2)
            self.assertEqual(mock_jre.call_args_list[0].kwargs["target_jdk"], linux_jdk)
            self.assertEqual(mock_jre.call_args_list[1].kwargs["target_jdk"], host_jdk)
            self.assertEqual(mock_bid.call_count, 2)
            self.assertEqual(mock_stage.call_count, 2)
            mock_linux.assert_called_once()
            self.assertEqual(mock_linux.call_args.kwargs["build_id"], "id-linux")
            self.assertEqual(
                mock_linux.call_args.kwargs["template_path"],
                build.REPO_ROOT / "templates" / "launcher.sh.in",
            )
            mock_win.assert_called_once()
            self.assertEqual(mock_win.call_args.kwargs["build_id"], "id-windows")
            self.assertEqual(
                mock_win.call_args.kwargs["template_path"],
                build.REPO_ROOT / "templates" / "launcher.cmd.in",
            )

    def test_build_artifacts_rejects_invalid_target(self):
        with self.assertRaises(ValueError):
            build.build_artifacts(targets=["macos"])

    def test_build_artifacts_rejects_empty_and_bare_str_targets(self):
        with self.assertRaises(ValueError):
            build.build_artifacts(targets=[])
        with self.assertRaises(TypeError):
            build.build_artifacts(targets="linux")  # type: ignore[arg-type]

    def test_build_artifacts_deduplicates_targets_preserving_order(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cache_dir = root / "cache"
            out_dir = root / "dist"
            host_jdk = root / "jdks" / "linux-x64"
            host_java = host_jdk / "bin" / "java"
            deps = ResolvedDeps(
                spinal_version="1.12.1",
                scala_version="2.13.16",
                runtime_jars=[root / "scala-library-2.13.16.jar"],
                compiler_jars=[root / "scala-compiler-2.13.16.jar"],
                plugin_jar=root / "spinalhdl-idsl-plugin_2.13-1.12.1.jar",
            )

            def fake_compile_runner(host_jdk, runner_src_dir, output_jar):
                output_jar.parent.mkdir(parents=True, exist_ok=True)
                output_jar.write_bytes(b"runner-jar")
                return output_jar

            def fake_build_jre(host_jdk, target_jdk, modules, output_jre_dir):
                output_jre_dir.mkdir(parents=True, exist_ok=True)
                return output_jre_dir

            def fake_assemble(staging_dir, target_os, jdk_release, build_id, deps, runner_jar, jre_dir):
                staging_dir.mkdir(parents=True, exist_ok=True)
                return staging_dir

            def fake_emit_linux(staging_dir, build_id, output_file, template_path):
                output_file.parent.mkdir(parents=True, exist_ok=True)
                output_file.write_bytes(b"linux-script")
                return 12

            with (
                mock.patch("build.detect_host_os", return_value="linux"),
                mock.patch("build.detect_host_arch", return_value="x64"),
                mock.patch("build.resolve_pinned_jdk_release", return_value="jdk-21.0.6+7"),
                mock.patch("build.ensure_jdk", return_value=host_jdk),
                mock.patch("build.jdk_tool", return_value=host_java),
                mock.patch("build.resolve_spinal_dependencies", return_value=deps),
                mock.patch("build.compile_runner_jar", side_effect=fake_compile_runner),
                mock.patch("build.compute_required_modules", return_value=["java.base"]),
                mock.patch("build.build_minimal_jre", side_effect=fake_build_jre) as mock_jre,
                mock.patch("build.compute_build_id", return_value="id-linux") as mock_bid,
                mock.patch("build.assemble_runtime_staging", side_effect=fake_assemble) as mock_stage,
                mock.patch("build.emit_linux_script", side_effect=fake_emit_linux) as mock_linux,
            ):
                outputs = build.build_artifacts(
                    targets=["linux", "linux"],
                    cache_dir=cache_dir,
                    out_dir=out_dir,
                )

            self.assertEqual(outputs, {"linux": out_dir.resolve() / "spinalc-linux-x64.sh"})
            self.assertEqual(mock_jre.call_count, 1)
            self.assertEqual(mock_bid.call_count, 1)
            self.assertEqual(mock_stage.call_count, 1)
            mock_linux.assert_called_once()

    def test_main_dispatches_targets(self):
        with mock.patch("build.build_artifacts", return_value={}) as mock_build:
            rc_all = build.main(["--target", "all"])
        self.assertEqual(rc_all, 0)
        mock_build.assert_called_once_with(
            targets=["linux", "windows"],
            spinal_version="latest",
            scala_version="auto",
            jdk_major=21,
            cache_dir=build.REPO_ROOT / ".build-cache",
            out_dir=build.REPO_ROOT / "dist",
        )

        with mock.patch("build.build_artifacts", return_value={}) as mock_build_win:
            rc_win = build.main(["--target", "windows", "--spinal-version", "1.12.1"])
        self.assertEqual(rc_win, 0)
        mock_build_win.assert_called_once_with(
            targets=["windows"],
            spinal_version="1.12.1",
            scala_version="auto",
            jdk_major=21,
            cache_dir=build.REPO_ROOT / ".build-cache",
            out_dir=build.REPO_ROOT / "dist",
        )


if __name__ == "__main__":
    unittest.main()

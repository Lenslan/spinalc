# Offline Single-File SpinalHDL Compiler (`spinalc`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a pure-Python cross-platform packager (`build.py`) and zero-dependency Java compilation driver (`spinalc-runner.jar`) that produce fully offline, single-file SpinalHDL compiler scripts for Linux x64 (`dist/spinalc-linux-x64.sh`) and Windows x64 (`dist/spinalc-windows-x64.cmd`) with SHA-256 incremental compilation caching.

**Architecture:** Build-time `build.py` downloads Adoptium Temurin JDK 21 (host + target) and a build-time Coursier JAR into `.build-cache/`, resolves the latest SpinalHDL + matching Scala 2.13 JARs, compiles `spinalc-runner.jar`, runs cross-platform `jlink` to produce minimal JREs, and emits self-extracting `.sh` / `.cmd` scripts with exact byte-offset payloads. At runtime, the script atomically extracts once to the user cache and launches `jre/bin/java -Dspinalc.home=... -jar spinalc-runner.jar`, which handles source discovery, SHA-256 build caching, `@argfile` `scalac` invocation with `spinalhdl-idsl-plugin`, bytecode `main` discovery, and isolated RTL elaboration.

**Tech Stack:** Python 3.13+ (standard library only), Java 21 (standard library only), Scala 2.13, SpinalHDL (latest release on Maven Central), Adoptium Temurin JDK 21 LTS, Coursier (build-time only), POSIX `sh`, Windows Batch + PowerShell `.NET ZipFile` (first-run extraction only).

**Note on Version Control:** This workspace is not currently a git repository; skip git commit commands unless the user initializes git.

---

### Task 1: Maven Latest Version Discovery & Coursier Dependency Fetch (`builder/deps.py`)

**Files:**
- Create: `builder/__init__.py`
- Create: `builder/deps.py`
- Create: `tests/__init__.py`
- Create: `tests/test_builder.py`

- [ ] **Step 1: Write failing unit tests for Maven metadata parsing, Scala version extraction, and compiler/runtime JAR separation**

Create `tests/__init__.py` (empty) and `tests/test_builder.py`:

```python
import unittest
from pathlib import Path
from builder.deps import (
    parse_latest_release_from_metadata,
    extract_scala_version_from_jars,
    partition_compiler_jars,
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

    def test_extract_scala_version_from_jars(self):
        jars = [
            Path("/cache/spinalhdl-core_2.13-1.12.1.jar"),
            Path("/cache/scala-library-2.13.16.jar"),
            Path("/cache/scala-reflect-2.13.16.jar"),
        ]
        self.assertEqual(extract_scala_version_from_jars(jars), "2.13.16")

    def test_partition_compiler_jars_excludes_runtime_duplicates(self):
        runtime = [
            Path("/a/scala-library-2.13.16.jar"),
            Path("/a/scala-reflect-2.13.16.jar"),
            Path("/a/spinalhdl-core_2.13-1.12.1.jar"),
        ]
        compiler_all = [
            Path("/a/scala-library-2.13.16.jar"),
            Path("/a/scala-reflect-2.13.16.jar"),
            Path("/a/scala-compiler-2.13.16.jar"),
            Path("/a/jna-5.15.0.jar"),
        ]
        compiler_only = partition_compiler_jars(compiler_all, runtime)
        self.assertEqual(
            [p.name for p in compiler_only],
            ["scala-compiler-2.13.16.jar", "jna-5.15.0.jar"],
        )


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_builder.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'builder'`

- [ ] **Step 3: Implement `builder/__init__.py` and `builder/deps.py`**

Create `builder/__init__.py` (empty) and `builder/deps.py`:

```python
from __future__ import annotations

import os
import re
import subprocess
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

MAVEN_CENTRAL = "https://repo1.maven.org/maven2"
SPINAL_METADATA_URL = (
    f"{MAVEN_CENTRAL}/com/github/spinalhdl/spinalhdl-core_2.13/maven-metadata.xml"
)
COURSIER_JAR_URL = (
    "https://github.com/coursier/launchers/raw/master/coursier"
)
COURSIER_BOOTSTRAP_JAR_URL = (
    f"{MAVEN_CENTRAL}/io/get-coursier/coursier-cli_2.12/2.1.24/coursier-cli_2.12-2.1.24.jar"
)
COURSIER_STANDALONE_URL = (
    "https://github.com/coursier/coursier/releases/download/v2.1.24/coursier.jar"
)


@dataclass(frozen=True)
class ResolvedDeps:
    spinal_version: str
    scala_version: str
    runtime_jars: list[Path]
    compiler_jars: list[Path]
    plugin_jar: Path


def download_file(url: str, dest: Path, label: str = "") -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "spinalc-builder/1.0"})
    desc = label or dest.name
    print(f"[download] {desc} <- {url}")
    with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as out:
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            out.write(chunk)
    tmp.replace(dest)
    return dest


def parse_latest_release_from_metadata(xml_text: str) -> str:
    root = ET.fromstring(xml_text)
    versioning = root.find("versioning")
    if versioning is None:
        raise ValueError("Invalid maven-metadata.xml: missing <versioning>")

    def is_stable(v: str) -> bool:
        upper = v.upper()
        return not any(tok in upper for tok in ("SNAPSHOT", "RC", "ALPHA", "BETA", "M"))

    release_el = versioning.find("release")
    if release_el is not None and release_el.text and is_stable(release_el.text.strip()):
        return release_el.text.strip()

    versions = [
        el.text.strip()
        for el in versioning.findall("./versions/version")
        if el.text and is_stable(el.text.strip())
    ]
    if not versions:
        raise ValueError("No stable release versions found in maven-metadata.xml")
    return versions[-1]


def fetch_latest_spinal_version() -> str:
    req = urllib.request.Request(
        SPINAL_METADATA_URL, headers={"User-Agent": "spinalc-builder/1.0"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        xml_text = resp.read().decode("utf-8")
    return parse_latest_release_from_metadata(xml_text)


def extract_scala_version_from_jars(jars: Iterable[Path]) -> str:
    pattern = re.compile(r"^scala-library-(2\.13\.\d+)\.jar$")
    for jar in jars:
        m = pattern.match(jar.name)
        if m:
            return m.group(1)
    raise ValueError("Could not find scala-library-2.13.x.jar in resolved runtime JARs")


def partition_compiler_jars(
    compiler_all: Iterable[Path], runtime_jars: Iterable[Path]
) -> list[Path]:
    runtime_names = {p.name for p in runtime_jars}
    seen: set[str] = set()
    result: list[Path] = []
    for jar in compiler_all:
        if jar.name not in runtime_names and jar.name not in seen:
            seen.add(jar.name)
            result.append(jar)
    return result


def ensure_coursier_jar(cache_dir: Path) -> Path:
    jar_path = cache_dir / "tools" / "coursier.jar"
    return download_file(COURSIER_STANDALONE_URL, jar_path, label="coursier.jar")


def _coursier_fetch(
    java_exe: Path,
    coursier_jar: Path,
    cs_cache: Path,
    coords: list[str],
    extra_args: list[str] | None = None,
) -> list[Path]:
    cs_cache.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(java_exe),
        "-jar",
        str(coursier_jar),
        "fetch",
        "--cache",
        str(cs_cache),
        *(extra_args or []),
        *coords,
    ]
    env = os.environ.copy()
    env["COURSIER_CACHE"] = str(cs_cache)
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Coursier fetch failed for {coords}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    jars = [Path(line.strip()) for line in proc.stdout.splitlines() if line.strip()]
    for jar in jars:
        if not jar.is_file():
            raise FileNotFoundError(f"Coursier returned missing JAR: {jar}")
    return jars


def resolve_spinal_dependencies(
    java_exe: Path,
    cache_dir: Path,
    spinal_version: str = "latest",
    scala_version: str = "auto",
) -> ResolvedDeps:
    if spinal_version == "latest":
        spinal_version = fetch_latest_spinal_version()
        print(f"[deps] Latest SpinalHDL release: {spinal_version}")

    coursier_jar = ensure_coursier_jar(cache_dir)
    cs_cache = cache_dir / "coursier"

    runtime_coords = [
        f"com.github.spinalhdl:spinalhdl-core_2.13:{spinal_version}",
        f"com.github.spinalhdl:spinalhdl-lib_2.13:{spinal_version}",
    ]
    print(f"[deps] Resolving runtime JARs for SpinalHDL {spinal_version}...")
    runtime_jars = _coursier_fetch(java_exe, coursier_jar, cs_cache, runtime_coords)

    if scala_version == "auto":
        scala_version = extract_scala_version_from_jars(runtime_jars)
        print(f"[deps] Auto-detected matching Scala version: {scala_version}")

    # Ensure scala-reflect is always in runtime jars alongside scala-library
    reflect_jars = _coursier_fetch(
        java_exe,
        coursier_jar,
        cs_cache,
        [f"org.scala-lang:scala-reflect:{scala_version}"],
    )
    runtime_by_name = {p.name: p for p in runtime_jars}
    for p in reflect_jars:
        runtime_by_name.setdefault(p.name, p)
    runtime_jars = sorted(runtime_by_name.values(), key=lambda p: p.name)

    print(f"[deps] Resolving Scala {scala_version} compiler JARs...")
    compiler_all = _coursier_fetch(
        java_exe,
        coursier_jar,
        cs_cache,
        [f"org.scala-lang:scala-compiler:{scala_version}"],
    )
    compiler_jars = sorted(
        partition_compiler_jars(compiler_all, runtime_jars), key=lambda p: p.name
    )

    print(f"[deps] Resolving spinalhdl-idsl-plugin_2.13:{spinal_version}...")
    plugin_jars = _coursier_fetch(
        java_exe,
        coursier_jar,
        cs_cache,
        [f"com.github.spinalhdl:spinalhdl-idsl-plugin_2.13:{spinal_version}"],
        extra_args=["--intransitive"],
    )
    if len(plugin_jars) != 1:
        raise RuntimeError(f"Expected 1 plugin JAR, got: {plugin_jars}")

    return ResolvedDeps(
        spinal_version=spinal_version,
        scala_version=scala_version,
        runtime_jars=runtime_jars,
        compiler_jars=compiler_jars,
        plugin_jar=plugin_jars[0],
    )
```

- [ ] **Step 4: Run unit tests and verify they pass**

Run: `python -m unittest tests/test_builder.py -v`
Expected: PASS (4 tests OK)

---

### Task 2: Adoptium Temurin JDK 21 Acquisition, `jdeps` Module Analysis & Cross-Platform `jlink` (`builder/jdk.py`)

**Files:**
- Create: `builder/jdk.py`
- Modify: `tests/test_builder.py`

- [ ] **Step 1: Add unit tests for Adoptium asset parsing, host OS mapping, and `jdeps` module union logic**

Append to `tests/test_builder.py`:

```python
from builder.jdk import (
    BASELINE_JRE_MODULES,
    parse_adoptium_release_asset,
    merge_jre_modules,
    find_jdk_home_in_dir,
)
import tempfile


class TestJdk(unittest.TestCase):
    def test_parse_adoptium_release_asset_picks_matching_os_arch(self):
        payload = [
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
        asset = parse_adoptium_release_asset(payload, target_os="linux")
        self.assertEqual(asset.release_name, "jdk-21.0.6+7")
        self.assertEqual(asset.url, "https://example.invalid/linux.tar.gz")
        self.assertTrue(asset.filename.endswith(".tar.gz"))

    def test_merge_jre_modules_includes_baseline_and_detected(self):
        merged = merge_jre_modules("java.base,java.sql,java.xml\n")
        self.assertIn("java.sql", merged)
        for mod in BASELINE_JRE_MODULES:
            self.assertIn(mod, merged)

    def test_find_jdk_home_in_dir_detects_nested_root(self):
        with tempfile.TemporaryDirectory() as td:
            nested = Path(td) / "jdk-21.0.6+7"
            (nested / "jmods").mkdir(parents=True)
            (nested / "bin").mkdir(parents=True)
            self.assertEqual(find_jdk_home_in_dir(Path(td)), nested)
```

- [ ] **Step 2: Run tests to verify the new JDK tests fail**

Run: `python -m unittest tests/test_builder.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'builder.jdk'`

- [ ] **Step 3: Implement `builder/jdk.py`**

Create `builder/jdk.py`:

```python
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import tarfile
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from builder.deps import download_file

BASELINE_JRE_MODULES = (
    "java.base",
    "java.compiler",
    "java.instrument",
    "java.logging",
    "java.management",
    "java.naming",
    "java.xml",
    "jdk.unsupported",
)


@dataclass(frozen=True)
class JdkAsset:
    release_name: str
    semver: str
    target_os: str
    filename: str
    url: str


def detect_host_os() -> str:
    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        return "windows"
    if sys_name == "linux":
        return "linux"
    if sys_name == "darwin":
        return "mac"
    raise RuntimeError(f"Unsupported host OS: {sys_name}")


def detect_host_arch() -> str:
    mach = platform.machine().lower()
    if mach in ("amd64", "x86_64", "x64"):
        return "x64"
    if mach in ("arm64", "aarch64"):
        return "aarch64"
    raise RuntimeError(f"Unsupported host architecture: {mach}")


def _fetch_json(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "spinalc-builder/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_adoptium_release_asset(items: list[dict[str, Any]], target_os: str) -> JdkAsset:
    for item in items:
        binary = item.get("binary", {})
        if binary.get("os") == target_os and binary.get("image_type") == "jdk":
            pkg = binary["package"]
            return JdkAsset(
                release_name=item["release_name"],
                semver=item.get("version", {}).get("semver", item["release_name"]),
                target_os=target_os,
                filename=pkg["name"],
                url=pkg["link"],
            )
    raise ValueError(f"No Adoptium JDK asset found for os={target_os}")


def resolve_pinned_jdk_release(jdk_major: int = 21, host_os: str | None = None) -> str:
    host = host_os or detect_host_os()
    arch = detect_host_arch()
    url = (
        f"https://api.adoptium.net/v3/assets/latest/{jdk_major}/hotspot"
        f"?os={host}&architecture={arch}&image_type=jdk"
    )
    items = _fetch_json(url)
    asset = parse_adoptium_release_asset(items, target_os=host)
    return asset.release_name


def fetch_adoptium_asset_for_release(
    release_name: str, target_os: str, arch: str = "x64"
) -> JdkAsset:
    encoded = urllib.parse.quote(release_name, safe="")
    url = (
        f"https://api.adoptium.net/v3/assets/release_name/eclipse/{encoded}"
        f"?os={target_os}&architecture={arch}&image_type=jdk&jvm_impl=hotspot&vendor=eclipse"
    )
    data = _fetch_json(url)
    # release_name endpoint returns a single release dict with "binaries": [...]
    binaries = data.get("binaries", [])
    items = [
        {
            "release_name": data["release_name"],
            "version": data.get("version_data", {}),
            "binary": b,
        }
        for b in binaries
    ]
    return parse_adoptium_release_asset(items, target_os=target_os)


def find_jdk_home_in_dir(extract_root: Path) -> Path:
    if (extract_root / "jmods").is_dir() and (extract_root / "bin").is_dir():
        return extract_root
    for child in sorted(extract_root.iterdir()):
        if child.is_dir():
            if (child / "jmods").is_dir() and (child / "bin").is_dir():
                return child
            # macOS layout: Contents/Home
            mac_home = child / "Contents" / "Home"
            if (mac_home / "jmods").is_dir() and (mac_home / "bin").is_dir():
                return mac_home
    raise FileNotFoundError(f"Could not locate JDK home inside {extract_root}")


def _extract_archive(archive: Path, dest_dir: Path) -> None:
    tmp_dir = dest_dir.with_name(dest_dir.name + ".tmp")
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive, "r") as zf:
            zf.extractall(tmp_dir)
    elif archive.name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(archive, "r:gz") as tf:
            tf.extractall(tmp_dir, filter="data")
    else:
        raise ValueError(f"Unsupported JDK archive format: {archive.name}")
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    tmp_dir.replace(dest_dir)


def ensure_jdk(
    cache_dir: Path, release_name: str, target_os: str, arch: str = "x64"
) -> Path:
    safe_rel = release_name.replace("+", "_")
    extract_dir = cache_dir / "jdks" / f"{safe_rel}-{target_os}-{arch}"
    marker = extract_dir / ".extracted"
    if marker.is_file():
        return find_jdk_home_in_dir(extract_dir)

    asset = fetch_adoptium_asset_for_release(release_name, target_os=target_os, arch=arch)
    archive = download_file(
        asset.url,
        cache_dir / "downloads" / asset.filename,
        label=f"Temurin {release_name} ({target_os}/{arch})",
    )
    print(f"[jdk] Extracting {archive.name}...")
    _extract_archive(archive, extract_dir)
    marker.write_text(release_name, encoding="utf-8")
    return find_jdk_home_in_dir(extract_dir)


def jdk_tool(jdk_home: Path, tool_name: str) -> Path:
    ext = ".exe" if detect_host_os() == "windows" else ""
    path = jdk_home / "bin" / f"{tool_name}{ext}"
    if not path.is_file():
        raise FileNotFoundError(f"JDK tool not found: {path}")
    return path


def merge_jre_modules(jdeps_output: str) -> list[str]:
    modules = set(BASELINE_JRE_MODULES)
    for token in jdeps_output.replace("\r", "").replace("\n", ",").split(","):
        mod = token.strip()
        if mod and mod != "unnamed module":
            modules.add(mod)
    return sorted(modules)


def compute_required_modules(host_jdk: Path, jars: list[Path], jdk_major: int = 21) -> list[str]:
    jdeps_exe = jdk_tool(host_jdk, "jdeps")
    cp = os.pathsep.join(str(j) for j in jars)
    cmd = [
        str(jdeps_exe),
        "--multi-release",
        str(jdk_major),
        "--ignore-missing-deps",
        "--print-module-deps",
        "--class-path",
        cp,
        *[str(j) for j in jars],
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        print(f"[jdk] jdeps returned {proc.returncode}; falling back to baseline modules.")
        return sorted(BASELINE_JRE_MODULES)
    return merge_jre_modules(proc.stdout)


def build_minimal_jre(
    host_jdk: Path,
    target_jdk: Path,
    modules: list[str],
    output_jre_dir: Path,
) -> Path:
    jlink_exe = jdk_tool(host_jdk, "jlink")
    if output_jre_dir.exists():
        shutil.rmtree(output_jre_dir)
    output_jre_dir.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(jlink_exe),
        "--module-path",
        str(target_jdk / "jmods"),
        "--add-modules",
        ",".join(modules),
        "--strip-debug",
        "--no-man-pages",
        "--no-header-files",
        "--compress=zip-6",
        "--output",
        str(output_jre_dir),
    ]
    print(f"[jlink] Creating minimal JRE ({len(modules)} modules) -> {output_jre_dir}")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"jlink failed:\nCMD: {' '.join(cmd)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return output_jre_dir
```

- [ ] **Step 4: Run tests to verify all Task 1 + Task 2 tests pass**

Run: `python -m unittest tests/test_builder.py -v`
Expected: PASS (7 tests OK)

---

### Task 3: Self-Extracting Launcher Templates & Single-File Packager (`templates/`, `builder/packager.py`)

**Files:**
- Create: `templates/launcher.sh.in`
- Create: `templates/launcher.cmd.in`
- Create: `builder/packager.py`
- Modify: `tests/test_builder.py`

- [ ] **Step 1: Add unit tests for header offset substitution, Linux `.sh` payload round-trip + `sh -n`, and Windows `.cmd` payload round-trip**

Append to `tests/test_builder.py`:

```python
import tarfile
import zipfile
from builder.packager import (
    format_offset_field,
    render_launcher_header,
    emit_linux_script,
    emit_windows_script,
)


class TestPackager(unittest.TestCase):
    def test_format_offset_field_fixed_width_no_leading_zeros(self):
        field = format_offset_field(1842)
        self.assertEqual(len(field), 12)
        self.assertEqual(field, "1842        ")

    def test_emit_linux_script_payload_offset_exact_and_valid_tar_gz(self):
        with tempfile.TemporaryDirectory() as td:
            staging = Path(td) / "staging"
            (staging / "runner").mkdir(parents=True)
            (staging / "manifest.properties").write_text("build_id=abc123\n", encoding="utf-8")
            (staging / "runner" / "hello.txt").write_text("world", encoding="utf-8")
            out_sh = Path(td) / "spinalc-linux-x64.sh"

            offset = emit_linux_script(
                staging_dir=staging,
                build_id="abc123def4567890",
                output_file=out_sh,
                template_path=Path("templates/launcher.sh.in"),
            )
            raw = out_sh.read_bytes()
            header = raw[:offset].decode("utf-8")
            self.assertNotIn("\r\n", header)
            self.assertIn(f"PAYLOAD_OFFSET={offset}", header)
            self.assertIn('BUILD_ID="abc123def4567890"', header)

            # Verify tar.gz starts at exact byte offset
            tar_bytes = raw[offset:]
            tar_path = Path(td) / "extracted.tar.gz"
            tar_path.write_bytes(tar_bytes)
            with tarfile.open(tar_path, "r:gz") as tf:
                names = set(tf.getnames())
            self.assertIn("manifest.properties", names)
            self.assertIn("runner/hello.txt", names)

    def test_emit_windows_script_payload_offset_exact_and_valid_zip(self):
        with tempfile.TemporaryDirectory() as td:
            staging = Path(td) / "staging"
            (staging / "runner").mkdir(parents=True)
            (staging / "manifest.properties").write_text("build_id=abc123\n", encoding="utf-8")
            (staging / "runner" / "hello.txt").write_text("world", encoding="utf-8")
            out_cmd = Path(td) / "spinalc-windows-x64.cmd"

            offset = emit_windows_script(
                staging_dir=staging,
                build_id="abc123def4567890",
                output_file=out_cmd,
                template_path=Path("templates/launcher.cmd.in"),
            )
            raw = out_cmd.read_bytes()
            header = raw[:offset].decode("utf-8")
            self.assertIn("\r\n", header)
            self.assertIn(f"set /a PAYLOAD_OFFSET={offset}", header)
            self.assertIn("set BUILD_ID=abc123def4567890", header)

            zip_path = Path(td) / "extracted.zip"
            zip_path.write_bytes(raw[offset:])
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
            self.assertIn("manifest.properties", names)
            self.assertIn("runner/hello.txt", names)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests/test_builder.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'builder.packager'`

- [ ] **Step 3: Create `templates/launcher.sh.in` and `templates/launcher.cmd.in`**

Create `templates/launcher.sh.in`:

```sh
#!/bin/sh
set -eu

BUILD_ID="@@BUILD_ID@@"
PAYLOAD_OFFSET=@@PAYLOAD_OFFSET@@

CACHE_ROOT="${SPINALC_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/spinalc}"
RUNTIME_DIR="$CACHE_ROOT/runtime/$BUILD_ID"

if [ ! -f "$RUNTIME_DIR/.ready" ]; then
    SELF="$0"
    case "$SELF" in
        */*) ;;
        *) SELF="$(command -v "$SELF")" ;;
    esac
    mkdir -p "$CACHE_ROOT/runtime"
    TMP_DIR="$CACHE_ROOT/runtime/$BUILD_ID.tmp.$$"
    rm -rf "$TMP_DIR"
    mkdir -p "$TMP_DIR"
    trap 'rm -rf "$TMP_DIR"' EXIT INT TERM

    OFFSET_PLUS_1=$((PAYLOAD_OFFSET + 1))
    tail -c +"$OFFSET_PLUS_1" "$SELF" | tar -xz -C "$TMP_DIR"
    touch "$TMP_DIR/.ready"

    if mv "$TMP_DIR" "$RUNTIME_DIR" 2>/dev/null; then
        trap - EXIT INT TERM
    else
        # Another concurrent process finished extracting first
        rm -rf "$TMP_DIR"
        trap - EXIT INT TERM
        if [ ! -f "$RUNTIME_DIR/.ready" ]; then
            echo "spinalc: failed to initialize runtime cache at $RUNTIME_DIR" >&2
            exit 1
        fi
    fi
fi

exec "$RUNTIME_DIR/jre/bin/java" \
    "-Dspinalc.home=$RUNTIME_DIR" \
    "-Dspinalc.cache=$CACHE_ROOT" \
    -jar "$RUNTIME_DIR/runner/spinalc-runner.jar" "$@"
exit $?
```

Create `templates/launcher.cmd.in`:

```bat
@echo off
setlocal EnableExtensions

set BUILD_ID=@@BUILD_ID@@
set /a PAYLOAD_OFFSET=@@PAYLOAD_OFFSET@@

if defined SPINALC_CACHE_DIR (
    set "CACHE_ROOT=%SPINALC_CACHE_DIR%"
) else (
    set "CACHE_ROOT=%LOCALAPPDATA%\spinalc"
)
set "RUNTIME_DIR=%CACHE_ROOT%\runtime\%BUILD_ID%"

if exist "%RUNTIME_DIR%\.ready" goto :run

set "SELF=%~f0"
if not exist "%CACHE_ROOT%\runtime" mkdir "%CACHE_ROOT%\runtime"
set "TMP_DIR=%CACHE_ROOT%\runtime\%BUILD_ID%.tmp.%RANDOM%%RANDOM%"
mkdir "%TMP_DIR%" 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$ErrorActionPreference='Stop';" ^
    "Add-Type -AssemblyName System.IO.Compression.FileSystem;" ^
    "$self=$env:SELF; $off=[int64]$env:PAYLOAD_OFFSET; $tmp=$env:TMP_DIR;" ^
    "$zip=Join-Path $tmp 'payload.zip';" ^
    "$fs=[System.IO.File]::OpenRead($self);" ^
    "try { $null=$fs.Seek($off, [System.IO.SeekOrigin]::Begin); $out=[System.IO.File]::Create($zip); try { $fs.CopyTo($out) } finally { $out.Dispose() } } finally { $fs.Dispose() };" ^
    "[System.IO.Compression.ZipFile]::ExtractToDirectory($zip, $tmp);" ^
    "Remove-Item -LiteralPath $zip -Force;"
if errorlevel 1 (
    rmdir /s /q "%TMP_DIR%" 2>nul
    echo spinalc: failed to extract embedded runtime. 1>&2
    endlocal & exit /b 1
)
type nul > "%TMP_DIR%\.ready"
move "%TMP_DIR%" "%RUNTIME_DIR%" >nul 2>nul
if not exist "%RUNTIME_DIR%\.ready" (
    rmdir /s /q "%TMP_DIR%" 2>nul
    echo spinalc: failed to finalize runtime cache at "%RUNTIME_DIR%". 1>&2
    endlocal & exit /b 1
)

:run
"%RUNTIME_DIR%\jre\bin\java.exe" "-Dspinalc.home=%RUNTIME_DIR%" "-Dspinalc.cache=%CACHE_ROOT%" -jar "%RUNTIME_DIR%\runner\spinalc-runner.jar" %*
set "RC=%ERRORLEVEL%"
endlocal & exit /b %RC%
```

- [ ] **Step 4: Implement `builder/packager.py`**

Create `builder/packager.py`:

```python
from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

from builder.deps import ResolvedDeps
from builder.jdk import jdk_tool

OFFSET_FIELD_WIDTH = 12


def format_offset_field(offset: int) -> str:
    s = str(offset)
    if len(s) > OFFSET_FIELD_WIDTH:
        raise ValueError(f"Header offset {offset} exceeds {OFFSET_FIELD_WIDTH} digits")
    return s.ljust(OFFSET_FIELD_WIDTH, " ")


def render_launcher_header(
    template_text: str, build_id: str, newline: str
) -> bytes:
    normalized = template_text.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.endswith("\n"):
        normalized += "\n"
    if newline == "\r\n":
        normalized = normalized.replace("\n", "\r\n")

    placeholder_offset = "0" * OFFSET_FIELD_WIDTH
    draft = (
        normalized.replace("@@BUILD_ID@@", build_id).replace(
            "@@PAYLOAD_OFFSET@@", placeholder_offset
        )
    )
    offset = len(draft.encode("utf-8"))
    final_text = (
        normalized.replace("@@BUILD_ID@@", build_id).replace(
            "@@PAYLOAD_OFFSET@@", format_offset_field(offset)
        )
    )
    final_bytes = final_text.encode("utf-8")
    assert len(final_bytes) == offset, "Header byte length changed after offset substitution"
    return final_bytes


def compile_runner_jar(host_jdk: Path, runner_src_dir: Path, output_jar: Path) -> Path:
    javac_exe = jdk_tool(host_jdk, "javac")
    jar_exe = jdk_tool(host_jdk, "jar")
    java_files = sorted(runner_src_dir.rglob("*.java"))
    if not java_files:
        raise FileNotFoundError(f"No .java files found under {runner_src_dir}")

    output_jar.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        classes_dir = Path(td) / "classes"
        classes_dir.mkdir()
        cmd = [
            str(javac_exe),
            "--release",
            "21",
            "-encoding",
            "UTF-8",
            "-d",
            str(classes_dir),
            *[str(f) for f in java_files],
        ]
        print(f"[runner] Compiling {len(java_files)} Java source files...")
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"javac failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )

        jar_cmd = [
            str(jar_exe),
            "--create",
            "--file",
            str(output_jar),
            "--main-class",
            "spinalc.Main",
            "-C",
            str(classes_dir),
            ".",
        ]
        proc = subprocess.run(jar_cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"jar creation failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )
    return output_jar


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 256)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def compute_build_id(
    target_os: str,
    jdk_release: str,
    deps: ResolvedDeps,
    runner_jar: Path,
) -> str:
    h = hashlib.sha256()
    h.update(f"target={target_os}\n".encode())
    h.update(f"jdk={jdk_release}\n".encode())
    h.update(f"spinal={deps.spinal_version}\n".encode())
    h.update(f"scala={deps.scala_version}\n".encode())
    for jar in sorted(
        [*deps.runtime_jars, *deps.compiler_jars, deps.plugin_jar, runner_jar],
        key=lambda p: p.name,
    ):
        h.update(f"{jar.name}:{_sha256_file(jar)}\n".encode())
    return h.hexdigest()[:16]


def assemble_runtime_staging(
    staging_dir: Path,
    target_os: str,
    jdk_release: str,
    build_id: str,
    deps: ResolvedDeps,
    runner_jar: Path,
    jre_dir: Path,
) -> Path:
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    (staging_dir / "runner").mkdir(parents=True)
    (staging_dir / "libs" / "runtime").mkdir(parents=True)
    (staging_dir / "libs" / "compiler").mkdir(parents=True)
    (staging_dir / "libs" / "plugins").mkdir(parents=True)

    shutil.copy2(runner_jar, staging_dir / "runner" / "spinalc-runner.jar")
    for jar in deps.runtime_jars:
        shutil.copy2(jar, staging_dir / "libs" / "runtime" / jar.name)
    for jar in deps.compiler_jars:
        shutil.copy2(jar, staging_dir / "libs" / "compiler" / jar.name)
    shutil.copy2(deps.plugin_jar, staging_dir / "libs" / "plugins" / deps.plugin_jar.name)
    shutil.copytree(jre_dir, staging_dir / "jre", symlinks=True)

    manifest = (
        f"build_id={build_id}\n"
        f"target={target_os}-x64\n"
        f"spinal_version={deps.spinal_version}\n"
        f"scala_version={deps.scala_version}\n"
        f"jdk_version={jdk_release}\n"
    )
    (staging_dir / "manifest.properties").write_text(manifest, encoding="utf-8")
    return staging_dir


def _set_linux_tar_permissions(tarinfo: tarfile.TarInfo) -> tarfile.TarInfo:
    # Ensure Linux executables in jre/bin and jre/lib/jspawnhelper keep +x when packaged on Windows
    name = tarinfo.name.replace("\\", "/")
    if tarinfo.isfile() and (
        name.startswith("jre/bin/")
        or name.endswith("/jspawnhelper")
        or name.endswith("/jexec")
        or name.endswith(".so")
    ):
        tarinfo.mode = 0o755
    return tarinfo


def emit_linux_script(
    staging_dir: Path,
    build_id: str,
    output_file: Path,
    template_path: Path,
) -> int:
    output_file.parent.mkdir(parents=True, exist_ok=True)
    header = render_launcher_header(
        template_path.read_text(encoding="utf-8"), build_id=build_id, newline="\n"
    )
    with open(output_file, "wb") as out:
        out.write(header)
        with tarfile.open(fileobj=out, mode="w:gz", compresslevel=6) as tf:
            for item in sorted(staging_dir.rglob("*")):
                rel = item.relative_to(staging_dir).as_posix()
                tf.add(item, arcname=rel, recursive=False, filter=_set_linux_tar_permissions)

    try:
        output_file.chmod(output_file.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass
    return len(header)


def emit_windows_script(
    staging_dir: Path,
    build_id: str,
    output_file: Path,
    template_path: Path,
) -> int:
    output_file.parent.mkdir(parents=True, exist_ok=True)
    header = render_launcher_header(
        template_path.read_text(encoding="utf-8"), build_id=build_id, newline="\r\n"
    )
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp_zip:
        tmp_zip_path = Path(tmp_zip.name)
    try:
        with zipfile.ZipFile(tmp_zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for item in sorted(staging_dir.rglob("*")):
                if item.is_file():
                    rel = item.relative_to(staging_dir).as_posix()
                    zf.write(item, arcname=rel)
        with open(output_file, "wb") as out, open(tmp_zip_path, "rb") as zp:
            out.write(header)
            shutil.copyfileobj(zp, out, length=1024 * 256)
    finally:
        if tmp_zip_path.exists():
            tmp_zip_path.unlink()
    return len(header)
```

- [ ] **Step 5: Run unit tests to verify Tasks 1-3 pass**

Run: `python -m unittest tests/test_builder.py -v`
Expected: PASS (10 tests OK)

---

### Task 4: Java Runner — SHA-256 Incremental Compilation Cache (`runner/src/spinalc/SourceCache.java`)

**Files:**
- Create: `runner/src/spinalc/SourceCache.java`

- [ ] **Step 1: Implement `runner/src/spinalc/SourceCache.java`**

```java
package spinalc;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.StandardCopyOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;

public final class SourceCache {
    private static final String FINGERPRINT_FILE = "fingerprint.txt";
    private static final String CLASSES_DIR = "classes";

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
        for (String opt : scalacOpts) {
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
        Path staging = projectDir.resolve("classes.tmp." + pid + "." + System.nanoTime());
        deleteRecursively(staging);
        Files.createDirectories(staging);
        return staging;
    }

    public void commitBuild(Path projectDir, Path stagingDir, String fingerprint) throws IOException {
        Path targetClasses = projectDir.resolve(CLASSES_DIR);
        Path oldBackup = projectDir.resolve("classes.old." + ProcessHandle.current().pid() + "." + System.nanoTime());
        Path fpFile = projectDir.resolve(FINGERPRINT_FILE);

        // Invalidate fingerprint first so an interrupted swap is never mistaken for a valid hit
        Files.deleteIfExists(fpFile);

        boolean hadOld = Files.exists(targetClasses);
        if (hadOld) {
            Files.move(targetClasses, oldBackup, StandardCopyOption.REPLACE_EXISTING);
        }
        try {
            Files.move(stagingDir, targetClasses, StandardCopyOption.REPLACE_EXISTING);
            Files.writeString(fpFile, fingerprint + "\n", StandardCharsets.UTF_8);
        } catch (IOException e) {
            if (hadOld && Files.exists(oldBackup) && !Files.exists(targetClasses)) {
                try {
                    Files.move(oldBackup, targetClasses, StandardCopyOption.REPLACE_EXISTING);
                } catch (IOException ignored) {
                }
            }
            throw e;
        } finally {
            deleteRecursively(oldBackup);
        }
    }

    public void cleanProject(List<Path> sortedCanonicalSources) throws IOException {
        deleteRecursively(projectCacheDir(sortedCanonicalSources));
    }

    public void cleanAll() throws IOException {
        deleteRecursively(buildsRoot);
    }

    public static void deleteRecursively(Path path) throws IOException {
        if (path == null || !Files.exists(path)) {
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
```

---

### Task 5: Java Runner — Pure Bytecode Main Class Scanner (`runner/src/spinalc/MainClassFinder.java`)

**Files:**
- Create: `runner/src/spinalc/MainClassFinder.java`

- [ ] **Step 1: Implement `runner/src/spinalc/MainClassFinder.java`**

```java
package spinalc;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.stream.Stream;

public final class MainClassFinder {
    private static final int CLASSFILE_MAGIC = 0xCAFEBABE;
    private static final int ACC_PUBLIC = 0x0001;
    private static final int ACC_STATIC = 0x0008;

    private MainClassFinder() {
    }

    public static List<String> findMainClasses(Path classesDir) throws IOException {
        if (!Files.isDirectory(classesDir)) {
            return List.of();
        }
        Set<String> rawMatches = new HashSet<>();
        try (Stream<Path> walk = Files.walk(classesDir)) {
            List<Path> classFiles = walk
                    .filter(p -> Files.isRegularFile(p) && p.getFileName().toString().endsWith(".class"))
                    .toList();
            for (Path cf : classFiles) {
                String mainClass = inspectClassFile(cf);
                if (mainClass != null) {
                    rawMatches.add(mainClass);
                }
            }
        }

        // Prefer Scala mirror class Foo over Foo$ when both define static main
        List<String> filtered = new ArrayList<>();
        for (String name : rawMatches) {
            if (name.endsWith("$") && rawMatches.contains(name.substring(0, name.length() - 1))) {
                continue;
            }
            filtered.add(name);
        }
        Collections.sort(filtered);
        return filtered;
    }

    public static String inspectClassFile(Path classFile) throws IOException {
        try (DataInputStream in = new DataInputStream(new BufferedInputStream(Files.newInputStream(classFile)))) {
            int magic = in.readInt();
            if (magic != CLASSFILE_MAGIC) {
                return null;
            }
            in.readUnsignedShort(); // minor_version
            in.readUnsignedShort(); // major_version

            int cpCount = in.readUnsignedShort();
            String[] utf8 = new String[cpCount];
            int[] classNameIdx = new int[cpCount];

            for (int i = 1; i < cpCount; i++) {
                int tag = in.readUnsignedByte();
                switch (tag) {
                    case 1 -> utf8[i] = in.readUTF(); // CONSTANT_Utf8
                    case 3, 4, 9, 10, 11, 12, 17, 18 -> skipFully(in, 4);
                    case 5, 6 -> { // Long, Double occupy two constant pool entries
                        skipFully(in, 8);
                        i++;
                    }
                    case 7 -> classNameIdx[i] = in.readUnsignedShort(); // CONSTANT_Class
                    case 8, 16, 19, 20 -> skipFully(in, 2);
                    case 15 -> skipFully(in, 3); // CONSTANT_MethodHandle
                    default -> throw new IOException("Unsupported constant pool tag " + tag + " in " + classFile);
                }
            }

            in.readUnsignedShort(); // access_flags
            int thisClassIdx = in.readUnsignedShort();
            in.readUnsignedShort(); // super_class

            int interfacesCount = in.readUnsignedShort();
            skipFully(in, interfacesCount * 2L);

            int fieldsCount = in.readUnsignedShort();
            for (int i = 0; i < fieldsCount; i++) {
                skipFully(in, 6);
                skipAttributes(in);
            }

            int methodsCount = in.readUnsignedShort();
            boolean hasMain = false;
            for (int i = 0; i < methodsCount; i++) {
                int accessFlags = in.readUnsignedShort();
                int nameIndex = in.readUnsignedShort();
                int descIndex = in.readUnsignedShort();
                skipAttributes(in);

                boolean isPublicStatic = (accessFlags & (ACC_PUBLIC | ACC_STATIC)) == (ACC_PUBLIC | ACC_STATIC);
                if (isPublicStatic
                        && "main".equals(utf8[nameIndex])
                        && "([Ljava/lang/String;)V".equals(utf8[descIndex])) {
                    hasMain = true;
                }
            }

            if (!hasMain) {
                return null;
            }
            int nameIdx = classNameIdx[thisClassIdx];
            String internalName = utf8[nameIdx];
            return internalName == null ? null : internalName.replace('/', '.');
        }
    }

    private static void skipAttributes(DataInputStream in) throws IOException {
        int attrCount = in.readUnsignedShort();
        for (int j = 0; j < attrCount; j++) {
            skipFully(in, 2); // attribute_name_index
            long attrLen = Integer.toUnsignedLong(in.readInt());
            skipFully(in, attrLen);
        }
    }

    private static void skipFully(DataInputStream in, long bytes) throws IOException {
        long remaining = bytes;
        while (remaining > 0) {
            long skipped = in.skip(remaining);
            if (skipped <= 0) {
                if (in.read() == -1) {
                    throw new IOException("Unexpected EOF while skipping bytecode");
                }
                remaining--;
            } else {
                remaining -= skipped;
            }
        }
    }
}
```

---

### Task 6: Java Runner — `@argfile` Escaping & Isolated Toolchain Execution (`runner/src/spinalc/ScalaToolchain.java`)

**Files:**
- Create: `runner/src/spinalc/ScalaToolchain.java`

- [ ] **Step 1: Implement `runner/src/spinalc/ScalaToolchain.java`**

```java
package spinalc;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.stream.Collectors;
import java.util.stream.Stream;

public final class ScalaToolchain {
    private final Path runtimeHome;

    public ScalaToolchain(Path runtimeHome) {
        this.runtimeHome = runtimeHome;
    }

    public Path javaExecutable() {
        boolean isWindows = System.getProperty("os.name", "").toLowerCase().contains("win");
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
                    .sorted()
                    .toList();
        }
    }

    public static String quoteArgFileToken(String token) {
        boolean needsQuotes = token.isEmpty()
                || token.indexOf(' ') >= 0
                || token.indexOf('\t') >= 0
                || token.indexOf('"') >= 0
                || token.indexOf('\'') >= 0
                || token.indexOf('\\') >= 0
                || token.indexOf('#') >= 0;
        if (!needsQuotes) {
            return token;
        }
        StringBuilder sb = new StringBuilder(token.length() + 4);
        sb.append('"');
        for (int i = 0; i < token.length(); i++) {
            char c = token.charAt(i);
            if (c == '\\' || c == '"') {
                sb.append('\\');
            }
            sb.append(c);
        }
        sb.append('"');
        return sb.toString();
    }

    public static Path writeArgFile(String prefix, List<String> args) throws IOException {
        Path tmp = Files.createTempFile(prefix, ".args");
        String content = args.stream()
                .map(ScalaToolchain::quoteArgFileToken)
                .collect(Collectors.joining(System.lineSeparator())) + System.lineSeparator();
        Files.writeString(tmp, content, StandardCharsets.UTF_8);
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
                System.err.println("[spinalc] Command: " + String.join(" ", cmd));
            }
            ProcessBuilder pb = new ProcessBuilder(cmd);
            pb.inheritIO();
            return pb.start().waitFor();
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
            }
            ProcessBuilder pb = new ProcessBuilder(cmd);
            pb.directory(workDir.toFile());
            pb.inheritIO();
            return pb.start().waitFor();
        } finally {
            Files.deleteIfExists(runArgFile);
        }
    }

    private static String joinClasspath(List<Path> entries) {
        return entries.stream()
                .map(p -> p.toAbsolutePath().toString())
                .collect(Collectors.joining(File.pathSeparator));
    }
}
```

---

### Task 7: Java Runner — CLI Entrypoint (`Main.java`) & Runner Unit Tests (`tests/test_runner.py`)

**Files:**
- Create: `runner/src/spinalc/Main.java`
- Create: `tests/test_runner.py`

- [ ] **Step 1: Implement `runner/src/spinalc/Main.java`**

```java
package spinalc;

import java.io.IOException;
import java.io.InputStream;
import java.net.URISyntaxException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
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

    public static void main(String[] args) {
        int code = run(args);
        System.exit(code);
    }

    public static int run(String[] args) {
        try {
            return execute(args);
        } catch (Exception e) {
            System.err.println("spinalc error: " + e.getMessage());
            return 1;
        }
    }

    private static int execute(String[] args) throws IOException, InterruptedException {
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
                    mainClass = args[++i];
                }
                case "--out" -> {
                    if (i + 1 >= args.length) {
                        System.err.println("spinalc: --out requires a directory path");
                        return 2;
                    }
                    outDir = Path.of(args[++i]);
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
            try {
                int compileRc = toolchain.compile(sources, staging, scalacOpts, verbose);
                if (compileRc != 0) {
                    SourceCache.deleteRecursively(staging);
                    return compileRc;
                }
                cache.commitBuild(projectCacheDir, staging, fingerprint);
            } catch (IOException | InterruptedException e) {
                SourceCache.deleteRecursively(staging);
                throw e;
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

    static List<Path> collectScalaSources(List<String> rawInputs) throws IOException {
        TreeSet<Path> result = new TreeSet<>();
        for (String raw : rawInputs) {
            Path p = Path.of(raw);
            if (!Files.exists(p)) {
                throw new IOException("Input path does not exist: " + raw);
            }
            Path canonical = p.toRealPath();
            if (Files.isRegularFile(canonical)) {
                if (!canonical.getFileName().toString().endsWith(".scala")) {
                    throw new IOException("Expected a .scala file or directory, got: " + raw);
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
            Path jarPath = Path.of(Main.class.getProtectionDomain().getCodeSource().getLocation().toURI());
            return jarPath.getParent().getParent().toAbsolutePath().normalize();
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
        boolean isWindows = System.getProperty("os.name", "").toLowerCase().contains("win");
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
            try (InputStream in = Files.newInputStream(mf)) {
                props.load(in);
            } catch (IOException ignored) {
            }
        }
        return props;
    }
}
```

- [ ] **Step 2: Write unit tests for Java runner (`tests/test_runner.py`)**

Create `tests/test_runner.py` which uses the cached build-time JDK (auto-fetched if not present) to compile `runner/src/spinalc/*.java` and test `SourceCache`, `MainClassFinder` (including verifying static initializers are NOT executed), and `ScalaToolchain.quoteArgFileToken`:

```python
import subprocess
import tempfile
import unittest
from pathlib import Path

from builder.jdk import detect_host_arch, detect_host_os, ensure_jdk, jdk_tool, resolve_pinned_jdk_release
from builder.packager import compile_runner_jar

CACHE_DIR = Path(".build-cache")


class TestJavaRunner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        host_os = detect_host_os()
        host_arch = detect_host_arch()
        release = resolve_pinned_jdk_release(21, host_os=host_os)
        cls.host_jdk = ensure_jdk(CACHE_DIR, release, target_os=host_os, arch=host_arch)
        cls.java_exe = jdk_tool(cls.host_jdk, "java")
        cls.javac_exe = jdk_tool(cls.host_jdk, "javac")
        cls.runner_jar = Path(tempfile.mkdtemp()) / "spinalc-runner.jar"
        compile_runner_jar(cls.host_jdk, Path("runner/src"), cls.runner_jar)

    def test_runner_components_cache_mainfinder_and_argfile(self):
        harness_src = r"""
        import spinalc.MainClassFinder;
        import spinalc.ScalaToolchain;
        import spinalc.SourceCache;
        import java.nio.file.*;
        import java.util.*;

        public class RunnerSelfTest {
            public static void main(String[] args) throws Exception {
                Path tmp = Path.of(args[0]);

                // 1. Verify quoteArgFileToken handles spaces, backslashes, quotes
                String q1 = ScalaToolchain.quoteArgFileToken("simple.scala");
                if (!q1.equals("simple.scala")) throw new AssertionError("q1=" + q1);
                String q2 = ScalaToolchain.quoteArgFileToken("C:\\my dir\\Top \"1\".scala");
                if (!q2.equals("\"C:\\\\my dir\\\\Top \\\"1\\\".scala\"")) throw new AssertionError("q2=" + q2);

                // 2. Verify SourceCache hit, invalidation, and clean
                SourceCache cache = new SourceCache(tmp.resolve("cache"));
                Path srcA = tmp.resolve("A.scala");
                Files.writeString(srcA, "object A {}");
                List<Path> sources = List.of(srcA.toRealPath());
                Path projDir = cache.projectCacheDir(sources);
                String fp1 = cache.computeFingerprint("b1", List.of(), sources);
                if (cache.isCacheHit(projDir, fp1)) throw new AssertionError("Expected miss");

                Path staging = cache.prepareStagingDir(projDir);
                Files.writeString(staging.resolve("A.class"), "dummy");
                cache.commitBuild(projDir, staging, fp1);
                if (!cache.isCacheHit(projDir, fp1)) throw new AssertionError("Expected hit");

                // Modify file -> fingerprint changes -> cache miss
                Files.writeString(srcA, "object A { val x = 1 }");
                String fp2 = cache.computeFingerprint("b1", List.of(), sources);
                if (fp1.equals(fp2)) throw new AssertionError("Expected different fingerprint");
                if (cache.isCacheHit(projDir, fp2)) throw new AssertionError("Expected miss after edit");

                // 3. Verify MainClassFinder finds real main & skips non-main & does NOT run <clinit>
                Path classesDir = Path.of(args[1]);
                List<String> mains = MainClassFinder.findMainClasses(classesDir);
                if (!mains.equals(List.of("pkg.AppMain", "pkg.ExplicitMain"))) {
                    throw new AssertionError("Unexpected mains: " + mains);
                }

                System.out.println("RUNNER_SELF_TEST_OK");
            }
        }
        """

        sample_classes = {
            "pkg/ExplicitMain.java": """
                package pkg;
                public class ExplicitMain {
                    static { throw new RuntimeException("MUST NOT RUN CLINIT"); }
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
            "pkg/HelperOnly.java": """
                package pkg;
                public class HelperOnly {
                    public void main(String[] args) {}
                }
            """,
        }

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

            subprocess.run(
                [str(self.javac_exe), "--release", "21", "-d", str(sample_cls_dir), *sample_files],
                check=True,
            )

            harness_file = root / "RunnerSelfTest.java"
            harness_file.write_text(harness_src, encoding="utf-8")
            harness_cls = root / "harness_cls"
            harness_cls.mkdir()
            subprocess.run(
                [
                    str(self.javac_exe),
                    "--release",
                    "21",
                    "-cp",
                    str(self.runner_jar),
                    "-d",
                    str(harness_cls),
                    str(harness_file),
                ],
                check=True,
            )

            cp = f"{harness_cls}{';' if detect_host_os() == 'windows' else ':'}{self.runner_jar}"
            proc = subprocess.run(
                [str(self.java_exe), "-cp", cp, "RunnerSelfTest", str(root / "work"), str(sample_cls_dir)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
            self.assertIn("RUNNER_SELF_TEST_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 3: Run runner unit tests and verify they pass**

Run: `python -m unittest tests/test_runner.py -v`
Expected: PASS (`RUNNER_SELF_TEST_OK`)

---

### Task 8: Unified Packager Entrypoint (`build.py`) & SpinalHDL Examples (`examples/`)

**Files:**
- Create: `build.py`
- Create: `examples/SingleCounter.scala`
- Create: `examples/multi_fifo/FifoCore.scala`
- Create: `examples/multi_fifo/TopGen.scala`

- [ ] **Step 1: Create `build.py`**

```python
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import shutil
import tempfile
from pathlib import Path

from builder.deps import resolve_spinal_dependencies
from builder.jdk import (
    build_minimal_jre,
    compute_required_modules,
    detect_host_arch,
    detect_host_os,
    ensure_jdk,
    jdk_tool,
    resolve_pinned_jdk_release,
)
from builder.packager import (
    assemble_runtime_staging,
    compile_runner_jar,
    compute_build_id,
    emit_linux_script,
    emit_windows_script,
)

REPO_ROOT = Path(__file__).resolve().parent


def build_artifacts(
    targets: list[str],
    spinal_version: str = "latest",
    scala_version: str = "auto",
    jdk_major: int = 21,
    cache_dir: Path = REPO_ROOT / ".build-cache",
    out_dir: Path = REPO_ROOT / "dist",
) -> dict[str, Path]:
    cache_dir = cache_dir.resolve()
    out_dir = out_dir.resolve()
    host_os = detect_host_os()
    host_arch = detect_host_arch()

    jdk_release = resolve_pinned_jdk_release(jdk_major=jdk_major, host_os=host_os)
    print(f"[build] Pinned Temurin JDK release: {jdk_release} (host={host_os}/{host_arch})")

    host_jdk = ensure_jdk(cache_dir, jdk_release, target_os=host_os, arch=host_arch)
    host_java = jdk_tool(host_jdk, "java")

    deps = resolve_spinal_dependencies(
        java_exe=host_java,
        cache_dir=cache_dir,
        spinal_version=spinal_version,
        scala_version=scala_version,
    )

    with tempfile.TemporaryDirectory(prefix="spinalc-build-") as td:
        work = Path(td)
        runner_jar = compile_runner_jar(
            host_jdk=host_jdk,
            runner_src_dir=REPO_ROOT / "runner" / "src",
            output_jar=work / "spinalc-runner.jar",
        )

        all_jars = [*deps.runtime_jars, *deps.compiler_jars, deps.plugin_jar, runner_jar]
        modules = compute_required_modules(host_jdk, all_jars, jdk_major=jdk_major)
        print(f"[build] Selected JRE modules ({len(modules)}): {', '.join(modules)}")

        outputs: dict[str, Path] = {}
        for target_os in targets:
            if target_os == host_os and host_arch == "x64":
                target_jdk = host_jdk
            else:
                target_jdk = ensure_jdk(cache_dir, jdk_release, target_os=target_os, arch="x64")

            jre_dir = build_minimal_jre(
                host_jdk=host_jdk,
                target_jdk=target_jdk,
                modules=modules,
                output_jre_dir=work / f"jre-{target_os}",
            )
            build_id = compute_build_id(
                target_os=target_os,
                jdk_release=jdk_release,
                deps=deps,
                runner_jar=runner_jar,
            )
            staging_dir = assemble_runtime_staging(
                staging_dir=work / f"staging-{target_os}",
                target_os=target_os,
                jdk_release=jdk_release,
                build_id=build_id,
                deps=deps,
                runner_jar=runner_jar,
                jre_dir=jre_dir,
            )

            if target_os == "linux":
                out_file = out_dir / "spinalc-linux-x64.sh"
                emit_linux_script(
                    staging_dir=staging_dir,
                    build_id=build_id,
                    output_file=out_file,
                    template_path=REPO_ROOT / "templates" / "launcher.sh.in",
                )
            elif target_os == "windows":
                out_file = out_dir / "spinalc-windows-x64.cmd"
                emit_windows_script(
                    staging_dir=staging_dir,
                    build_id=build_id,
                    output_file=out_file,
                    template_path=REPO_ROOT / "templates" / "launcher.cmd.in",
                )
            else:
                raise ValueError(f"Unsupported target: {target_os}")

            size_mb = out_file.stat().st_size / (1024 * 1024)
            print(f"[build] Created {out_file} ({size_mb:.1f} MB, BUILD_ID={build_id})")
            outputs[target_os] = out_file

        return outputs


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Build offline single-file SpinalHDL compiler scripts for Linux x64 and Windows x64."
    )
    p.add_argument(
        "--target",
        choices=("all", "linux", "windows"),
        default="all",
        help="Target platform(s) to package (default: all)",
    )
    p.add_argument(
        "--spinal-version",
        default="latest",
        help="SpinalHDL version to bundle (default: latest release on Maven Central)",
    )
    p.add_argument(
        "--scala-version",
        default="auto",
        help="Scala 2.13.x version (default: auto-match SpinalHDL runtime)",
    )
    p.add_argument(
        "--jdk-major",
        type=int,
        default=21,
        help="Temurin JDK major version (default: 21)",
    )
    p.add_argument(
        "--cache-dir",
        type=Path,
        default=REPO_ROOT / ".build-cache",
        help="Build cache directory (default: .build-cache)",
    )
    p.add_argument(
        "--out-dir",
        type=Path,
        default=REPO_ROOT / "dist",
        help="Output directory for generated scripts (default: dist)",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    targets = ["linux", "windows"] if args.target == "all" else [args.target]
    build_artifacts(
        targets=targets,
        spinal_version=args.spinal_version,
        scala_version=args.scala_version,
        jdk_major=args.jdk_major,
        cache_dir=args.cache_dir,
        out_dir=args.out_dir,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Create SpinalHDL example fixtures**

Create `examples/SingleCounter.scala`:

```scala
import spinal.core._

class SingleCounter(width: Int = 8) extends Component {
  val io = new Bundle {
    val enable = in Bool()
    val value  = out UInt(width bits)
  }
  val counter = Reg(UInt(width bits)) init(0)
  when(io.enable) {
    counter := counter + 1
  }
  io.value := counter
}

object SingleCounterVerilog extends App {
  val width = if (args.nonEmpty) args(0).toInt else 8
  SpinalVerilog(new SingleCounter(width))
}
```

Create `examples/multi_fifo/FifoCore.scala`:

```scala
package demo

import spinal.core._
import spinal.lib._

class FifoCore(dataWidth: Int, depth: Int) extends Component {
  val io = new Bundle {
    val push = slave Stream(UInt(dataWidth bits))
    val pop  = master Stream(UInt(dataWidth bits))
  }
  val fifo = StreamFifo(
    dataType = UInt(dataWidth bits),
    depth = depth
  )
  fifo.io.push << io.push
  io.pop << fifo.io.pop
}
```

Create `examples/multi_fifo/TopGen.scala`:

```scala
package demo

import spinal.core._

object FifoVerilog extends App {
  val width = if (args.nonEmpty) args(0).toInt else 16
  SpinalVerilog(new FifoCore(dataWidth = width, depth = 8))
}

object FifoVhdl extends App {
  SpinalVhdl(new FifoCore(dataWidth = 16, depth = 8))
}
```

---

### Task 9: Build Both Artifacts & Run Full Offline Zero-Environment End-to-End Verification (`tests/test_e2e.py`)

**Files:**
- Create: `tests/test_e2e.py`

- [ ] **Step 1: Write `tests/test_e2e.py` covering Windows offline execution (sanitized env), cache hit/miss, multi-file Verilog/VHDL, error handling, and Linux `.sh` header + ELF payload verification**

```python
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from build import build_artifacts

REPO_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = REPO_ROOT / "dist"


def sanitized_windows_env(cache_dir: Path) -> dict[str, str]:
    sys_root = os.environ.get("SystemRoot", r"C:\Windows")
    return {
        "SystemRoot": sys_root,
        "ComSpec": os.path.join(sys_root, "System32", "cmd.exe"),
        "PATH": os.pathsep.join([
            os.path.join(sys_root, "System32"),
            sys_root,
            os.path.join(sys_root, "System32", "WindowsPowerShell", "v1.0"),
        ]),
        "TEMP": os.environ.get("TEMP", tempfile.gettempdir()),
        "TMP": os.environ.get("TMP", tempfile.gettempdir()),
        "LOCALAPPDATA": str(cache_dir / "localappdata"),
        "USERPROFILE": str(cache_dir / "profile"),
        "SPINALC_CACHE_DIR": str(cache_dir / "spinalc_cache"),
    }


class TestOfflineE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.outputs = build_artifacts(targets=["linux", "windows"])
        cls.win_script = cls.outputs["windows"]
        cls.linux_script = cls.outputs["linux"]

    def test_windows_single_file_and_cache_in_zero_java_env(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = sanitized_windows_env(root)
            out_dir = root / "rtl"
            src_copy = root / "SingleCounter.scala"
            shutil.copy2(REPO_ROOT / "examples" / "SingleCounter.scala", src_copy)

            # 1. --version works with zero pre-installed Java/Scala
            ver = subprocess.run(
                [str(self.win_script), "--version"],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(ver.returncode, 0, ver.stderr)
            self.assertIn("SpinalHDL", ver.stdout)

            # 2. First run: Cache MISS -> compiles & generates Verilog
            r1 = subprocess.run(
                [str(self.win_script), str(src_copy), "--out", str(out_dir), "--verbose"],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r1.returncode, 0, f"STDOUT:\n{r1.stdout}\nSTDERR:\n{r1.stderr}")
            self.assertIn("Cache MISS", r1.stderr)
            verilog_file = out_dir / "SingleCounter.v"
            self.assertTrue(verilog_file.is_file(), "SingleCounter.v not generated")
            self.assertIn("module SingleCounter", verilog_file.read_text(encoding="utf-8"))

            # 3. Second run with forwarded app arg (16-bit): Cache HIT -> skips scalac & emits 16-bit RTL
            out_dir2 = root / "rtl16"
            r2 = subprocess.run(
                [str(self.win_script), str(src_copy), "--out", str(out_dir2), "--verbose", "--", "16"],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r2.returncode, 0, f"STDOUT:\n{r2.stdout}\nSTDERR:\n{r2.stderr}")
            self.assertIn("Cache HIT", r2.stderr)
            self.assertIn("[15:0]", (out_dir2 / "SingleCounter.v").read_text(encoding="utf-8"))

            # 4. Edit source -> Cache MISS -> recompiles with updated port name
            edited = src_copy.read_text(encoding="utf-8").replace("val value", "val countOut")
            edited = edited.replace("io.value", "io.countOut")
            src_copy.write_text(edited, encoding="utf-8")
            out_dir3 = root / "rtl_edited"
            r3 = subprocess.run(
                [str(self.win_script), str(src_copy), "--out", str(out_dir3), "--verbose"],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r3.returncode, 0, f"STDOUT:\n{r3.stdout}\nSTDERR:\n{r3.stderr}")
            self.assertIn("Cache MISS", r3.stderr)
            self.assertIn("io_countOut", (out_dir3 / "SingleCounter.v").read_text(encoding="utf-8"))

    def test_windows_multi_file_spinal_lib_verilog_and_vhdl(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = sanitized_windows_env(root)
            multi_dir = REPO_ROOT / "examples" / "multi_fifo"

            # Without --main, multiple mains should report candidates and return 2
            r_ambig = subprocess.run(
                [str(self.win_script), str(multi_dir)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_ambig.returncode, 2)
            self.assertIn("demo.FifoVerilog", r_ambig.stderr)
            self.assertIn("demo.FifoVhdl", r_ambig.stderr)

            # With --main demo.FifoVerilog
            out_v = root / "out_v"
            r_v = subprocess.run(
                [str(self.win_script), str(multi_dir), "--main", "demo.FifoVerilog", "--out", str(out_v)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_v.returncode, 0, f"STDOUT:\n{r_v.stdout}\nSTDERR:\n{r_v.stderr}")
            self.assertIn("module FifoCore", (out_v / "FifoCore.v").read_text(encoding="utf-8"))

            # With --main demo.FifoVhdl (hits cache from previous compile!)
            out_vhd = root / "out_vhd"
            r_vhd = subprocess.run(
                [str(self.win_script), str(multi_dir), "--main", "demo.FifoVhdl", "--out", str(out_vhd), "--verbose"],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_vhd.returncode, 0, f"STDOUT:\n{r_vhd.stdout}\nSTDERR:\n{r_vhd.stderr}")
            self.assertIn("Cache HIT", r_vhd.stderr)
            self.assertIn("entity FifoCore", (out_vhd / "FifoCore.vhd").read_text(encoding="utf-8"))

    def test_linux_script_header_syntax_and_elf_payload_integrity(self):
        raw = self.linux_script.read_bytes()
        m = re.search(rb"PAYLOAD_OFFSET=(\d+)\s*\n", raw[:4096])
        self.assertIsNotNone(m, "PAYLOAD_OFFSET not found in Linux header")
        offset = int(m.group(1))
        header = raw[:offset]
        self.assertNotIn(b"\r\n", header, "Linux launcher header must use LF line endings")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            hdr_file = root / "header.sh"
            hdr_file.write_bytes(header)
            sh_check = subprocess.run(["sh", "-n", str(hdr_file)], capture_output=True, text=True)
            self.assertEqual(sh_check.returncode, 0, f"sh -n failed:\n{sh_check.stderr}")

            tar_file = root / "payload.tar.gz"
            tar_file.write_bytes(raw[offset:])
            with tarfile.open(tar_file, "r:gz") as tf:
                names = set(tf.getnames())
                self.assertIn("manifest.properties", names)
                self.assertIn("runner/spinalc-runner.jar", names)
                self.assertIn("jre/bin/java", names)
                java_member = tf.getmember("jre/bin/java")
                self.assertTrue(java_member.mode & 0o111, "jre/bin/java must be executable")
                java_magic = tf.extractfile(java_member).read(4)
                self.assertEqual(java_magic, b"\x7fELF", "jre/bin/java must be a Linux ELF binary")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run full end-to-end build and verification suite**

Run: `python -m unittest tests/test_builder.py tests/test_runner.py tests/test_e2e.py -v`
Expected: PASS — all builder unit tests, Java runner self-tests, Windows zero-environment offline E2E tests, and Linux script + ELF integrity checks pass, leaving ready-to-use `dist/spinalc-linux-x64.sh` and `dist/spinalc-windows-x64.cmd`.


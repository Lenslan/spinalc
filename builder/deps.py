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
COURSIER_STANDALONE_URL = (
    "https://github.com/coursier/coursier/releases/download/v2.1.24/coursier.jar"
)

_PRERELEASE_RE = re.compile(r"(?i)(SNAPSHOT|RC\d*|ALPHA|BETA|[.-]M\d+)")
_SCALA_LIBRARY_RE = re.compile(r"^scala-library-(2\.13\.\d+)\.jar$")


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
    try:
        bytes_written = 0
        with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as out:
            headers = getattr(resp, "headers", None)
            content_length = (
                headers.get("Content-Length") if headers is not None else None
            )
            content_encoding = (
                headers.get("Content-Encoding") if headers is not None else None
            )
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
                bytes_written += len(chunk)
        if bytes_written == 0:
            raise IOError(f"Downloaded 0 bytes from {url}")
        if content_length is not None and not content_encoding:
            try:
                expected_size = int(content_length)
            except ValueError:
                expected_size = None
            if expected_size is not None and bytes_written != expected_size:
                raise IOError(
                    f"Truncated download from {url}: "
                    f"expected {expected_size} bytes, got {bytes_written}"
                )
        tmp.replace(dest)
    except BaseException:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
    return dest


def parse_latest_release_from_metadata(xml_text: str) -> str:
    root = ET.fromstring(xml_text)
    versioning = root.find("versioning")
    if versioning is None:
        raise ValueError("Invalid maven-metadata.xml: missing <versioning>")

    def is_stable(v: str) -> bool:
        return _PRERELEASE_RE.search(v) is None

    release_el = versioning.find("release")
    if release_el is not None and release_el.text:
        release = release_el.text.strip()
        if release and is_stable(release):
            return release

    versions = [
        el.text.strip()
        for el in versioning.findall("./versions/version")
        if el.text and el.text.strip() and is_stable(el.text.strip())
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
    for jar in jars:
        m = _SCALA_LIBRARY_RE.match(jar.name)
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
        "-Dstdout.encoding=UTF-8",
        "-Dstderr.encoding=UTF-8",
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
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Coursier fetch failed for {coords}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    jars = [Path(line.strip()) for line in proc.stdout.splitlines() if line.strip()]
    if not jars:
        raise RuntimeError(
            f"Coursier fetch returned no JARs for {coords}:\nSTDERR:\n{proc.stderr}"
        )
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
        f"com.github.spinalhdl:spinalhdl-idsl-payload_2.13:{spinal_version}",
    ]
    runtime_extra_args = [
        "--exclude",
        "com.github.spinalhdl:spinalhdl-idsl-plugin_2.13",
    ]
    force_args: list[str] | None = None
    explicit_scala = scala_version != "auto"
    if explicit_scala:
        runtime_coords.append(f"org.scala-lang:scala-reflect:{scala_version}")
        force_args = [
            "--force-version",
            f"org.scala-lang:scala-library:{scala_version}",
            "--force-version",
            f"org.scala-lang:scala-reflect:{scala_version}",
        ]
        runtime_extra_args.extend(force_args)

    print(f"[deps] Resolving runtime JARs for SpinalHDL {spinal_version}...")
    runtime_jars = _coursier_fetch(
        java_exe,
        coursier_jar,
        cs_cache,
        runtime_coords,
        extra_args=runtime_extra_args,
    )

    if not explicit_scala:
        scala_version = extract_scala_version_from_jars(runtime_jars)
        print(f"[deps] Auto-detected matching Scala version: {scala_version}")

    runtime_by_name = {p.name: p for p in runtime_jars}
    if not explicit_scala and f"scala-reflect-{scala_version}.jar" not in runtime_by_name:
        # Ensure scala-reflect is always in runtime jars alongside scala-library
        reflect_jars = _coursier_fetch(
            java_exe,
            coursier_jar,
            cs_cache,
            [f"org.scala-lang:scala-reflect:{scala_version}"],
        )
        for p in reflect_jars:
            runtime_by_name.setdefault(p.name, p)
    runtime_jars = sorted(runtime_by_name.values(), key=lambda p: p.name)

    print(f"[deps] Resolving Scala {scala_version} compiler JARs...")
    compiler_all = _coursier_fetch(
        java_exe,
        coursier_jar,
        cs_cache,
        [f"org.scala-lang:scala-compiler:{scala_version}"],
        extra_args=force_args,
    )
    compiler_jars = sorted(
        partition_compiler_jars(compiler_all, runtime_jars), key=lambda p: p.name
    )
    if not compiler_jars:
        raise RuntimeError(
            "Resolved compiler JAR list is empty after partitioning from runtime JARs"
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

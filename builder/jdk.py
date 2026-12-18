from __future__ import annotations

import json
import os
import platform
import re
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

_JDK_MODULE_RE = re.compile(r"(?:java|jdk)\.[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*")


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


def parse_adoptium_release_asset(
    items: list[dict[str, Any]],
    target_os: str,
    target_arch: str | None = None,
) -> JdkAsset:
    for item in items:
        if not isinstance(item, dict):
            continue
        release_name = item.get("release_name")
        if not release_name:
            continue
        binary = item.get("binary") or {}
        if binary.get("os") != target_os or binary.get("image_type") != "jdk":
            continue
        if target_arch is not None and binary.get("architecture") != target_arch:
            continue
        jvm_impl = binary.get("jvm_impl")
        if jvm_impl is not None and jvm_impl != "hotspot":
            continue
        pkg = binary.get("package") or {}
        name = pkg.get("name")
        link = pkg.get("link")
        if not name or not link:
            continue
        version_info = item.get("version") or {}
        return JdkAsset(
            release_name=release_name,
            semver=version_info.get("semver") or release_name,
            target_os=target_os,
            filename=name,
            url=link,
        )
    arch_msg = f", arch={target_arch}" if target_arch is not None else ""
    raise ValueError(f"No Adoptium JDK asset found for os={target_os}{arch_msg}")


def resolve_pinned_jdk_release(
    jdk_major: int = 21, host_os: str | None = None
) -> str:
    host = host_os or detect_host_os()
    arch = detect_host_arch()
    url = (
        f"https://api.adoptium.net/v3/assets/latest/{jdk_major}/hotspot"
        f"?os={host}&architecture={arch}&image_type=jdk"
    )
    items = _fetch_json(url)
    asset = parse_adoptium_release_asset(items, target_os=host, target_arch=arch)
    return asset.release_name


def fetch_adoptium_asset_for_release(
    release_name: str, target_os: str, arch: str = "x64"
) -> JdkAsset:
    encoded = urllib.parse.quote(release_name, safe="")
    url = (
        f"https://api.adoptium.net/v3/assets/release_name/eclipse/{encoded}"
        f"?os={target_os}&architecture={arch}&image_type=jdk&jvm_impl=hotspot"
    )
    data = _fetch_json(url)
    # release_name endpoint returns a single release dict with "binaries": [...]
    binaries = data.get("binaries") or []
    resolved_release_name = data.get("release_name") or release_name
    version_data = data.get("version_data") or {}
    items = [
        {
            "release_name": resolved_release_name,
            "version": version_data,
            "binary": b,
        }
        for b in binaries
    ]
    return parse_adoptium_release_asset(
        items, target_os=target_os, target_arch=arch
    )


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def _is_jdk_home(path: Path) -> bool:
    return (path / "jmods").is_dir() and (path / "bin").is_dir()


def find_jdk_home_in_dir(extract_root: Path) -> Path:
    if not extract_root.is_dir():
        raise FileNotFoundError(f"JDK extract directory does not exist: {extract_root}")
    if _is_jdk_home(extract_root):
        return extract_root
    direct_mac_home = extract_root / "Contents" / "Home"
    if _is_jdk_home(direct_mac_home):
        return direct_mac_home
    for child in sorted(extract_root.iterdir()):
        if child.is_dir():
            if _is_jdk_home(child):
                return child
            # macOS layout: <root>/Contents/Home
            mac_home = child / "Contents" / "Home"
            if _is_jdk_home(mac_home):
                return mac_home
    raise FileNotFoundError(f"Could not locate JDK home inside {extract_root}")


def _extract_archive(
    archive: Path, dest_dir: Path, sentinel_text: str | None = None
) -> None:
    dest_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = dest_dir.with_name(dest_dir.name + ".tmp")
    _remove_path(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    lower_name = archive.name.lower()
    try:
        if lower_name.endswith(".zip"):
            with zipfile.ZipFile(archive, "r") as zf:
                zf.extractall(tmp_dir)
        elif lower_name.endswith((".tar.gz", ".tgz")):
            with tarfile.open(archive, "r:gz") as tf:
                if hasattr(tarfile, "data_filter"):
                    tf.extractall(tmp_dir, filter="data")
                else:
                    tf.extractall(tmp_dir)
        else:
            raise ValueError(f"Unsupported JDK archive format: {archive.name}")

        find_jdk_home_in_dir(tmp_dir)
        if sentinel_text is not None:
            (tmp_dir / ".extracted").write_text(sentinel_text, encoding="utf-8")

        _remove_path(dest_dir)
        tmp_dir.replace(dest_dir)
    except BaseException:
        try:
            _remove_path(tmp_dir)
        except OSError:
            pass
        raise


def ensure_jdk(
    cache_dir: Path, release_name: str, target_os: str, arch: str = "x64"
) -> Path:
    safe_rel = re.sub(r"[^A-Za-z0-9._-]+", "_", release_name)
    extract_dir = cache_dir / "jdks" / f"{safe_rel}-{target_os}-{arch}"
    marker = extract_dir / ".extracted"
    if marker.is_file():
        return find_jdk_home_in_dir(extract_dir)

    asset = fetch_adoptium_asset_for_release(
        release_name, target_os=target_os, arch=arch
    )
    archive = download_file(
        asset.url,
        cache_dir / "downloads" / asset.filename,
        label=f"Temurin {release_name} ({target_os}/{arch})",
    )
    print(f"[jdk] Extracting {archive.name}...")
    _extract_archive(archive, extract_dir, sentinel_text=release_name)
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
        if mod and _JDK_MODULE_RE.fullmatch(mod):
            modules.add(mod)
    return sorted(modules)


def compute_required_modules(
    host_jdk: Path, jars: list[Path], jdk_major: int = 21
) -> list[str]:
    if not jars:
        return sorted(BASELINE_JRE_MODULES)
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
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        print(
            f"[jdk] jdeps returned {proc.returncode}; falling back to baseline modules."
        )
        return sorted(BASELINE_JRE_MODULES)
    return merge_jre_modules(proc.stdout)


def build_minimal_jre(
    host_jdk: Path,
    target_jdk: Path,
    modules: list[str],
    output_jre_dir: Path,
) -> Path:
    if not modules:
        raise ValueError("modules must not be empty")
    jlink_exe = jdk_tool(host_jdk, "jlink")
    output_jre_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = output_jre_dir.with_name(output_jre_dir.name + ".tmp")
    _remove_path(tmp_dir)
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
        str(tmp_dir),
    ]
    print(f"[jlink] Creating minimal JRE ({len(modules)} modules) -> {output_jre_dir}")
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"jlink failed:\nCMD: {' '.join(cmd)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )
        if not tmp_dir.is_dir():
            raise RuntimeError(
                f"jlink succeeded but did not create output directory: {tmp_dir}"
            )
        _remove_path(output_jre_dir)
        tmp_dir.replace(output_jre_dir)
    except BaseException:
        try:
            _remove_path(tmp_dir)
        except OSError:
            pass
        raise
    return output_jre_dir

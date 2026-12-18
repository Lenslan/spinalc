#!/usr/bin/env python3
from __future__ import annotations

import argparse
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
VALID_TARGETS = ("linux", "windows")


def build_artifacts(
    targets: list[str],
    spinal_version: str = "latest",
    scala_version: str = "auto",
    jdk_major: int = 21,
    cache_dir: Path = REPO_ROOT / ".build-cache",
    out_dir: Path = REPO_ROOT / "dist",
) -> dict[str, Path]:
    if isinstance(targets, str):
        raise TypeError("targets must be a sequence of target OS names, not str")
    unique_targets = list(dict.fromkeys(targets))
    if not unique_targets:
        raise ValueError("targets must not be empty")
    for target_os in unique_targets:
        if target_os not in VALID_TARGETS:
            raise ValueError(f"Unsupported target: {target_os}")

    cache_dir = Path(cache_dir).resolve()
    out_dir = Path(out_dir).resolve()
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
        for target_os in unique_targets:
            if target_os == host_os and host_arch == "x64":
                target_jdk = host_jdk
            else:
                target_jdk = ensure_jdk(
                    cache_dir, jdk_release, target_os=target_os, arch="x64"
                )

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


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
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
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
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

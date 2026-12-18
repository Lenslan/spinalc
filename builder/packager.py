from __future__ import annotations

import hashlib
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
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError(f"Header offset must be a non-negative integer, got {offset!r}")
    s = str(offset)
    if len(s) > OFFSET_FIELD_WIDTH:
        raise ValueError(f"Header offset {offset} exceeds {OFFSET_FIELD_WIDTH} digits")
    return s.ljust(OFFSET_FIELD_WIDTH, " ")


def render_launcher_header(
    template_text: str, build_id: str, newline: str
) -> bytes:
    if newline not in ("\n", "\r\n"):
        raise ValueError(f"Unsupported newline sequence: {newline!r}")
    if "@@BUILD_ID@@" not in template_text:
        raise ValueError("Launcher template is missing @@BUILD_ID@@ placeholder")
    if "@@PAYLOAD_OFFSET@@" not in template_text:
        raise ValueError("Launcher template is missing @@PAYLOAD_OFFSET@@ placeholder")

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
    if len(final_bytes) != offset:
        raise RuntimeError(
            f"Header byte length changed after offset substitution: "
            f"expected {offset}, got {len(final_bytes)}"
        )
    return final_bytes


def compile_runner_jar(host_jdk: Path, runner_src_dir: Path, output_jar: Path) -> Path:
    javac_exe = jdk_tool(host_jdk, "javac")
    jar_exe = jdk_tool(host_jdk, "jar")
    java_files = sorted(runner_src_dir.rglob("*.java"))
    if not java_files:
        raise FileNotFoundError(f"No .java files found under {runner_src_dir}")

    output_jar.parent.mkdir(parents=True, exist_ok=True)
    tmp_jar = output_jar.with_name(output_jar.name + ".tmp")
    if tmp_jar.exists():
        tmp_jar.unlink()

    try:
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
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f"javac failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
                )

            jar_cmd = [
                str(jar_exe),
                "--create",
                "--file",
                str(tmp_jar),
                "--main-class",
                "spinalc.Main",
                "-C",
                str(classes_dir),
                ".",
            ]
            proc = subprocess.run(
                jar_cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f"jar creation failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
                )

        tmp_jar.replace(output_jar)
    except BaseException:
        if tmp_jar.exists():
            try:
                tmp_jar.unlink()
            except OSError:
                pass
        raise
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
    h.update(f"target={target_os}\n".encode("utf-8"))
    h.update(f"jdk={jdk_release}\n".encode("utf-8"))
    h.update(f"spinal={deps.spinal_version}\n".encode("utf-8"))
    h.update(f"scala={deps.scala_version}\n".encode("utf-8"))
    entries: list[tuple[str, Path]] = [
        *[("runtime", p) for p in deps.runtime_jars],
        *[("compiler", p) for p in deps.compiler_jars],
        ("plugin", deps.plugin_jar),
        ("runner", runner_jar),
    ]
    for category, jar in sorted(entries, key=lambda item: (item[0], item[1].name)):
        h.update(f"{category}:{jar.name}:{_sha256_file(jar)}\n".encode("utf-8"))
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
    (staging_dir / "manifest.properties").write_text(manifest, encoding="utf-8", newline="\n")
    return staging_dir


def _set_linux_tar_permissions(tarinfo: tarfile.TarInfo) -> tarfile.TarInfo:
    # Ensure Linux executables in jre/bin and jre/lib/jspawnhelper keep +x when packaged on Windows
    name = tarinfo.name.replace("\\", "/")
    if tarinfo.isdir():
        tarinfo.mode = 0o755
    elif tarinfo.isfile():
        if (
            name.startswith("jre/bin/")
            or name.endswith("/jspawnhelper")
            or name.endswith("/jexec")
            or name.endswith(".so")
            or ".so." in Path(name).name
        ):
            tarinfo.mode = 0o755
        else:
            tarinfo.mode = 0o644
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
    tmp_file = output_file.with_name(output_file.name + ".tmp")
    if tmp_file.exists():
        tmp_file.unlink()
    try:
        with open(tmp_file, "wb") as out:
            out.write(header)
            with tarfile.open(fileobj=out, mode="w:gz", compresslevel=6) as tf:
                for item in sorted(staging_dir.rglob("*")):
                    rel = item.relative_to(staging_dir).as_posix()
                    tf.add(
                        item,
                        arcname=rel,
                        recursive=False,
                        filter=_set_linux_tar_permissions,
                    )
        try:
            tmp_file.chmod(
                tmp_file.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
            )
        except OSError:
            pass
        tmp_file.replace(output_file)
    except BaseException:
        if tmp_file.exists():
            try:
                tmp_file.unlink()
            except OSError:
                pass
        raise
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
    tmp_out = output_file.with_name(output_file.name + ".tmp")
    if tmp_out.exists():
        tmp_out.unlink()

    with tempfile.NamedTemporaryFile(
        dir=output_file.parent, suffix=".zip.tmp", delete=False
    ) as tmp_zip:
        tmp_zip_path = Path(tmp_zip.name)

    try:
        with zipfile.ZipFile(
            tmp_zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as zf:
            for item in sorted(staging_dir.rglob("*")):
                if item.is_file():
                    rel = item.relative_to(staging_dir).as_posix()
                    zf.write(item, arcname=rel)
        with open(tmp_out, "wb") as out, open(tmp_zip_path, "rb") as zp:
            out.write(header)
            shutil.copyfileobj(zp, out, length=1024 * 256)
        tmp_out.replace(output_file)
    except BaseException:
        if tmp_out.exists():
            try:
                tmp_out.unlink()
            except OSError:
                pass
        raise
    finally:
        if tmp_zip_path.exists():
            try:
                tmp_zip_path.unlink()
            except OSError:
                pass
    return len(header)

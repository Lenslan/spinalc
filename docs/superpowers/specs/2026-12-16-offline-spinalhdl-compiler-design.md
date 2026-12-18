# Offline Single-File SpinalHDL Compiler (`spinalc`) Design Specification

**Date:** 2026-12-16
**Target Platforms:** Linux x64, Windows x64
**Scope:** Fully offline, self-contained single-file compiler scripts for SpinalHDL RTL generation with local incremental compilation caching.

---

## 1. Goals and Non-Goals

### Goals
- Allow end users to compile SpinalHDL source files (`.scala` files or multi-file directories) into Verilog / SystemVerilog / VHDL on machines with **no pre-installed Java, Scala, sbt, Mill, or network access**.
- Package all runtime dependencies (minimal JRE, Scala 2.13 compiler, latest SpinalHDL core/lib/idsl-plugin, and compilation driver) into **one self-extracting script per platform**:
  - `dist/spinalc-linux-x64.sh` (Linux x64)
  - `dist/spinalc-windows-x64.cmd` (Windows x64)
- Provide a unified Python 3 packager (`build.py`) that requires **only Python 3 standard library** on the build machine (no pre-installed JDK, Scala, Go, or C compiler) and can cross-build both Linux x64 and Windows x64 artifacts from either Windows or Linux.
- Provide local SHA-256 fingerprint-based compilation caching so unchanged sources skip `scalac` invocation.

### Non-Goals
- Bundling C++ HDL simulators (Verilator, Icarus Verilog, GHDL) or C++ toolchains for SpinalSim.
- Supporting arbitrary third-party Maven libraries at runtime on offline target machines (only bundled SpinalHDL core/lib and transitive dependencies are included).
- Fine-grained Zinc per-file incremental compilation (whole source-set content fingerprinting is used for simplicity, determinism, and minimal bundle size).

---

## 2. System Architecture

The system consists of two decoupled stages:

1. **Build-Time Packager (`build.py` + `builder/`)** — Runs in an online environment with Python 3. Downloads Adoptium Temurin JDK 21 LTS (host + target), resolves and fetches the latest SpinalHDL + matching Scala 2.13 JARs via a build-time Coursier JAR, compiles `spinalc-runner.jar`, runs cross-platform `jlink` to create minimal target JREs, and emits self-extracting single-file scripts.
2. **Runtime Single-File Script (`spinalc-linux-x64.sh` / `spinalc-windows-x64.cmd`)** — Runs completely offline on target machines. On first invocation, atomically extracts its embedded payload into a build-versioned user cache directory. On all subsequent invocations, skips extraction and directly launches the bundled `jre/bin/java` with `spinalc-runner.jar`.

### Repository Layout

```text
├── build.py                        # Packager CLI entrypoint
├── builder/
│   ├── __init__.py
│   ├── jdk.py                      # Temurin JDK 21 download, jdeps module analysis, cross-jlink
│   ├── deps.py                     # Maven Central latest version discovery + Coursier fetch
│   └── packager.py                 # Runner compilation, runtime tree assembly, .sh/.cmd emission
├── runner/
│   └── src/
│       └── spinalc/
│           ├── Main.java           # CLI parsing and compilation/execution orchestration
│           ├── SourceCache.java    # SHA-256 source-set fingerprinting and atomic class cache
│           ├── MainClassFinder.java# Pure .class bytecode scanner for main(String[]) entrypoints
│           └── ScalaToolchain.java # @argfile builder and child-process scalac/java execution
├── templates/
│   ├── launcher.sh.in              # POSIX sh self-extracting header template
│   └── launcher.cmd.in             # Windows Batch self-extracting header template
├── examples/
│   ├── SingleCounter.scala         # Single-file SpinalHDL example (spinal.core)
│   └── multi_fifo/                 # Multi-file SpinalHDL example (spinal.core + spinal.lib)
└── tests/
    ├── test_builder.py             # Unit tests for packager offset/assembly/version parsing
    ├── test_runner.py              # Unit tests for Java runner (cache, main finder, argfile)
    └── test_e2e.py                 # Offline zero-environment end-to-end tests on built artifacts
```

---

## 3. Build-Time Packager Design

### CLI Interface

```bash
python build.py \
  --target all|linux|windows \
  [--spinal-version latest|X.Y.Z] \
  [--scala-version auto|2.13.X] \
  [--jdk-major 21] \
  [--cache-dir .build-cache] \
  [--out-dir dist]
```

### Build Steps

1. **JDK Acquisition (`builder/jdk.py`)**:
   - Query Adoptium API v3 (`https://api.adoptium.net/v3/assets/latest/<major>/hotspot`) to obtain a **single pinned Temurin JDK 21 release version** (same exact `semver` across host and target OSes, which `jlink` cross-targeting requires).
   - Download and cache the host JDK (for executing `javac`, `jar`, `jdeps`, `jlink`, and build-time Coursier) and each requested target OS JDK (for target `jmods/`).

2. **Dependency Resolution (`builder/deps.py`)**:
   - When `--spinal-version latest` (default), fetch Maven Central `maven-metadata.xml` for `com.github.spinalhdl:spinalhdl-core_2.13` and pick the latest non-SNAPSHOT release version.
   - Download the standalone Coursier bootstrap JAR (`coursier.jar`) into `.build-cache/` and execute it with the host JDK to resolve exact Maven transitive dependencies cleanly:
     - **Runtime set**: `com.github.spinalhdl:spinalhdl-core_2.13:<ver>`, `com.github.spinalhdl:spinalhdl-lib_2.13:<ver>`.
     - **Scala version pinning (`--scala-version auto`)**: Inspect the resolved `scala-library-2.13.X.jar` version from the runtime set so `scala-compiler` and `scala-reflect` match `spinalhdl-idsl-plugin_2.13` at the exact minor version.
     - **Compiler set**: `org.scala-lang:scala-compiler:<scala-ver>` (excluding JARs already present in the runtime set so compiler and runtime classpaths stay cleanly separated).
     - **Plugin set**: `com.github.spinalhdl:spinalhdl-idsl-plugin_2.13:<ver>` (the plugin JAR itself).

3. **Minimal JRE Creation (`builder/jdk.py`)**:
   - Run host `jdeps --multi-release 21 --ignore-missing-deps --print-module-deps` across the runtime, compiler, plugin, and runner JARs, unioned with a verified baseline (`java.base,java.logging,java.xml,java.management,java.naming,java.instrument,java.compiler,jdk.unsupported`).
   - Run cross-platform `jlink`:
     ```text
     <host-jdk>/bin/jlink \
       --module-path <target-jdk>/jmods \
       --add-modules <computed-modules> \
       --strip-debug --no-man-pages --no-header-files --compress=zip-6 \
       --output <staging>/jre
     ```

4. **Runner Compilation & Payload Layout (`builder/packager.py`)**:
   - Compile `runner/src/spinalc/*.java` with host `javac --release 21` and package `spinalc-runner.jar` with `Main-Class: spinalc.Main`.
   - Assemble the runtime staging directory:
     ```text
     manifest.properties          # build_id, spinal_version, scala_version, jdk_version, target
     jre/                         # jlink minimal JRE
     runner/
       spinalc-runner.jar
     libs/
       compiler/                  # compiler-only JARs (scala-compiler + deps)
       runtime/                   # scala-library, scala-reflect, spinalhdl-core/lib + deps
       plugins/                   # spinalhdl-idsl-plugin_2.13-<ver>.jar
     ```
   - Compute deterministic `BUILD_ID` (first 16 hex chars of SHA-256 over `manifest` versions + sorted JAR hashes + runner JAR hash + target platform).

5. **Single-File Script Emission (`builder/packager.py`)**:
   - Both launcher templates embed two fixed placeholders: `@@BUILD_ID@@` and a fixed-width 12-character right-space-padded decimal `@@PAYLOAD_OFFSET@@` (e.g., `1842        `), ensuring header byte length remains invariant after substitution with no leading zeros (avoiding octal parsing in POSIX `sh` or `set /a`).
   - **Linux (`dist/spinalc-linux-x64.sh`)**:
     - Header (`launcher.sh.in`, LF line endings, `chmod 0755`) + `.tar.gz` payload starting at exact byte `PAYLOAD_OFFSET`.
     - Uses pure POSIX `sh` (`PAYLOAD_OFFSET=1842        `; trailing unquoted spaces are ignored by `/bin/sh`) and extracts via `tail -c +$((PAYLOAD_OFFSET + 1)) "$SELF" | tar -xz -C "$TMP_DIR"`, ensuring compatibility across `dash`, `ash`, and `bash`.
   - **Windows (`dist/spinalc-windows-x64.cmd`)**:
     - Header (`launcher.cmd.in`, CRLF line endings, ending with `exit /b %RC%` + CRLF) + standard `.zip` payload starting at exact byte `PAYLOAD_OFFSET`.
     - Parses offset via `set /a PAYLOAD_OFFSET=1842        ` (which trims trailing spaces cleanly).
     - On first run only, invokes `powershell -NoProfile -Command` (`Add-Type -AssemblyName System.IO.Compression.FileSystem`) to seek `$PAYLOAD_OFFSET` bytes into `%~f0`, copy the payload slice to `%TMP_DIR%\payload.zip`, extract via `[System.IO.Compression.ZipFile]::ExtractToDirectory`, and delete `payload.zip`.
     - On subsequent runs, checks `if exist "%RUNTIME_DIR%\.ready"` and directly executes `"%RUNTIME_DIR%\jre\bin\java.exe" -Dspinalc.home="%RUNTIME_DIR%" -jar "%RUNTIME_DIR%\runner\spinalc-runner.jar" %*` without launching PowerShell.

---

## 4. Runtime CLI & Compilation Driver Design

### Cache Directories & Runtime Home
- **Runtime home**: Passed by both launchers via `-Dspinalc.home=<runtime-dir>` (falling back to the parent directory of `runner/spinalc-runner.jar`), from which `manifest.properties`, `jre/`, and `libs/` are resolved.
- **Linux cache**: `${XDG_CACHE_HOME:-$HOME/.cache}/spinalc/`
- **Windows cache**: `%LOCALAPPDATA%\spinalc\`
- Can be overridden via environment variable `SPINALC_CACHE_DIR`.
- Sub-layout:
  - `runtime/<BUILD_ID>/` — Extracted runtime bundle (guarded by `.ready` sentinel).
  - `builds/<source-set-key>/` — Per-project compilation cache containing `fingerprint.txt` and `classes/`.

### CLI Interface

```text
spinalc <path1.scala | dir1> [path2...] [options] [-- <app-args...>]

Options:
  --main <ClassName>    Fully-qualified entry object/class name (auto-detected if unique)
  --out <dir>           Working directory for RTL output (created if missing; default: ".")
  --compile-only        Compile sources only without executing the entry class
  --no-cache            Force recompilation, bypassing cached classes
  --clean-cache         Remove cached build artifacts for the given sources (or all if no sources given)
  --scalac-opt <opt>    Pass an additional flag to scalac (repeatable)
  --verbose             Print resolved classpath, cache status, and invoked commands
  --version             Display bundled SpinalHDL, Scala, JRE versions and BUILD_ID
  -h, --help            Show help message
```

### Runner Execution Pipeline (`runner/src/spinalc/`)

1. **Source Discovery (`Main.java`)**:
   - Accept one or more files or directories. Recursively collect all `*.scala` files, normalize to canonical paths, deduplicate, and sort lexicographically.
   - Fail with exit code `2` and a clear message if no `.scala` files are found or an input path does not exist.

2. **Incremental Cache Check (`SourceCache.java`)**:
   - `sourceSetKey` = first 16 hex chars of SHA-256 of sorted canonical source paths.
   - `fingerprint` = SHA-256 of: `BUILD_ID` + sorted `--scalac-opt` flags + for each source file `(canonicalPath + "\0" + sha256(fileBytes) + "\n")`.
   - If `--no-cache` is absent and `<builds>/<sourceSetKey>/fingerprint.txt` matches `fingerprint` and `classes/` exists:
     - **Cache HIT**: skip `scalac`, reuse `classes/`.
   - Otherwise:
     - **Cache MISS**: compile into a fresh temporary directory `<builds>/<sourceSetKey>/classes.tmp.<pid>`, and ONLY if `scalac` exits `0`, atomically replace `classes/` and write `fingerprint.txt`. Failed compiles leave any previous valid cache untouched and clean up `classes.tmp.<pid>`.

3. **Scala + SpinalHDL Compilation (`ScalaToolchain.java`)**:
   - Build a UTF-8 temporary `@argfile` (quoting paths containing whitespace or special characters) containing:
     - `-classpath <runtime-jars>`
     - `-Xplugin:<runtime>/libs/plugins/spinalhdl-idsl-plugin_2.13-<ver>.jar`
     - `-encoding UTF-8`
     - `-language:reflectiveCalls`
     - `-Ymacro-annotations`
     - `-d <staging-classes-dir>`
     - Any user `--scalac-opt` flags
     - All sorted `.scala` source file paths
   - Launch child JVM process:
     ```text
     <runtime>/jre/bin/java -cp <compiler-jars + runtime-jars> scala.tools.nsc.Main @<argfile>
     ```
     with `inheritIO()` so compiler warnings, errors, and formatting stream directly to the user's terminal. Propagate non-zero exit code verbatim.

4. **Main Class Auto-Detection (`MainClassFinder.java`)**:
   - Used when `--compile-only` is false and `--main` is omitted.
   - Recursively scan `*.class` under `classes/` using a lightweight pure-Java JVM classfile reader (parsing constant pool, class name, access flags, and method descriptors without loading classes or running static initializers).
   - Identify classes with a `public static` method named `main` and descriptor `([Ljava/lang/String;)V`.
   - Filter out Scala module classes ending in `$` when the corresponding non-`$` mirror class exists.
   - Outcomes:
     - Exactly 1 match: automatically select it.
     - 0 matches: print actionable error advising user to add `object MyTopVerilog extends App { SpinalVerilog(new MyTop) }` or pass `--compile-only`.
     - Multiple matches: print sorted list of discovered main classes and advise passing `--main <ClassName>`.

5. **RTL Elaboration Execution (`ScalaToolchain.java`)**:
   - Ensure `--out <dir>` exists (create directories if needed).
   - Build a UTF-8 `@argfile` for classpath (`<classes-dir>` + all `libs/runtime/*.jar`).
   - Launch child JVM process with working directory set to `--out <dir>`:
     ```text
     <runtime>/jre/bin/java @<run-argfile> <mainClass> <app-args...>
     ```
     with `inheritIO()`, propagating the user application's exit code verbatim.

---

## 5. Error Handling and Reliability

| Scenario | Handling |
|---|---|
| First extraction interrupted (Ctrl+C / crash) | Extraction runs into `<runtime>/<BUILD_ID>.tmp.<pid>`. Only after complete extraction is it renamed to `<BUILD_ID>` and `.ready` created. Incomplete `.tmp.*` directories are never used. |
| Concurrent first-run invocations | Each invocation extracts into its own `.tmp.<pid>` directory; if the target `<BUILD_ID>/.ready` already exists at rename time, the loser cleans up its `.tmp.<pid>` and uses the winner's cache. |
| Windows paths with spaces / Unicode / long classpaths | All shell/batch variables double-quoted; `scalac` and `java` always receive classpaths and source lists via UTF-8 `@argfile`. |
| Windows PowerShell ExecutionPolicy = Restricted | `launcher.cmd.in` runs `powershell -NoProfile -Command "..."` inline (not `.ps1` file execution), which bypasses script execution policy restrictions and only executes once during initial extraction. |
| Missing/corrupted cache directory | `--clean-cache` wipes cached build artifacts; if `fingerprint.txt` is missing or unreadable, runner treats it as a cache miss and recompiles cleanly. |
| User code calls `System.exit(...)` or throws `SpinalError` | User elaboration runs in an isolated child JVM process, so runner cleanup (temp `@argfile` deletion) still executes reliably and exit code is forwarded faithfully. |

---

## 6. Verification Plan

1. **Packager Unit Tests (`tests/test_builder.py`)**:
   - Verify Maven metadata XML parsing for latest release selection (ignoring SNAPSHOTs).
   - Verify fixed-width `@@PAYLOAD_OFFSET@@` substitution preserves exact header byte length.
   - Verify `.sh` and `.cmd` self-extracting payload round-trip extraction from exact byte offset.
2. **Runner Unit Tests (`tests/test_runner.py`)**:
   - Verify `MainClassFinder` detects Scala `extends App`, explicit `def main`, multiple entrypoints, and zero entrypoints without executing class initializers.
   - Verify `SourceCache` produces cache hit on unchanged files, cache miss on content change or flag change, and does not corrupt cache on failed compile.
   - Verify `@argfile` escaping for paths with spaces and quotes.
3. **End-to-End Integration Tests (`tests/test_e2e.py`)**:
   - Build both `dist/spinalc-windows-x64.cmd` and `dist/spinalc-linux-x64.sh` using `build.py`.
   - Execute `dist/spinalc-windows-x64.cmd` in a **sanitized environment** (`JAVA_HOME` unset, `PATH` stripped to only Windows system dirs — no Java, Scala, sbt, or Python):
     - Single-file SpinalHDL (`examples/SingleCounter.scala`) -> asserts valid Verilog `.v` output.
     - Multi-file SpinalHDL with `spinal.lib.StreamFifo` (`examples/multi_fifo/`) -> asserts valid Verilog `.v` and VHDL `.vhd` output, tests `--main`, `--out`, and `-- <app-args>`.
     - Incremental cache verification: second run hits cache (verified via `--verbose` and elapsed time drop); editing a source file triggers recompile and updates output RTL.
     - Error paths: syntax error returns non-zero exit code; multiple mains without `--main` lists candidates.
   - Verify `dist/spinalc-linux-x64.sh`:
     - Syntax-check header with `sh -n` (extracted header lines).
     - Extract `.tar.gz` payload from exact `PAYLOAD_OFFSET` and verify manifest, JARs, and that `jre/bin/java` is a valid Linux x86-64 ELF binary (`\x7fELF`).

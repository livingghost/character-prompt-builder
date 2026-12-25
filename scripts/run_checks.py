#!/usr/bin/env python3
"""Run every test suite and check command of the repository once, in parallel.

CI runs it once per operating system, and a contributor runs it the same way:

    python scripts/run_checks.py               every command, up to eight workers
    python scripts/run_checks.py --jobs 2      every command, two workers
    python scripts/run_checks.py --only pack   the commands whose label or command contains "pack"
    python scripts/run_checks.py --list        print the commands without running them

Select one unittest method with --case MODULE.CLASS.test_METHOD. Its private
source copy compiles imported modules on demand.

The commands are:

- every ``scripts/*_test.py`` suite, found by name;
- every ``scripts/test_*.py`` unittest module, run from ``scripts/`` as ``python -m unittest <module>``;
- every ``examples/*/*.py`` script that offers ``--check``, run with it;
- the validators in ``VALIDATORS`` and the audit of the shipped packs.

Each command runs from a temporary copy of the declared core release files,
with the source-control checks retained when present. Only the release packs
are copied, so discovery cannot read an owner's other packs. Each command owns
a separate runtime under ``<out>/runtimes``. Its ``CPB_HOME`` and explicit pack
arguments select that same directory. The pack state starts from
``config/default-pack-state.json``. When the selection includes pack preparation,
later commands copy its state and completed catalog database into their own
runtime. Managed packs, reading records, browser views and operation logs remain
private to each command and its children. Each command writes its output to
``<out>/<index>.log``. The automatic worker count is the smaller of eight and
the available CPU count. This limits contention; ``--jobs`` selects an explicit
count. Nested CLI-help batches and native numerical libraries share the available
CPU capacity across those workers, with up to four workers per suite. The runner prints
the chosen workers, Python, platform, CPU context and copied source identity
before starting commands, then one line per finished command, the slowest ten
and the log tail of every failure. Illustrative output with ``--jobs 4``:

    [ 63/109]    58.5s  exit 0  python scripts/production_resume_smoke_test.py
    ...
    slowest:
        199.8s  python scripts/production_workflow_smoke_test.py
        157.1s  cd scripts && python -m unittest test_production_execution
    ...
    109 commands: 105 passed, 4 failed in 379.7s with 4 workers
    elapsed phases: setup 0.100s; copy 0.800s; bytecode 1.000s; commands 377.000s; cleanup 0.800s

It writes ``<out>/summary.json`` and exits 1 when any command failed. The report
includes the same execution context and source identity, elapsed time from setup through source
cleanup, and separate setup, source-copy, bytecode, command and cleanup durations.
The default output is a new ``.validation-checks-*`` directory in the repository.
The runner, commands and their children keep temporary files in a temporary
directory under the system temporary directory (not ``<out>/temporary``), so
SQLite and file-lock tests run on the local temporary filesystem rather than a
repository mount. It is removed when the run finishes.
The copied Python sources receive checked-hash bytecode once. Child commands
reuse it without writing caches, and still detect source content changes.
Each command's duration is elapsed subprocess time under that concurrent workload.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import os
import platform
import py_compile
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Sequence

from package import copy_runtime_tree
from package_metadata import load_package_metadata

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
DEFAULT_PACK_STATE = ROOT / "config" / "default-pack-state.json"
COMMONS_PACK = ROOT / "packs" / "commons" / "pack.json"
SOURCE_CHECK_INPUTS = (".github", ".gitattributes", ".gitignore")

# An argument holding this token names the command's private pack runtime.
# The first command naming it prepares the seed before other commands start.
# A later command naming it runs only after that preparation succeeds.
PACK_RUNTIME = "{pack-runtime}"
RUNTIME_ARGUMENTS = (
    "--state-file", PACK_RUNTIME + "/pack-state.json",
    "--cache-dir", PACK_RUNTIME + "/cache",
    "--managed-root", PACK_RUNTIME + "/packs",
)

# Every other suite runs without arguments.
SUITE_ARGUMENTS = {"default_release_smoke_test.py": (".", *RUNTIME_ARGUMENTS)}

VALIDATORS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("release contract", ("scripts/release_contract.py",)),
    ("state protocol", ("scripts/validate_state_protocol.py", ".")),
    ("integration contracts", ("scripts/validate_integration.py",)),
    ("execution routes", ("scripts/execution_routes.py", "validate")),
    ("catalog retrieval", ("scripts/search_regression.py", *RUNTIME_ARGUMENTS)),
    ("knowledge discovery", ("scripts/sparse_discovery_eval.py", "--no-write", *RUNTIME_ARGUMENTS)),
)

# The longest commands measured in a complete four-worker run start first,
# so none of them starts last and holds the run open alone.
LONGEST_FIRST = (
    "scripts/character_sheet_smoke_test.py",
    "scripts/test_production_revision.py",
    "scripts/test_production_work_plan_cases.py",
    "scripts/test_production_reading_scope.py",
    "scripts/semantic_edit_plan_smoke_test.py",
    "scripts/craft_consultation_smoke_test.py",
    "scripts/documentation_contract_smoke_test.py",
    "scripts/test_authored_continuation.py",
    "scripts/test_production_foundation.py",
    "scripts/test_production_review.py",
    "scripts/route_reading_smoke_test.py",
    "scripts/test_production_retarget.py",
    "scripts/dispatch_recovery_smoke_test.py",
    "scripts/production_input_model_smoke_test.py",
    "scripts/production_workflow_smoke_test.py",
    "scripts/test_production_status_view.py",
    "scripts/test_runtime_snapshot.py",
    "scripts/test_production_adoption.py",
    "scripts/test_production_variation.py",
    "scripts/production_authoring_smoke_test.py",
)

TAIL_LINES = 40
AUTOMATIC_JOB_LIMIT = 8
CLI_HELP_JOB_LIMIT = 4


def cpu_context() -> dict[str, Any]:
    """Describe the reported host CPUs and the CPUs available to this process."""
    logical = os.cpu_count()
    for name in ("process_cpu_count", "sched_getaffinity"):
        probe = getattr(os, name, None)
        if probe is None:
            continue
        try:
            available = len(probe(0)) if name == "sched_getaffinity" else probe()
        except (OSError, NotImplementedError):
            continue
        if available is not None and available > 0:
            return {"logical_cpus": logical, "available_cpus": available, "cpu_source": "os." + name}
    return {"logical_cpus": logical, "available_cpus": logical or 1,
            "cpu_source": "os.cpu_count" if logical else "fallback"}


def execution_context(jobs: int | None) -> dict[str, Any]:
    """Choose bounded automatic concurrency or retain an explicit worker count."""
    context = cpu_context()
    selected_jobs = min(AUTOMATIC_JOB_LIMIT, context["available_cpus"]) if jobs is None else jobs
    return {**context,
            "jobs": selected_jobs,
            "jobs_source": "automatic" if jobs is None else "explicit",
            "child_command_workers": min(CLI_HELP_JOB_LIMIT, max(1, context["available_cpus"] // selected_jobs)),
            "temporary_directory": tempfile.gettempdir(), "runtime_scope": "command",
            "python": platform.python_version(), "python_implementation": platform.python_implementation(),
            "python_executable": sys.executable, "platform": platform.platform()}


def print_context(context: dict[str, Any]) -> None:
    """Show the execution conditions retained in summary.json before commands start."""
    print(f"workers: {context['jobs']} ({context['jobs_source']}); available CPUs: {context['available_cpus']} "
          f"({context['cpu_source']}); logical CPUs: {context['logical_cpus'] or 'unknown'}", flush=True)
    print(f"CLI-help workers per suite: {context['child_command_workers']}", flush=True)
    print(f"native library workers per suite: {context['child_command_workers']}", flush=True)
    print(f"temporary files: {context['temporary_directory']}", flush=True)
    print("pack runtimes: one private directory per command and its children", flush=True)
    print(f"runtime: {context['python_implementation']} {context['python']}; {context['platform']}", flush=True)
    print(f"python: {context['python_executable']}", flush=True)


def source_identity(root: Path) -> dict[str, str]:
    """Identify the copied release and runner whose commands are about to run."""
    metadata = load_package_metadata(root)
    return {"release": metadata.version,
            "runner_sha256": hashlib.sha256((root / "scripts/run_checks.py").read_bytes()).hexdigest(),
            "inventory_sha256": hashlib.sha256((root / "MANIFEST.json").read_bytes()).hexdigest()}


def _python(*arguments: str) -> list[str]:
    return [sys.executable, *arguments]


def suite_files() -> list[Path]:
    """Every suite run as its own script: each scripts/*_test.py file."""
    return sorted(path for path in SCRIPTS.glob("*_test.py") if not path.name.startswith("test_"))


def unittest_modules() -> list[Path]:
    """Every unittest module: each scripts/test_*.py file."""
    return sorted(SCRIPTS.glob("test_*.py"))


def example_checks() -> list[Path]:
    """Every example script that offers --check."""
    return sorted(
        path for path in (ROOT / "examples").glob("*/*.py")
        if "--check" in path.read_text(encoding="utf-8")
    )


def commands() -> list[tuple[str, list[str]]]:
    """Return every (label, argv) pair the runner runs, in start order.

    A suite and a unittest module are labelled by their repository path. A
    unittest module's argv runs from scripts/, see working_directory(). Reading
    this list writes nothing.
    """
    commons = json.loads(COMMONS_PACK.read_text(encoding="utf-8"))["pack_id"]
    suites = [
        (f"scripts/{path.name}", _python(f"scripts/{path.name}", *SUITE_ARGUMENTS.get(path.name, ())))
        for path in suite_files()
    ]
    modules = [(f"scripts/{path.name}", _python("-m", "unittest", path.stem)) for path in unittest_modules()]
    examples = [
        (f"example {path.relative_to(ROOT / 'examples').as_posix()}", _python(path.relative_to(ROOT).as_posix(), "--check"))
        for path in example_checks()
    ]
    validators = [(label, _python(*arguments)) for label, arguments in VALIDATORS]
    validators.append(("preset quality audit", _python("scripts/audit_preset_quality.py", ".", *RUNTIME_ARGUMENTS)))
    preparation = ("commons-only pack runtime",
                   _python("scripts/pack_cli.py", *RUNTIME_ARGUMENTS, "ready", "--only", commons))
    rank = {label: index for index, label in enumerate(LONGEST_FIRST)}
    listed = sorted(suites + modules + examples + validators, key=lambda item: rank.get(item[0], len(rank)))
    return [preparation, *listed]


def working_directory(argv: Sequence[str], root: Path | None = None) -> Path:
    """A unittest module runs from scripts/; every other command runs from the selected core root."""
    root = ROOT if root is None else root
    return root / "scripts" if list(argv[1:3]) == ["-m", "unittest"] else root


def display(argv: Sequence[str]) -> str:
    """The command as a person types it from the repository root."""
    text = shlex.join(["python", *argv[1:]])
    return "cd scripts && " + text if working_directory(argv) == SCRIPTS else text


def needs_runtime(argv: Sequence[str]) -> bool:
    return any(PACK_RUNTIME in argument for argument in argv)


def select(listed: Sequence[tuple[str, list[str]]], only: str | None) -> list[tuple[str, list[str]]]:
    """Keep the commands whose label or command contains ``only``, and the pack runtime preparation they read."""
    if not only:
        return list(listed)
    chosen = [item for item in listed if only in item[0] or only in display(item[1])]
    preparation = next((item for item in listed if needs_runtime(item[1])), None)
    if preparation is not None and preparation not in chosen and any(needs_runtime(argv) for _, argv in chosen):
        chosen.insert(0, preparation)
    return chosen


def command_runtime(out: Path, index: int, *, seed: Path | None = None) -> Path:
    """Give one command private state and copies of a completed catalog seed.

    The source tree and its pack paths are common to the run, so a published
    catalog remains applicable in a different configuration directory. Only
    closed catalog databases are copied. Browser views bind their runtime paths;
    logs, reading records and managed packs belong to the command that made them.
    A new directory also keeps a reused output folder from supplying old state.
    """
    parent = out / "runtimes"
    parent.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix=f"{index:03d}-", dir=parent)).resolve()
    state = DEFAULT_PACK_STATE if seed is None else seed / "pack-state.json"
    shutil.copyfile(state, home / "pack-state.json")
    if seed is not None:
        catalogs = sorted((seed / "cache").glob("catalog-*.sqlite3"))
        if catalogs:
            (home / "cache").mkdir()
        for catalog in catalogs:
            if catalog.is_symlink() or not catalog.is_file():
                raise ValueError(f"catalog seed must be a regular file: {catalog}")
            shutil.copyfile(catalog, home / "cache" / catalog.name)
    return home


def copy_check_tree(source: Path, destination: Path) -> Path:
    """Copy product-owned inputs, retaining source checks and the authored release inventory.

    The release allowlist is also the test source boundary. Source-control
    settings remain available to their own checks, and the existing manifest
    is copied unchanged so checks can detect stale generated metadata.
    """
    metadata = load_package_metadata(source)
    source_checks = tuple(name for name in SOURCE_CHECK_INPUTS
                          if (source / name).exists() or (source / name).is_symlink())
    copy_runtime_tree(
        source, destination, (*metadata.release_include, *source_checks),
        exclude_names=tuple(name for name in metadata.release_exclude_names if name not in SOURCE_CHECK_INPUTS),
    )
    manifest = source / "MANIFEST.json"
    if manifest.is_symlink():
        raise ValueError(f"symbolic links are forbidden in check inputs: {manifest}")
    if manifest.is_file():
        shutil.copyfile(manifest, destination / manifest.name)
    return destination.resolve()


def prepare_bytecode(root: Path) -> int:
    """Prepare content-checked import caches inside the disposable source copy.

    ``-B`` and ``PYTHONDONTWRITEBYTECODE`` prohibit writes, but still read these
    caches. Checked hashes detect edits even when source size and mtime agree.
    Cache preparation is an optimization: a source that cannot be compiled is
    still exercised by the selected commands, which retain their own failures.
    """
    compiled = 0
    for source in sorted(root.rglob("*.py")):
        # An inherited cache prefix must not send artifacts outside this copy.
        cache = source.parent / "__pycache__" / Path(importlib.util.cache_from_source(str(source))).name
        try:
            py_compile.compile(str(source), cfile=str(cache), doraise=True,
                               invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)
        except (OSError, py_compile.PyCompileError) as exc:
            print(f"bytecode not prepared for {source.relative_to(root)}: {exc}", flush=True)
        else:
            compiled += 1
    return compiled


def temporary_environment(temporary: Path) -> dict[str, str]:
    """Keep Python and native child-process temporary files in one temporary root."""
    temporary = temporary.resolve()
    temporary.mkdir(parents=True, exist_ok=True)
    return {name: str(temporary) for name in ("TMPDIR", "TMP", "TEMP")}


def worker_environment(workers: int) -> dict[str, str]:
    """Give nested processes and native loops the same per-suite CPU budget."""
    return {name: str(workers) for name in ("CPB_CHECK_CHILD_WORKERS", "OMP_NUM_THREADS",
                                          "OPENBLAS_NUM_THREADS", "OPENCV_FOR_THREADS_NUM")}


def run_one(index: int, label: str, argv: Sequence[str], out: Path, root: Path, *,
            child_workers: int, seed: Path | None = None, temporary: Path | None = None) -> dict[str, Any]:
    """Run one command with its own runtime and record its result and ownership."""
    home = None
    log = out / f"{index:03d}.log"
    seconds = 0.0
    with log.open("wb") as handle:
        try:
            home = command_runtime(out, index, seed=seed)
            environment = {**os.environ, **temporary_environment(temporary or (out / "temporary")),
                           **worker_environment(child_workers),
                           "CPB_HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1"}
        except (OSError, ValueError) as exc:
            handle.write(f"the command runtime could not be prepared: {exc}\n".encode("utf-8"))
            code = 127
        else:
            resolved = [argument.replace(PACK_RUNTIME, str(home)) for argument in argv]
            # A command starts its own operation and reading destination. Its
            # descendants inherit the context established inside that command.
            environment.pop("CPB_READS_LEDGER", None)
            environment.pop("CPB_PARENT_OPERATION", None)
            # Use the source copy's and interpreter's existing import caches.
            environment.pop("PYTHONPYCACHEPREFIX", None)
            started = time.monotonic()
            try:
                code = subprocess.run(resolved, cwd=working_directory(argv, root), env=environment, stdin=subprocess.DEVNULL,
                                      stdout=handle, stderr=subprocess.STDOUT, check=False).returncode
            except OSError as exc:
                handle.write(f"the command did not start: {exc}\n".encode("utf-8"))
                code = 127
            seconds = time.monotonic() - started
    return {"index": index, "label": label, "command": display(argv), "exit": code,
            "seconds": round(seconds, 2), "log": str(log), "runtime_home": str(home) if home is not None else None,
            "runtime_seed": str(seed) if seed is not None else None}


def refused(index: int, label: str, argv: Sequence[str], out: Path, reason: str) -> dict[str, Any]:
    log = out / f"{index:03d}.log"
    log.write_bytes((reason + "\n").encode("utf-8"))
    return {"index": index, "label": label, "command": display(argv), "exit": None, "seconds": 0.0, "log": str(log)}


def tail(path: str, count: int = TAIL_LINES) -> list[str]:
    text = Path(path).read_bytes().decode("utf-8", errors="replace")
    return text.splitlines()[-count:]


def run(selected: Sequence[tuple[str, list[str]]], *, jobs: int | None, out: Path,
        precompile: bool = True) -> int:
    """Run against one isolated source tree and report elapsed setup through cleanup."""
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="cpb-checks-") as temporary_root:
        temporary = Path(temporary_root)
        environment = temporary_environment(temporary)
        previous_environment = {name: os.environ.get(name) for name in environment}
        previous_temporary = tempfile.tempdir
        os.environ.update(environment)
        tempfile.tempdir = str(temporary)
        try:
            return _run_in_directory(selected, jobs=jobs, out=out, started=started, precompile=precompile,
                                     temporary=temporary)
        finally:
            tempfile.tempdir = previous_temporary
            for name, value in previous_environment.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


def _run_in_directory(selected: Sequence[tuple[str, list[str]]], *, jobs: int | None,
                      out: Path, started: float, precompile: bool, temporary: Path) -> int:
    context = execution_context(jobs)
    context["temporary_directory"] = str(temporary.resolve())
    print_context(context)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="source-", dir=out) as temporary_copy:
        setup_finished = time.monotonic()
        root = copy_check_tree(ROOT, Path(temporary_copy) / ROOT.name)
        source = source_identity(root)
        print(f"source: {source['release']}; runner {source['runner_sha256'][:12]}; "
              f"inventory {source['inventory_sha256'][:12]}", flush=True)
        copy_finished = time.monotonic()
        compiled = prepare_bytecode(root) if precompile else 0
        bytecode_finished = time.monotonic()
        results = _run(selected, jobs=context["jobs"], child_workers=context["child_command_workers"], out=out, root=root,
                       temporary=temporary)
        commands_finished = time.monotonic()
    finished = time.monotonic()
    timings = {"setup": setup_finished - started, "copy": copy_finished - setup_finished,
               "bytecode": bytecode_finished - copy_finished,
               "commands": commands_finished - bytecode_finished, "cleanup": finished - commands_finished}
    failed = [item for item in results if item["exit"] != 0]
    summary = {"jobs": context["jobs"], "context": context, "seconds": round(finished - started, 3),
               "source": source,
               "timings_seconds": {name: round(seconds, 3) for name, seconds in timings.items()},
               "bytecode_files": compiled,
               "passed": len(results) - len(failed), "failed": len(failed), "commands": results}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print_summary(summary, out)
    return 1 if failed else 0


def _run(selected: Sequence[tuple[str, list[str]]], *, jobs: int, child_workers: int, out: Path, root: Path,
         temporary: Path | None = None) -> list[dict[str, Any]]:
    """Run each command once and print every result before source cleanup."""
    total = len(selected)
    results: list[dict[str, Any]] = []
    lock = threading.Lock()

    def report(result: dict[str, Any]) -> None:
        with lock:
            results.append(result)
            status = "not run" if result["exit"] is None else f"exit {result['exit']}"
            print(f"[{len(results):3d}/{total}] {result['seconds']:7.1f}s  {status}  {result['command']}", flush=True)

    numbered = list(enumerate(selected, start=1))
    preparation = next(((index, item) for index, item in numbered if needs_runtime(item[1])), None)
    pending = numbered
    seed = None
    if preparation is not None:
        index, (label, argv) = preparation
        first = run_one(index, label, argv, out, root, child_workers=child_workers, temporary=temporary)
        report(first)
        pending = [entry for entry in numbered if entry[0] != index]
        if first["exit"] != 0:
            reason = f"not run: the pack runtime preparation failed, see {first['log']}"
            for index, (label, argv) in [entry for entry in pending if needs_runtime(entry[1][1])]:
                report(refused(index, label, argv, out, reason))
            pending = [entry for entry in pending if not needs_runtime(entry[1][1])]
        else:
            seed = Path(first["runtime_home"])
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(run_one, index, label, argv, out, root,
                               child_workers=child_workers, seed=seed, temporary=temporary)
                   for index, (label, argv) in pending]
        try:
            for future in concurrent.futures.as_completed(futures):
                report(future.result())
        except KeyboardInterrupt:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    results.sort(key=lambda item: item["index"])
    return results


def print_summary(summary: dict[str, Any], out: Path) -> None:
    """Print failures and the whole-run elapsed time after the source copy is removed."""
    results = summary["commands"]
    failed = [item for item in results if item["exit"] != 0]
    print()
    print("slowest:")
    for item in sorted(results, key=lambda entry: entry["seconds"], reverse=True)[:10]:
        print(f"  {item['seconds']:7.1f}s  {item['command']}")
    if len(results) == 1 and "--durations=1" in results[0]["command"] and results[0]["exit"] == 0:
        lines = tail(results[0]["log"])
        for index, line in enumerate(lines):
            if line == "Slowest test durations" and index + 2 < len(lines):
                print("test method including setup and cleanup: " + lines[index + 2].strip())
                break
    for item in failed:
        status = "not run" if item["exit"] is None else f"exit {item['exit']}"
        print()
        print(f"FAILED ({status}): {item['command']}  log {item['log']}")
        for line in tail(item["log"]):
            print("  | " + line)
    print()
    print(f"{len(results)} commands: {summary['passed']} passed, {summary['failed']} failed "
          f"in {summary['seconds']:.1f}s with {summary['jobs']} workers")
    print("elapsed phases: " + "; ".join(f"{name} {seconds:.3f}s" for name, seconds in summary["timings_seconds"].items()))
    print(f"summary: {out / 'summary.json'}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run every test suite and check command once, in parallel.")
    parser.add_argument("--jobs", type=int,
                        help=f"commands run at once (default: available CPU count, capped at {AUTOMATIC_JOB_LIMIT}; an explicit value overrides the cap)")
    parser.add_argument("--out", type=Path,
                        help="folder for logs, summary.json and temporary files (default: a new .validation-checks-* folder in the repository)")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--only", metavar="SUBSTRING",
                           help="run the suites or commands whose label or command contains SUBSTRING")
    selection.add_argument("--case", metavar="MODULE.CLASS.test_METHOD",
                           help="run one unittest method in a private source copy and log its duration including setup and cleanup")
    parser.add_argument("--list", action="store_true", help="print the commands without running them")
    args = parser.parse_args(argv)
    if args.jobs is not None and args.jobs < 1:
        parser.error("--jobs must be at least 1")
    if args.case is not None:
        parts = args.case.split(".")
        if len(parts) != 3 or not all(part.isidentifier() for part in parts) or not parts[2].startswith("test"):
            parser.error("--case requires MODULE.CLASS.test_METHOD from a test module in scripts/")
        if parts[0] not in {path.stem for path in (*unittest_modules(), *suite_files())}:
            parser.error(f"no test module named {parts[0]!r} in scripts/")
        selected = [(args.case, _python("-m", "unittest", "-v", "--durations=1", args.case))]
    else:
        selected = select(commands(), args.only)
        if not selected:
            parser.error(f"no command contains {args.only!r}")
    if args.list:
        for _, command in selected:
            print(display(command))
        return 0
    out = args.out.resolve() if args.out else Path(tempfile.mkdtemp(prefix=".validation-checks-", dir=ROOT))
    return run(selected, jobs=args.jobs, out=out, precompile=args.case is None)


if __name__ == "__main__":
    import stdio_utf8
    stdio_utf8.configure()
    raise SystemExit(main())

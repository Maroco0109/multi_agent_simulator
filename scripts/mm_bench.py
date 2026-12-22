"""MM-06: one isolated macOS worker at a time. Keep completed measurements."""

import argparse
import json
import platform
import resource
import sqlite3
import subprocess
import sys
from pathlib import Path
from time import monotonic, time

import mm_search_bench as search
import mm_storage_bench as storage
from si_pilot import guard, resources
from si_session import atomic_write

RESUMES = ("resume", "resume2", "resume3")
RECOVERIES = ("recover", "recover2", "recover3")


def worker(name, root, n, backend):
    def progress(step):
        if step % 25 == 0:
            print(name, backend, n, step, flush=True, file=sys.stderr)

    folder = root / f"storage-{n}-{backend}"
    start = monotonic()
    if name == "paired":
        result = storage.paired(root / "paired", backend)
    elif name == "write":
        result = storage.write(folder, n, backend, progress)
    elif name in RESUMES:
        result = storage.resume(folder, n, backend)
    elif name == "empty":
        result = {}
    else:
        folder = root / f"search-{n}"
        if name == "build-recovery":
            result = storage.prepare_recovery(folder, n)
        elif name in RECOVERIES:
            result = storage.recover(folder, n)
        elif name == "prepare":
            folder.mkdir()
            result = search.prepare(folder, n)
        else:
            result = search.measure(folder, n, backend)
    result.update(
        peak_rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, seconds=monotonic() - start
    )
    return result


def tasks():
    yield "empty", 0, "base"
    for backend in ("json", "sqlite"):
        yield "paired", 180, backend
    for n in (10, 100, 1000):
        for backend in ("json", "sqlite"):
            yield "write", n, backend
            for trial in RESUMES:
                yield trial, n, backend
    for n in (1000, 10000, 100000):
        yield "prepare", n, "both"
        for backend in ("json", "sqlite"):
            yield "search", n, backend
    yield "build-recovery", 100000, "sqlite"
    for trial in RECOVERIES:
        yield trial, 100000, "sqlite"


def run(root):
    if sys.platform != "darwin":
        raise RuntimeError("MM-06 uses macOS memory pressure and RSS units")
    root.mkdir(parents=True, exist_ok=True)
    if (root / "summary.json").exists():
        raise FileExistsError("Choose a new directory for a new benchmark")
    meta = root / "environment.json"
    if not meta.exists():
        meta.write_text(
            json.dumps(
                dict(
                    started=time(),
                    initial=resources(),
                    python=platform.python_version(),
                    sqlite=sqlite3.sqlite_version,
                    os=platform.mac_ver()[0],
                    chip=subprocess.check_output(
                        ["sysctl", "-n", "machdep.cpu.brand_string"], text=True
                    ).strip(),
                    ram=int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True)),
                ),
                indent=2,
            )
        )
    env = json.loads(meta.read_text())

    def check():
        sample = resources()
        guard(sample, env["initial"])
        if sample["free_mib"] < 20 * 1024 + 256 or time() - env["started"] >= 1800:
            raise RuntimeError("MM-06 disk or time budget reached")

    for name, n, backend in tasks():
        path = root / f"{name}-{n}-{backend}.json"
        if path.exists():
            json.loads(path.read_text())
            continue
        check()
        if storage.footprint(root.parent)["allocated_bytes"] + 256 * 2**20 > 2**31:
            raise RuntimeError("Insufficient local experiment budget")
        command = [sys.executable, __file__, str(root), "--worker", name, str(n), backend]
        print(f"Starting {name} {n} {backend}", flush=True)
        with subprocess.Popen(command) as proc:
            try:
                while True:
                    try:
                        status = proc.wait(timeout=5)
                        break
                    except subprocess.TimeoutExpired:
                        check()
            except BaseException:
                proc.terminate()
                raise
        if status:
            raise RuntimeError(f"Worker failed: {name} {n} {backend}")
        result = json.loads(path.read_text())
        print(path.name, round(result["seconds"], 3), result["peak_rss"], flush=True)
    (root / "complete.json").write_text(
        json.dumps(dict(final=resources(), elapsed=time() - env["started"]))
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--worker", nargs=3)
    args = parser.parse_args()
    if args.worker:
        name, n, backend = args.worker
        if (name, int(n), backend) not in tasks():
            parser.error("Unknown experiment")
        path = args.root / f"{name}-{n}-{backend}.json"
        if path.exists():
            raise FileExistsError(path)
        result = worker(name, args.root, int(n), backend)
        atomic_write(path, json.dumps(result, indent=2) + "\n")
    else:
        run(args.root)
        from mm_bench_report import summarize

        summary = summarize(args.root)
        atomic_write(args.root / "summary.json", json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary["goals"], indent=2))

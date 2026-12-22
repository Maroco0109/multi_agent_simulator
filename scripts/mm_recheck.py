"""MM-06.1: remeasure SQLite against the original MM-06 database, no JSON rewrites."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from statistics import median

from mm_bench import RECOVERIES, RESUMES, worker
from mm_storage_bench import footprint
from si_pilot import guard, resources


def measure(source, out):
    initial = resources()
    guard(initial, initial)
    if (
        initial["free_mib"] < 20 * 1024 + 128
        or footprint(out.parent)["allocated_bytes"] + 128 * 2**20 > 2**31
    ):
        raise RuntimeError("Insufficient benchmark disk budget")
    db = source / "search-100000/recovery/registry.sqlite3"

    def fingerprint():
        with db.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    before = fingerprint()
    baseline = json.loads((source / "summary.json").read_text())
    out.mkdir(parents=True, exist_ok=False)

    def trial(task):
        guard(resources(), initial)
        command = [sys.executable, __file__, str(source), str(out), "--task", task]
        return json.loads(subprocess.check_output(command, text=True, timeout=120))

    empty = trial("empty")["peak_rss"]
    recovery = [trial(t) for t in RECOVERIES]
    if before != fingerprint():
        raise ValueError("Recovery database changed")
    write = trial("write")
    resumes = [trial(t) for t in RESUMES]
    old = baseline["storage"]["1000"]["sqlite"]
    if any(r["state_hash"] != old["state_hash"] for r in [write, *resumes]):
        raise ValueError("Final state mismatch")
    rss = max(r["peak_rss"] for r in recovery) - empty
    duration = median(r["resume_ns"] for r in recovery)
    result = dict(
        recovery_db_sha256=before,
        empty_rss=empty,
        recovery_before=baseline["recovery"],
        recovery_trials=recovery,
        recovery_median_ns=duration,
        extra_rss=rss,
        write_before={k: old[k] for k in ("write_ns", "peak_rss", "state_hash")},
        write_after={k: v for k, v in write.items() if k != "samples"},
        resume_1000=resumes,
        goals=dict(extra_rss_256_mib=rss <= 256 * 2**20, resume_2s=duration <= 2_000_000_000),
    )
    (out / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--task", choices=("empty", *RECOVERIES, "write", *RESUMES))
    args = parser.parse_args()
    if args.task:
        recovery = args.task in RECOVERIES
        result = worker(
            args.task, args.source if recovery else args.out, 100000 if recovery else 1000, "sqlite"
        )
        print(json.dumps(result))
    else:
        print(json.dumps(measure(args.source, args.out), indent=2))

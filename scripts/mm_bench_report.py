"""Read isolated MM-06 outputs, cross-check persisted records and apply pre-set goals."""

import json
from statistics import median

from mm_session import history_rows
from si_compare import equal

from mas_sandbox import registry

MIB = 2**20


def verify_storage(root, n):
    folder = root / f"storage-{n}-sqlite"
    saved = json.loads((root / f"storage-{n}-json/checkpoint.json").read_bytes())["data"]
    with registry.connect(folder) as db:
        sid, version, next_step = db.execute("SELECT id,version,next_step FROM sessions").fetchone()
        equal([version, next_step], [saved["state"]["version"], n + 1])
        equal(db.execute("SELECT count(*) FROM requests WHERE phase='done'").fetchone()[0], n)
        equal(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        if db.execute("PRAGMA foreign_key_check").fetchone() or any(
            registry.audit(db, folder).values()
        ):
            raise ValueError("SQLite storage integrity check failed")
        rows = history_rows(db, sid, games=True)
        for event, stored in zip(saved["history"], rows, strict=True):
            equal(event, stored)
    return len(rows)


def goals(storage, search, recovery):
    j, s = storage["1000"]["json"], storage["1000"]["sqlite"]
    workload = search["100000"]["sqlite"]
    # A measured suffix alone can establish a strict lower bound for the full run.
    json_time = j["write_ns"] if j["write_ns"] is not None else j["measured_write_ns"]
    result = {
        "all_queries_exact": all(
            item["exact_match"] for pair in search.values() for item in pair.values()
        ),
        "write_time_decreased": (
            True if s["write_ns"] < json_time else False if j["write_ns"] is not None else None
        ),
        "resume_peak_decreased": s["resume_peak_rss"] < j["resume_peak_rss"],
        "resume_2s": recovery["resume_ns"] <= 2_000_000_000,
        "extra_rss_256_mib": max(workload["extra_rss"], recovery["extra_rss"]) <= 256 * MIB,
    }
    for method, limit in (("recent", 50), ("similar", 500), ("counterexample", 500)):
        result[f"{method}_p95_{limit}ms"] = workload["methods"][method]["p95_ms"] <= limit
    return result


def summarize(root):
    from mm_bench import RECOVERIES, RESUMES

    def read(key):
        return json.loads((root / f"{key}.json").read_text())

    baseline = read("empty-0-base")["peak_rss"]

    def timings(samples):
        ns = [r["resume_ns"] for r in samples]
        peak = max(r["peak_rss"] for r in samples)
        return dict(
            resume_ns=median(ns),
            trials_ns=ns,
            resume_peak_rss=peak,
            extra_rss=max(0, peak - baseline),
        )

    paired = {key: read(f"paired-180-{key}") for key in ("json", "sqlite")}
    if len(paired["json"]["sessions"]) != 18:
        raise ValueError("Missing real sessions")
    for sid, item in paired["json"]["sessions"].items():
        equal(item["state_hash"], paired["sqlite"]["sessions"][sid]["state_hash"])
        equal(verify_storage(root / "paired" / sid, 10), 10)
    storage = {}
    for n in (10, 100, 1000):
        pair = {}
        for backend in ("json", "sqlite"):
            item = read(f"write-{n}-{backend}")
            samples = item.pop("samples")
            if (
                len(samples) != n
                or sum(s["logical_bytes"] for s in samples) != item["logical_bytes"]
            ):
                raise ValueError("Missing storage measurements")
            trials = [read(f"{t}-{n}-{backend}") for t in RESUMES]
            for trial in trials:
                equal(trial["state_hash"], item["state_hash"])
            pair[backend] = dict(item, **timings(trials))
        equal(pair["sqlite"]["state_hash"], pair["json"]["state_hash"])
        equal(verify_storage(root, n), n)
        storage[str(n)] = pair
    search = {}
    for n in (1000, 10000, 100000):
        pair = {}
        for backend in ("json", "sqlite"):
            item = read(f"search-{n}-{backend}")
            if not all(r["samples"] == 300 and r["exact_match"] for r in item["methods"].values()):
                raise ValueError("Incomplete query samples")
            plans = item.pop("plans")
            if backend == "sqlite" and not plans:
                raise ValueError("Missing query plans")
            if n == 100000 and backend == "sqlite":
                item["plans"] = [json.loads(p) for p in dict.fromkeys(json.dumps(p) for p in plans)]
            pair[backend] = dict(item, extra_rss=max(0, item["peak_rss"] - baseline))
        search[str(n)] = pair
    recovery = timings([read(f"{t}-100000-sqlite") for t in RECOVERIES])
    return dict(
        environment=read("environment"),
        complete=read("complete"),
        empty_rss=baseline,
        paired=paired,
        storage=storage,
        stored_history_exact=True,
        search=search,
        recovery=recovery,
        goals=goals(storage, search, recovery),
    )

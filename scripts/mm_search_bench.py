"""MM-06 synthetic retrieval workload, prepared separately from timed processes."""

import json
import math
import sqlite3
from contextlib import closing
from statistics import median
from time import perf_counter_ns

from mm_recall import retrieve
from si_session import FAILURES, METHODS, recall_examples

from mas_sandbox.core.canonical import canonical_json

SID = "synthetic/F-11"


def source_rows():
    with closing(sqlite3.connect("file:runs/mm/mm-03/registry.sqlite3?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = []
        for row in db.execute(
            "SELECT d.payload FROM step_details d JOIN sessions s ON d.session_id=s.id "
            "WHERE s.run_id IN ('si-03','si-04','si-05') ORDER BY d.session_id,d.step"
        ):
            event = json.loads(row[0])
            rows.append(
                {k: event[k] for k in ("step", "diagnosis", "candidate", "decision", "response")}
            )
        if len(rows) != 180:
            raise ValueError("Expected the 180 verified MM-03 decisions")
        identity = json.loads(
            db.execute("SELECT identity FROM sessions WHERE id='si-05/F-11'").fetchone()[0]
        )
    return identity, rows


def build(folder, n, identity, originals):
    """Replicate diagnosis distribution only. No games, prompts or training occur."""
    if n < 3 or not originals:
        raise ValueError("Need at least three synthetic observations")
    identity = dict(identity, arm="F", seed=11, limit=n + 1)
    history = [dict(originals[i % len(originals)], step=i + 1) for i in range(n)]
    with closing(sqlite3.connect(folder / "search.sqlite3")) as db:
        db.executescript("""
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY,arm TEXT,seed INTEGER,identity TEXT,
                next_step INTEGER,step_limit INTEGER);
            CREATE TABLE steps (
                session_id TEXT,step INTEGER,decision TEXT,candidate TEXT,agents INTEGER,
                primary_failure TEXT,unseen INTEGER,seen_exhausted INTEGER,
                lost_agents INTEGER,empty INTEGER,collided INTEGER,
                PRIMARY KEY(session_id,step));
            CREATE INDEX by_failure ON steps(session_id,primary_failure,decision,step DESC);
            CREATE TABLE step_details (
                session_id TEXT,step INTEGER,payload TEXT,PRIMARY KEY(session_id,step));
        """)
        db.execute(
            "INSERT INTO sessions VALUES(?,?,?,?,?,?)",
            (SID, "F", 11, canonical_json(identity), n + 1, n + 1),
        )
        db.executemany(
            "INSERT INTO steps VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    SID,
                    h["step"],
                    h["decision"],
                    canonical_json(h["candidate"]) if h["candidate"] is not None else None,
                    h["diagnosis"]["agents"],
                    h["diagnosis"]["primary"] or "",
                    *(h["diagnosis"]["counts"][k] for k in FAILURES),
                )
                for h in history
            ],
        )
        db.executemany(
            "INSERT INTO step_details VALUES(?,?,?)",
            [(SID, h["step"], canonical_json({"response": h["response"]})) for h in history],
        )
        db.commit()
    (folder / "history.json").write_text(json.dumps(history, separators=(",", ":")))
    # Each distinct observation repeats every source period. The latest three
    # copies dominate earlier copies under every rank and latest-first tie rule.
    tail = history[-3 * len(originals) :]
    queries = []
    for i in range(100):
        diagnosis = originals[(i * 37) % len(originals)]["diagnosis"]
        queries.append(
            dict(
                diagnosis=diagnosis,
                expected={
                    method: recall_examples(tail, diagnosis, 3, method) for method in METHODS
                },
            )
        )
    (folder / "queries.json").write_text(json.dumps(dict(n=n, identity=identity, queries=queries)))
    return dict(
        n=n,
        queries=100,
        synthetic=True,
        source_period=len(originals),
        bytes=sum(p.stat().st_size for p in folder.iterdir() if p.is_file()),
    )


def prepare(folder, n):
    identity, originals = source_rows()
    return build(folder, n, identity, originals)


def stats(samples):
    ordered = sorted(samples)
    return dict(
        median_ms=median(ordered) / 1e6,
        p95_ms=ordered[math.ceil(len(ordered) * 0.95) - 1] / 1e6,
        samples=len(samples),
    )


def measure(folder, n, backend):
    if backend not in ("json", "sqlite"):
        raise ValueError("Unknown backend")
    data = json.loads((folder / "queries.json").read_text())
    if data["n"] != n:
        raise ValueError("Workload size mismatch")
    started = perf_counter_ns()
    history = None
    db = None
    if backend == "json":
        history = json.loads((folder / "history.json").read_text())
    else:
        db = sqlite3.connect(f"file:{folder / 'search.sqlite3'}?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
    load_ns = perf_counter_ns() - started

    def query(item, method):
        if db is not None:
            return retrieve(db, SID, data["identity"], n + 1, item["diagnosis"], 3, method)[1]
        return recall_examples(history, item["diagnosis"], 3, method)

    plans = []
    if db is not None:

        def trace(sql):
            if sql.lstrip().upper().startswith("SELECT"):
                plans.append(
                    dict(sql=sql, plan=[list(r) for r in db.execute("EXPLAIN QUERY PLAN " + sql)])
                )

    results = {}
    try:
        for method in METHODS:
            first = data["queries"][0]
            start = perf_counter_ns()
            actual = query(first, method)
            first_ns = perf_counter_ns() - start
            if actual != first["expected"][method]:
                raise ValueError("First query mismatch")
            samples = []
            for _ in range(3):
                for item in data["queries"]:
                    start = perf_counter_ns()
                    actual = query(item, method)
                    samples.append(perf_counter_ns() - start)
                    if actual != item["expected"][method]:
                        raise ValueError("Retrieval mismatch")
            results[method] = dict(stats(samples), first_query_ms=first_ns / 1e6, exact_match=True)
            if db is not None:
                db.set_trace_callback(trace)
                query(first, method)
                db.set_trace_callback(None)
    finally:
        if db is not None:
            db.close()
    return dict(
        n=n,
        backend=backend,
        load_ms=load_ns / 1e6,
        queries=100,
        repeats=3,
        methods=results,
        plans=plans,
        exact_match=True,
    )

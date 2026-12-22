"""MM-06: replay F-11 storage boundaries, without proposal generation or matches."""

import gc
import json
from copy import copy
from pathlib import Path
from time import perf_counter_ns

from mm_session import SQLiteSession
from si_compare import equal
from si_session import Session

from mas_sandbox import registry
from mas_sandbox.core.canonical import canonical_json, sha256_hex


def source():
    frozen = json.loads(Path("docs/experiments/25-frozen.json").read_text())
    expected = next(
        r["checkpoint"] for r in frozen["strategies"] if r["arm"] == "F" and r["train_seed"] == 11
    )
    data = json.loads(Path("runs/si-05/F-11/checkpoint.json").read_text())["data"]
    equal(sha256_hex(canonical_json(data)), expected)
    return data


def events(history, n):
    """Repeat the same measured blocks, remapping only positional keys."""
    for index in range(n):
        block, i = divmod(index, len(history))
        row = history[i]
        offset = block * len(history)
        versions = block * history[-1]["version"]
        yield dict(
            row,
            step=index + 1,
            version_before=row["version_before"] + versions,
            version=row["version"] + versions,
            recall=[r + offset for r in row["recall"]],
        )


class Tape:
    # Bypass policy limits only in the synthetic storage harness. Never run a policy.
    def can_prepare(self):
        return len(self.history) < self.identity["limit"]

    def make_request(self):
        return self.request, self.menu, 0

    def decide(self):
        return self.event


class JsonTape(Tape, Session):
    pass


class SqlTape(Tape, SQLiteSession):
    pass


def open_store(folder, n, backend, resume=False, *, data=None):
    if data is None:
        data = source()
    identity = dict(data["identity"], limit=n)
    if backend == "json":
        return JsonTape(folder, identity, resume=resume)
    run = SqlTape(folder, "bench", identity, resume=resume)
    if not resume and n > 10:
        # Only the stress fixture revisits a strategy. Keep seen a set.
        with registry.connect(folder) as db:
            db.execute("""CREATE TRIGGER repeated BEFORE INSERT ON seen
                WHEN EXISTS(SELECT 1 FROM seen WHERE session_id=NEW.session_id AND genes=NEW.genes)
                BEGIN SELECT RAISE(IGNORE); END""")
    return run


def footprint(folder):
    stats = [p.stat() for p in folder.rglob("*") if p.is_file()]
    return dict(
        files=len(stats),
        disk_bytes=sum(s.st_size for s in stats),
        allocated_bytes=sum(s.st_blocks * 512 for s in stats),
    )


def stage(run, event):
    run.event = event
    run.request = {
        k: event[k]
        for k in (
            "step",
            "parent",
            "version_before",
            "diagnosis",
            "summary",
            "recall",
            "method",
            "prompt",
        )
        if k in event
    }
    run.request["games"] = {"train": event["games"]["train"]}
    run.menu = json.loads(event["prompt"])["menu"]
    return event["response"], event.get("usage", {})


def json_prefix(run, log):
    """Recover exact byte totals without inventing timing samples lost on interruption."""
    prior = copy(run)
    prior.history = []
    recorded = {}
    if log.exists():
        for line in log.read_text().splitlines():
            item = json.loads(line)
            recorded[item["step"]] = item
    inner = 0

    def size(pending):
        # The bracket pair and digest length are constant. Add the canonical array interior.
        data = dict(identity=run.identity, state=prior.state(), pending=pending, history=[])
        return len(canonical_json(dict(data=data, digest="0" * 64))) + 1 + inner

    initial = size(None)
    samples = []
    for event in run.history:
        response = stage(prior, event)
        pending = prior.answer(prior.request, prior.menu, response)
        before = size(pending)
        inner += len(canonical_json(event)) + int(bool(prior.history))
        prior.history.append(event)
        after = size(None)
        sample = recorded.get(
            event["step"],
            dict(
                step=event["step"], response_ns=None, decision_ns=None, logical_bytes=before + after
            ),
        )
        equal(sample["logical_bytes"], before + after)
        samples.append(sample)
    equal(size(run.pending), run.path.stat().st_size)
    return initial, samples


def write(folder, n, backend, check, *, session=None):
    data = session if session is not None else source()
    restarting = backend == "json" and (folder / "checkpoint.json").is_file()
    start = perf_counter_ns()
    run = open_store(folder, n, backend, resume=restarting, data=session)
    setup_ns = None if restarting else perf_counter_ns() - start
    log = folder.with_suffix(".samples.jsonl")
    if restarting:
        initial, samples = json_prefix(run, log)
    else:
        initial, samples = footprint(folder)["disk_bytes"], []
    for event in events(data["history"], n):
        if event["step"] <= len(run.history):
            equal(run.history[event["step"] - 1], event)
            continue
        response = stage(run, event)
        had_pending = run.pending is not None
        start = perf_counter_ns()
        if not run.prepare(lambda *_, response=response: response):
            raise ValueError("Early stop")
        response_ns = None if had_pending else perf_counter_ns() - start
        equal(run.pending["candidate"], event["candidate"])
        if backend == "json":
            size = run.path.stat().st_size
        else:
            size = len(canonical_json(run.request)) + len(canonical_json(run.pending))
        start = perf_counter_ns()
        run.finish()
        decision_ns = perf_counter_ns() - start
        # App-level payload, not physical writes or SQL/index overhead.
        size += run.path.stat().st_size if backend == "json" else len(canonical_json(event))
        samples.append(
            dict(
                step=event["step"],
                response_ns=response_ns,
                decision_ns=decision_ns,
                logical_bytes=size,
            )
        )
        if backend == "json" and n >= 1000:
            with log.open("a") as out:
                print(json.dumps(samples[-1]), file=out)
        if restarting and event["step"] % 5 == 0:
            # Bound temporary serialization objects between samples after a pressure stop.
            gc.collect()
        check(event["step"])
    if backend == "json" and n == 10:
        equal(json.loads(run.path.read_text())["data"], data)
    measured = sum((s["response_ns"] or 0) + (s["decision_ns"] or 0) for s in samples)
    missing = sum(s["response_ns"] is None or s["decision_ns"] is None for s in samples)
    return dict(
        setup_ns=setup_ns,
        initial_bytes=initial,
        write_ns=None if missing else measured,
        measured_write_ns=measured,
        untimed_rounds=missing,
        logical_bytes=sum(s["logical_bytes"] for s in samples),
        last_bytes=samples[-1]["logical_bytes"],
        samples=samples,
        state_hash=sha256_hex(canonical_json(run.state())),
        **footprint(folder),
    )


def resume(folder, n, backend):
    start = perf_counter_ns()
    run = open_store(folder, n, backend, resume=True)
    elapsed = perf_counter_ns() - start
    if len(run.history) != n or run.pending is not None:
        raise ValueError("Incomplete recovery")
    return dict(resume_ns=elapsed, state_hash=sha256_hex(canonical_json(run.state())))


def prepare_recovery(folder, n):
    """Create a compact but restorable v3 session using the search fixture's exact IDs."""
    from mm_migrate import insert_rows, project

    from mas_sandbox.rl.evolution import DEFAULT

    history = json.loads((folder / "history.json").read_text())
    if len(history) != n:
        raise ValueError("Recovery fixture size mismatch")
    identity = json.loads((folder / "queries.json").read_text())["identity"]
    identity = dict(identity, limit=n, settings={"recall": 0, "policy": "synthetic"})
    root = folder / "recovery"
    run = SQLiteSession(root, "load", identity)
    active, version = DEFAULT, 0
    with registry.connect(root) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for event in history:
            event.update(parent=active, version_before=version, recall=[])
            if event["decision"] == "accept":
                active = event["candidate"]
                version += 1
                run.register(db, version, active, event["step"])
            event.update(active=active, version=version)
            run.history.append(event)
        state = run.state()
        for start in range(0, n, 1000):
            batch = [dict(h, games={}) for h in history[start : start + 1000]]
            rows = project(
                run.run_id, dict(identity=identity, state=state, history=batch), "", model=run.model
            )
            for table in ("steps", "step_details"):
                insert_rows(db, table, rows[table])
        db.executemany("INSERT OR IGNORE INTO seen VALUES(?,?)", rows["seen"])
        db.execute(
            """UPDATE sessions SET version=?,active=?,next_step=?,rng_seed=?,
                   checkpoint=?,status='complete' WHERE id=?""",
            (
                version,
                canonical_json(active),
                n + 1,
                str(state["rng_seed"]),
                run.checkpoint(),
                run.sid,
            ),
        )
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Invalid recovery fixture")
    (folder / "recovery-identity.json").write_text(canonical_json(identity))
    return dict(steps=n, versions=version + 1, **footprint(root))


def recover(folder, n):
    identity = json.loads((folder / "recovery-identity.json").read_text())
    start = perf_counter_ns()
    run = SQLiteSession(folder / "recovery", "load", identity, resume=True)
    elapsed = perf_counter_ns() - start
    if len(run.history) != n or run.pending is not None:
        raise ValueError("Incomplete session restore")
    return dict(resume_ns=elapsed, steps=n)


def paired(root, backend):
    """Use all 18 original ten-round sessions, one independent store per seed/arm."""
    from mm_registry import verified_sessions

    _, sources = verified_sessions()
    sessions = {}
    for path, data, _ in sources:
        key = path.parent.name
        result = write(
            root / key / f"storage-10-{backend}", 10, backend, lambda _: None, session=data
        )
        result.pop("samples")
        sessions[key] = result
    return dict(
        sessions=sessions,
        **{
            k: sum(r[k] for r in sessions.values())
            for k in ("logical_bytes", "write_ns", "setup_ns", "disk_bytes", "initial_bytes")
        },
    )

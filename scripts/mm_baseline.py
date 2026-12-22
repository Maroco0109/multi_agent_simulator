"""MM-01: measure the existing SI JSON path with recorded responses, never a model."""

import argparse
import hashlib
import json
import resource
import sys
from collections import Counter
from math import ceil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter_ns

from si_compare import equal
from si_final import DOCS, SOURCES, freeze, write_csv
from si_pilot import guard, resources
from si_session import METHODS, Session, recall_examples

from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.rl import si_maps


def session_record(path, expected):
    record = dict(
        kind="si",
        path=str(path),
        arm=expected["arm"],
        seed=expected["train_seed"],
        source=str(DOCS / "25-frozen.json"),
        expected_digest=expected["checkpoint"],
    )
    try:
        payload = path.read_bytes()
        record.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        saved = json.loads(payload)
        data = saved["data"]
        identity = data["identity"]
        if (identity["arm"], identity["seed"], data["state"]["active"]) != (
            expected["arm"],
            expected["train_seed"],
            expected["genes"],
        ):
            return dict(record, status="config_mismatch")
        digest = sha256_hex(canonical_json(data))
        if saved["digest"] != digest or digest != expected["checkpoint"]:
            return dict(record, status="hash_mismatch")
        history = data["history"]
        return dict(
            record,
            status="verified",
            model_id=identity["model_id"],
            version=data["state"]["version"],
            rounds=len(history),
            accepted=sum(h["decision"] == "accept" for h in history),
            games=sum(len(rows) for h in history for rows in h["games"].values()),
        )
    except FileNotFoundError:
        return dict(record, status="missing")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return dict(record, status="invalid")


def sessions():
    published = json.loads((DOCS / "25-frozen.json").read_text())
    expected = {(item["arm"], item["train_seed"]): item for item in published["strategies"]}
    return [
        session_record(Path(f"runs/si-{stage}/{arm}-{seed}/checkpoint.json"), expected[arm, seed])
        for stage, arms in SOURCES
        for arm in arms
        for seed in si_maps.SEEDS
    ]


class TimedSession(Session):
    def save(self):
        start = perf_counter_ns()
        super().save()
        self.save_ns = perf_counter_ns() - start
        self.save_bytes = self.path.stat().st_size


def replay(data, folder):
    """Run prepare/finish on recorded games. Time only persistence, lookup and resume."""
    identity = data["identity"]
    run = TimedSession(folder, identity)
    initial_bytes = run.save_bytes
    initial_ns = run.save_ns
    samples = []
    for event in data["history"]:
        sample = dict(arm=identity["arm"], seed=identity["seed"], step=event["step"])
        for method in METHODS:
            start = perf_counter_ns()
            cases = recall_examples(run.history, event["diagnosis"], 3, method)
            sample[method + "_ns"] = perf_counter_ns() - start
            if event.get("method", identity["settings"].get("retrieval")) == method:
                equal([r["step"] for r in cases], event["recall"])

        def recorded(genes, cases, event=event):
            if cases == si_maps.GATE:
                if list(genes) == event["parent"]:
                    return event["before"], event["games"]["parent"]
                equal(genes, event["candidate"])
                return event["after"], event["games"]["candidate"]
            equal(cases, si_maps.training(identity["seed"]))
            equal(genes, event["parent"])
            return event["summary"], event["games"]["train"]

        def respond(step, prompt, menu, seed, event=event):
            equal([step, prompt], [event["step"], event["prompt"]])
            return event["response"], event.get("usage", {})

        run.measure = recorded
        if not run.prepare(respond):
            raise ValueError("Unexpected replay termination")
        sample.update(response_ns=run.save_ns, response_bytes=run.save_bytes)
        run.finish()
        sample.update(decision_ns=run.save_ns, decision_bytes=run.save_bytes)
        start = perf_counter_ns()
        restored = Session(folder, identity, resume=True)
        sample["resume_ns"] = perf_counter_ns() - start
        equal(restored.history[-1], event)
        samples.append(sample)
    equal(json.loads(run.path.read_text())["data"], data)
    return dict(initial_bytes=initial_bytes, initial_ns=initial_ns), samples


def check_budget(initial, start):
    current = resources()
    guard(current, initial)
    if current["free_mib"] < 20 * 1024 or monotonic() - start >= 1800:
        raise RuntimeError("MM-01 disk or time budget reached")
    return current


def benchmark(out, records, check):
    check()
    frozen, _ = freeze(Path("runs"))
    equal(frozen, json.loads((DOCS / "25-frozen.json").read_text()))
    samples = []
    for record in records:
        check()
        with TemporaryDirectory(dir=out) as tmp:
            payload = Path(record["path"]).read_bytes()
            if hashlib.sha256(payload).hexdigest() != record["sha256"]:
                raise ValueError("Session changed after inventory")
            init, rows = replay(json.loads(payload)["data"], Path(tmp) / "replay")
            record.update(init)
            samples.extend(rows)
    write_csv(out / "timings.csv", samples)
    return samples


def latency(samples):
    result = {}
    for name in (*METHODS, "response", "decision", "resume"):
        values = sorted(r[name + "_ns"] for r in samples)
        result[name] = dict(median_ns=median(values), p95_ns=values[ceil(0.95 * len(values)) - 1])
    return result


def main(out):
    from mm_models import inventory

    start = monotonic()
    initial = resources()

    def check():
        return check_budget(initial, start)

    check()
    out.mkdir(parents=True, exist_ok=False)
    records = sessions()
    models = inventory()
    items = models + records
    counts = Counter((r["kind"], r["status"]) for r in items)
    ok = counts == {
        ("q", "verified"): 40,
        ("ppo", "verified"): 15,
        ("legacy_q", "unsupported"): 3,
        ("si", "verified"): 18,
    }
    try:
        if not ok:
            raise ValueError(f"Inventory mismatch: {counts}")
        samples = benchmark(out, records, check)
    finally:
        (out / "inventory.json").write_text(json.dumps(items, indent=2) + "\n")
    summary = dict(
        python=sys.version.split()[0],
        initial=initial,
        final=check(),
        elapsed_seconds=monotonic() - start,
        peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        latency=latency(samples),
        rounds=len(samples),
        games=sum(r["games"] for r in records),
        accepted=sum(r["accepted"] for r in records),
        model_calls=0,
        final_bytes=sum(r["bytes"] for r in records),
        written_bytes=sum(r["initial_bytes"] for r in records)
        + sum(r["response_bytes"] + r["decision_bytes"] for r in samples),
        save_ns=sum(r["initial_ns"] for r in records)
        + sum(r["response_ns"] + r["decision_ns"] for r in samples),
    )
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    main(parser.parse_args().out)

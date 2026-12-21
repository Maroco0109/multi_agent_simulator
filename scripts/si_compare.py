"""Validate SI-03/04 recorded comparisons without model calls or new simulations."""

import argparse
import csv
import json
from pathlib import Path

from si_session import LIMIT, Session, contract, diagnose, gate, recall_examples
from si_study import ARMS, INSTRUCTION, RETRIEVAL

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.core.rng import derive_seed
from mas_sandbox.rl import si_maps
from mas_sandbox.rl.evolution import DEFAULT, NAMES
from mas_sandbox.rl.improvement import options
from mas_sandbox.rl.si_diagnostics import COUNTERS


def aggregate(rows, cases):
    if [(r["suffix"], r["seed"]) for r in rows] != list(cases):
        raise ValueError("Unexpected cases or held-out leakage")
    groups = {}
    for r in rows:
        if any(type(r[k]) is not int or r[k] < 0 for k in COUNTERS):
            raise ValueError("Invalid diagnostic counter")
        if (
            r["games"] != 1
            or r["agents"] != 3
            or r["escaped"] + r["exhausted"] + r["timeout"] != 3
            or r["unseen"] + r["seen_not_arrived"] + r["arrived_not_escaped"] + r["escaped"] != 3
        ):
            raise ValueError("Impossible episode")
        totals = groups.setdefault(r["suffix"], dict.fromkeys(COUNTERS, 0))
        for k in COUNTERS:
            totals[k] += r[k]
    return groups


def equal(a, b):
    if canonical_json(a) != canonical_json(b):
        raise ValueError("Recorded comparison mismatch")


def verify_session(folder, arm, seed, baseline):
    raw = json.loads((folder / "checkpoint.json").read_text())["data"]
    identity = raw["identity"]
    limit = 3 if arm in RETRIEVAL else 0
    settings = identity["settings"]
    equal(settings["recall"], limit)
    equal(settings.get("retrieval"), RETRIEVAL.get(arm))
    expected = contract(seed, arm, identity["model_id"], identity["settings"])
    session = Session(folder, expected, resume=True)
    if session.pending is not None or len(session.history) > LIMIT:
        raise ValueError("Incomplete or over-budget session")
    current, version, seen = DEFAULT, 0, {DEFAULT}
    final = baseline
    rounds, exported, games = [], [], []
    for step, h in enumerate(session.history, 1):
        menu = options(current, seen)
        equal([h["step"], h["parent"], h["version_before"]], [step, current, version])
        request = json.loads(h["prompt"])
        keys = {"menu", "parameters", "examples", "summary", "diagnosis"}
        if arm in ("C", "D", "E"):
            keys.add("instruction")
            equal(request.get("instruction"), INSTRUCTION)
        equal(sorted(request), sorted(keys))
        equal(request["menu"], menu)
        equal(request["parameters"], dict(zip(NAMES, current, strict=True)))
        examples = recall_examples(
            session.history[: step - 1], h["diagnosis"], limit, RETRIEVAL.get(arm, "recent")
        )
        equal(request["examples"], examples)
        equal(h["recall"], [e["step"] for e in examples])
        summary = aggregate(h["games"]["train"], si_maps.training(seed))
        equal(h["summary"], summary)
        equal(request["summary"], summary)
        equal(h["diagnosis"], diagnose(summary))
        equal(request["diagnosis"], h["diagnosis"])
        response = h["response"]
        if arm in ("A", "B"):
            rng = derive_seed(seed, "si", step)
            equal(response, ARMS[arm](step, h["prompt"], tuple(menu), rng))
        valid = (
            isinstance(response, dict)
            and set(response) == {"choice"}
            and isinstance(response["choice"], str)
        )
        candidate = menu.get(response["choice"]) if valid else None
        equal(h["candidate"], candidate)
        if candidate is None:
            decision, delta = "error", {}
            equal(h["before"], {})
            equal(h["after"], {})
            equal(sorted(h["games"]), ["train"])
        else:
            equal(sorted(h["games"]), ["candidate", "parent", "train"])
            before = aggregate(h["games"]["parent"], si_maps.GATE)
            after = aggregate(h["games"]["candidate"], si_maps.GATE)
            equal(h["before"], before)
            equal(h["after"], after)
            equal(before, final)
            decision, delta = gate(before, after)
            seen.add(candidate)
            if decision == "accept":
                current, final, version = candidate, after, version + 1
        equal(
            [h["decision"], h["delta"], h["active"], h["version"]],
            [decision, delta, current, version],
        )
        usage = h.get("usage", {})
        if arm in ("C", "D", "E"):
            fields = ["elapsed_ms"] if candidate is None else ["elapsed_ms", "inputs", "outputs"]
            if any(type(usage.get(k)) is not int or usage[k] < 0 for k in fields):
                raise ValueError("Missing or invalid model usage")

        rounds.append(
            dict(
                arm=arm,
                seed=seed,
                step=step,
                version=version,
                decision=decision,
                choice=response.get("choice", ""),
                error=response.get("error", ""),
                score_delta=sum(d["score"] for d in delta.values()) if delta else "",
                escape_delta=sum(d["escaped"] for d in delta.values()) if delta else "",
                inputs=usage.get("inputs", ""),
                outputs=usage.get("outputs", ""),
                elapsed_ms=usage.get("elapsed_ms", ""),
            )
        )
        exported.append({k: v for k, v in h.items() if k != "games"})
        for role in ("train", "parent", "candidate"):
            games.extend(dict(step=step, role=role, **r) for r in h["games"].get(role, []))
    if len(session.history) < LIMIT and options(current, seen):
        if len(session.history) < 3 or any(h["decision"] != "error" for h in session.history[-3:]):
            raise ValueError("Premature session termination")
    for filename, expected_rows in (("history.jsonl", exported), ("games.jsonl", games)):
        equal([json.loads(s) for s in (folder / filename).read_text().splitlines()], expected_rows)
    n = sum(r["games"] for r in final.values())
    score = sum(r["score"] for r in final.values())
    escaped = sum(r["escaped"] for r in final.values())
    return rounds, dict(
        arm=arm,
        seed=seed,
        rounds=len(rounds),
        accepted=version,
        errors=sum(r["decision"] == "error" for r in rounds),
        score=score / n,
        escape_rate=escaped / (3 * n),
        score_delta=(score - sum(r["score"] for r in baseline.values())) / n,
        strategy=json.dumps(current),
    )


def report(root, control=None):
    baseline = json.loads((root / "baseline.json").read_text())
    games = [json.loads(line) for line in (root / "baseline.jsonl").read_text().splitlines()]
    equal(aggregate(games, si_maps.GATE), baseline)
    rows, summaries = [], []
    if control is not None:
        equal(json.loads((control / "baseline.json").read_text()), baseline)
    reference = None
    for arm in ("C", "D", "E") if control is not None else ("A", "B", "C"):
        for seed in si_maps.SEEDS:
            source = control if arm == "C" and control is not None else root
            folder = source / f"{arm}-{seed}"
            rr, ss = verify_session(folder, arm, seed, baseline)
            if control is not None:
                data = json.loads((folder / "checkpoint.json").read_text())["data"]
                identity = data["identity"]
                shared = {
                    k: v
                    for k, v in identity["settings"].items()
                    if k not in ("policy", "retrieval", "recall")
                }
                model = [identity["model_id"], shared]
                if reference is None:
                    reference = model
                equal(model, reference)
                for row, h in zip(rr, data["history"], strict=True):
                    row["recall"] = json.dumps(h["recall"])
            rows.extend(rr)
            summaries.append(ss)
    summaries.insert(
        0,
        dict(
            arm="FM",
            seed="",
            rounds=0,
            accepted=0,
            errors=0,
            score=sum(g["score"] for g in games) / len(games),
            escape_rate=sum(g["escaped"] for g in games) / (3 * len(games)),
            score_delta=0,
            strategy=json.dumps(DEFAULT),
        ),
    )
    for filename, data in (("rounds.csv", rows), ("summary.csv", summaries)):
        with (root / filename).open("w") as f:
            writer = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(data)
    return summaries


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--control", type=Path, help="SI-03 directory for a C/D/E comparison")
    args = parser.parse_args()
    print(json.dumps(report(args.root, args.control), indent=2))

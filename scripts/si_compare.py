"""Validate SI-03/04/05 recorded comparisons without model calls or new simulations."""

import argparse
import csv
import json
from pathlib import Path

from si_session import (
    LIMIT,
    METHODS,
    Session,
    adaptive_method,
    contract,
    diagnose,
    gate,
    recall_examples,
)
from si_study import ARMS, INSTRUCTION, RETRIEVAL

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.core.rng import derive_seed
from mas_sandbox.rl import si_maps
from mas_sandbox.rl.evolution import DEFAULT, NAMES, config
from mas_sandbox.rl.improvement import options
from mas_sandbox.rl.si_diagnostics import COUNTERS


def secured_loot(row):
    """SI records use positive loot weights and count inventory on failed agents as lost."""
    cfg = config(row["suffix"])
    if cfg.score.loot <= 0:
        raise ValueError("Cannot infer secured loot without a positive loot score")
    escaped, lost = row["escaped"], row["lost"]
    carriers = escaped - row["empty"]
    secured, remainder = divmod(row["score"] - cfg.score.extraction * escaped, cfg.score.loot)
    if (
        remainder
        or secured < 0
        or secured + lost > cfg.loot_cells * cfg.loot_stack
        or ("secured" in row and (type(row["secured"]) is not int or row["secured"] != secured))
        or not 0 <= carriers <= secured
        or bool(carriers) != bool(secured)
        or row["lost_agents"] > min(lost, row["agents"] - escaped)
        or bool(row["lost_agents"]) != bool(lost)
    ):
        raise ValueError("Impossible inventory or score")
    return secured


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
            or r["collided"] > min(r["agents"], r["collisions"])
            or r["seen_exhausted"] > min(r["exhausted"], r["agents"] - r["unseen"])
            or r["escaped"] + r["exhausted"] + r["timeout"] != 3
            or r["unseen"] + r["seen_not_arrived"] + r["arrived_not_escaped"] + r["escaped"] != 3
        ):
            raise ValueError("Impossible episode")
        secured_loot(r)
        totals = groups.setdefault(r["suffix"], dict.fromkeys(COUNTERS, 0))
        for k in COUNTERS:
            totals[k] += r[k]
    return groups


def equal(a, b):
    if canonical_json(a) != canonical_json(b):
        raise ValueError("Recorded comparison mismatch")


def check_model(reference, identity):
    """Only the retrieval policy may differ across the LLM comparison arms."""
    shared = {
        k: v for k, v in identity["settings"].items() if k not in ("policy", "retrieval", "recall")
    }
    signature = canonical_json([identity["model_id"], shared])
    if reference is not None and reference != signature:
        raise ValueError("Inconsistent model or generation settings")
    return signature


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
        if arm == "C" or arm in RETRIEVAL:
            keys.add("instruction")
            equal(request.get("instruction"), INSTRUCTION)
        equal(sorted(request), sorted(keys))
        equal(request["menu"], menu)
        equal(request["parameters"], dict(zip(NAMES, current, strict=True)))
        past = session.history[: step - 1]
        method = RETRIEVAL.get(arm, "recent")
        if arm == "F":
            method = adaptive_method(past)
            equal(h["method"], method)
        examples = recall_examples(past, h["diagnosis"], limit, method)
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
        if arm == "C" or arm in RETRIEVAL:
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
        if arm == "F":
            reward = sum(d["score"] for d in delta.values())
            if step == 1 or decision != "accept":
                reward = 0
            equal(h["reward_total"], reward)
            rounds[-1].update(method=method, reward=reward / len(si_maps.GATE))
            for alternative in METHODS:
                cases = recall_examples(past, h["diagnosis"], limit, alternative)
                rounds[-1][alternative] = json.dumps([case["step"] for case in cases])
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


def method_summary(rows):
    for seed in si_maps.SEEDS:
        for method in METHODS:
            selected = [r for r in rows if r["seed"] == seed and r.get("method") == method]
            total = sum(r["reward"] for r in selected)
            yield dict(
                seed=seed,
                method=method,
                uses=len(selected),
                accepted=sum(r["decision"] == "accept" for r in selected),
                reward_sum=total,
                mean_reward=total / len(selected) if selected else "",
            )


def report(root, control=None, *, adaptive=False):
    if adaptive and control is None:
        raise ValueError("SI-04 control required")
    arms = ("A", "B", "C") if control is None else ("C", "D", "E")
    if adaptive:
        arms = ("E", "F")
    baseline = json.loads((root / "baseline.json").read_text())
    games = [json.loads(line) for line in (root / "baseline.jsonl").read_text().splitlines()]
    equal(aggregate(games, si_maps.GATE), baseline)
    rows, summaries = [], []
    if control is not None:
        equal(json.loads((control / "baseline.json").read_text()), baseline)
    reference = None
    for arm in arms:
        for seed in si_maps.SEEDS:
            source = control if control is not None and arm == arms[0] else root
            folder = source / f"{arm}-{seed}"
            rr, ss = verify_session(folder, arm, seed, baseline)
            if arm not in ("A", "B"):
                data = json.loads((folder / "checkpoint.json").read_text())["data"]
                reference = check_model(reference, data["identity"])
            if control is not None:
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
    outputs = {"rounds.csv": rows, "summary.csv": summaries}
    if adaptive:
        outputs["methods.csv"] = list(method_summary(rows))
    for filename, data in outputs.items():
        with (root / filename).open("w") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=list(dict.fromkeys(k for row in data for k in row)),
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(data)
    return summaries


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--control", type=Path, help="SI-03 directory for a C/D/E comparison")
    group.add_argument(
        "--adaptive-control", type=Path, help="SI-04 directory for an E/F comparison"
    )
    args = parser.parse_args()
    print(
        json.dumps(
            report(
                args.root,
                args.control or args.adaptive_control,
                adaptive=args.adaptive_control is not None,
            ),
            indent=2,
        )
    )

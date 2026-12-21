"""Build the portable SI-07 demo from published experiment records."""

import argparse
import csv
import json
from pathlib import Path

from mas_sandbox.rl.evolution import DEFAULT
from mas_sandbox.rl.improvement import options

DOCS = Path("docs/experiments")
OUTPUT = Path("docs/demo/si07-data.js")
NUMBERS = (
    "seed",
    "step",
    "version",
    "score_delta",
    "escape_delta",
    "elapsed_ms",
    "inputs",
    "outputs",
)
SOURCES = (("22", "ABC"), ("23", "DE"), ("24", "F"))


def read_csv(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def reconstruct(records, frozen):
    result = []
    finals = {(r["arm"], r["train_seed"]): r["genes"] for r in frozen["strategies"]}
    for arm in "ABCDEF":
        for seed in (11, 22, 33):
            group = sorted(
                (r for r in records if r["arm"] == arm and int(r["seed"]) == seed),
                key=lambda r: int(r["step"]),
            )
            if len(group) != 10:
                raise ValueError("Expected ten recorded opportunities")
            current, version, seen = DEFAULT, 0, {DEFAULT}
            for step, raw in enumerate(group, 1):
                row = {k: int(raw[k]) if raw[k] else None for k in NUMBERS}
                row.update(
                    arm=arm,
                    decision=raw["decision"],
                    choice=raw["choice"],
                    recall=json.loads(raw.get("recall") or "[]"),
                    method=raw.get("method", "") if arm == "F" else "",
                )
                if row["step"] != step or any(not 1 <= n < step for n in row["recall"]):
                    raise ValueError("Invalid step or recalled experience")
                parent = current
                candidate = options(current, seen).get(row["choice"])
                decision = row["decision"]
                if decision not in (
                    "accept",
                    "error",
                    "tie",
                    "lower_score",
                    "terrain_drop",
                    "fewer_escapes",
                ):
                    raise ValueError("Unknown decision")
                if (candidate is None) != (decision == "error"):
                    raise ValueError("Illegal candidate")
                if decision == "accept":
                    if row["score_delta"] <= 0 or row["escape_delta"] < 0:
                        raise ValueError("Invalid acceptance")
                    current, version = candidate, version + 1
                if row["version"] != version:
                    raise ValueError("Invalid strategy version")
                if candidate is not None:
                    seen.add(candidate)
                row.update(
                    parent=list(parent),
                    candidate=list(candidate) if candidate else None,
                    active=list(current),
                )
                result.append(row)
            if list(current) != finals[(arm, seed)]:
                raise ValueError("Final strategy differs from frozen result")
    return result


def build(docs=DOCS):
    records = []
    for number, arms in SOURCES:
        records.extend(r for r in read_csv(docs / f"{number}-rounds.csv") if r["arm"] in arms)
    frozen = json.loads((docs / "25-frozen.json").read_text())
    metrics = [
        {k: v if k in ("arm", "terrain") else float(v) for k, v in r.items()}
        for r in read_csv(docs / "25-metrics.csv")
    ]
    paired = []
    for raw in read_csv(docs / "25-paired.csv"):
        row = {
            k: v if k == "pair" else float(v) for k, v in raw.items() if k != "supports_adaptation"
        }
        row["supports_adaptation"] = (
            None if not raw["supports_adaptation"] else raw["supports_adaptation"] == "True"
        )
        paired.append(row)
    return dict(rounds=reconstruct(records, frozen), metrics=metrics, paired=paired)


def render(data):
    return "window.SI07 = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    content = render(build())
    if args.check:
        if OUTPUT.read_text() != content:
            raise ValueError("Demo data differs from published records")
    else:
        OUTPUT.write_text(content)

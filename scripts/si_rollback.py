"""Replay F-11 promotion decisions and rehearse restoring v2 in isolated memory."""

import csv
import json
from copy import deepcopy
from pathlib import Path

from si_session import gate, measure

from mas_sandbox.rl.evolution import DEFAULT
from mas_sandbox.rl.improvement import options
from mas_sandbox.rl.si_maps import GATE


def rehearse(rows, evaluate=measure):
    active = DEFAULT
    seen = {active}
    baseline, _ = evaluate(active, GATE)
    snapshots = [(active, baseline)]
    verified = []
    if len(rows) != 10:
        raise ValueError("Expected ten F-11 rounds")
    for step, row in enumerate(rows, 1):
        if (row["arm"], row["seed"], row["step"]) != ("F", "11", str(step)):
            raise ValueError("Unexpected round")
        candidate = options(active, seen)[row["choice"]]
        before = snapshots[-1][1]
        after, _ = evaluate(candidate, GATE)
        decision, delta = gate(before, after)
        actual = dict(
            decision=decision,
            score_delta=str(sum(d["score"] for d in delta.values())),
            escape_delta=str(sum(d["escaped"] for d in delta.values())),
        )
        if any(row[k] != v for k, v in actual.items()):
            raise ValueError("Recorded decision mismatch")
        seen.add(candidate)
        if decision == "accept":
            active = candidate
            snapshots.append((active, after))
        if row["version"] != str(len(snapshots) - 1):
            raise ValueError("Recorded version mismatch")
        verified.append(dict(step=step, version=len(snapshots) - 1, **actual))
    if len(snapshots) != 4:
        raise ValueError("Expected versions zero through three")
    original = deepcopy(snapshots)
    restored = deepcopy(snapshots[2])
    replay, _ = evaluate(restored[0], GATE)
    if replay != restored[1] or snapshots != original or active != snapshots[3][0]:
        raise ValueError("Rollback verification failed")
    return dict(
        scope="isolated rehearsal on promotion gate",
        verified_rounds=verified,
        versions=[
            dict(version=i, genes=genes, score=sum(r["score"] for r in stats.values()))
            for i, (genes, stats) in enumerate(snapshots)
        ],
        restored_version=2,
        restored_genes=restored[0],
        restored_score=sum(r["score"] for r in replay.values()),
        original_version=3,
        original_genes=active,
        original_unchanged=True,
    )


def main():
    with Path("docs/experiments/24-rounds.csv").open() as f:
        rows = [r for r in csv.DictReader(f) if (r["arm"], r["seed"]) == ("F", "11")]
    print(json.dumps(rehearse(rows), indent=2))


if __name__ == "__main__":
    main()

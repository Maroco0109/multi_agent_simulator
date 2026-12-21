"""Report final tiny results, aggregating seeds before bootstrap over maps."""

import csv
from collections import defaultdict
from pathlib import Path

from final_tiny import CANDIDATES, CONTROLS, SEEDS, TRIALS

from mas_sandbox.rl.paired import summarize


def report(records):
    groups = defaultdict(list)
    scores = {}
    expected = {(s, m, t) for s in SEEDS for m in range(100) for t in TRIALS}
    repeats = len(SEEDS) * len(TRIALS)
    for row in records:
        groups[row["policy"]].append(row)
    if groups.keys() != {*CANDIDATES, *CONTROLS}:
        raise ValueError("Unexpected final policies")
    for name, rows in groups.items():
        remaining = expected.copy()
        wins = [0] * 100
        for r in rows:
            key = int(r["seed"]), int(r["map"]), int(r["trial"])
            if key not in remaining:
                raise ValueError("Unexpected or duplicated final episode")
            remaining.remove(key)
            success, exhausted, timeout = int(r["success"]), int(r["exhausted"]), int(r["timeout"])
            if name != "Greedy":
                decisions = int(r["decisions"])
                if not (
                    decisions == int(r["ticks"]) > 0
                    and 0 <= int(r["unknown_states"]) <= int(r["unknown_actions"]) <= decisions
                ):
                    raise ValueError(f"Invalid tiny decision counts: {r}")
            if (
                min(success, exhausted, timeout) < 0
                or success + exhausted + timeout != 1
                or bool(r["efficiency"]) != bool(success)
                or (success and not 0 < float(r["efficiency"]) <= 1)
            ):
                raise ValueError(f"Invalid tiny result: {r}")
            wins[key[1]] += success
        if remaining:
            raise ValueError("Incomplete final panel")
        scores[name] = wins
    print(
        "| 정책 | 성공 % | Greedy 대비 %p [95% 구간]"
        " | 성공 경로 효율 % | 미등록 상태 % | 미등록 행동 % |"
    )
    print("|---|---:|---:|---:|---:|---:|")
    for name, rows in groups.items():
        result = summarize(scores["Greedy"], scores[name], repeats)
        success = 100 * sum(scores[name]) / len(rows)
        eff = [float(r["efficiency"]) for r in rows if r["efficiency"]]

        efficiency = f"{100 * sum(eff) / len(eff):.2f}" if eff else "—"

        def rate(k, rows=rows, name=name):
            if name == "Greedy":
                return "—"
            value = 100 * sum(int(r[k]) for r in rows) / sum(int(r["decisions"]) for r in rows)
            return f"{value:.2f}"

        lo, hi = result["ci95"]
        print(
            f"| {name} | {success:.2f} | {result['delta'] * 100:.2f}"
            f" [{lo * 100:.2f}, {hi * 100:.2f}]"
            f" | {efficiency}"
            f" | {rate('unknown_states')} | {rate('unknown_actions')} |"
        )


if __name__ == "__main__":
    with Path("docs/experiments/19-tiny.csv").open() as f:
        report(csv.DictReader(f))

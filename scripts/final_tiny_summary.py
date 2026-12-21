"""Report final tiny results, aggregating seeds before bootstrap over maps."""

import csv
from collections import defaultdict
from pathlib import Path

from mas_sandbox.rl.paired import summarize


def main():
    groups = defaultdict(list)
    with Path("docs/experiments/19-tiny.csv").open() as f:
        for row in csv.DictReader(f):
            groups[row["policy"]].append(row)
    if set(groups) != {
        "A",
        "B",
        "C",
        "D",
        "staged",
        "mixed",
        "discovery",
        "visit",
        "Greedy",
        "untrained",
    }:
        raise ValueError("Unexpected final policies")
    scores = {}
    for name, rows in groups.items():
        pairs = {(r["seed"], r["map"], r["trial"]) for r in rows}
        expected = {
            (str(s), str(m), str(t))
            for s in (11, 22, 33, 44, 55)
            for m in range(100)
            for t in range(3000, 3005)
        }
        if pairs != expected or len(rows) != len(expected):
            raise ValueError("Incomplete or duplicated final panel")
        scores[name] = [
            sum(int(r["success"]) for r in rows if int(r["map"]) == m) for m in range(100)
        ]
    print(
        "| 정책 | 성공 % | Greedy 대비 %p [95% 구간]"
        " | 성공 경로 효율 % | 미등록 상태 % | 미등록 행동 % |"
    )
    print("|---|---:|---:|---:|---:|---:|")
    for name, rows in groups.items():
        result = summarize(scores["Greedy"], scores[name], 25)
        success = sum(int(r["success"]) for r in rows) / 25
        eff = [float(r["efficiency"]) for r in rows if r["efficiency"]]

        def rate(k, rows=rows, name=name):
            if name == "Greedy":
                return "—"
            value = 100 * sum(int(r[k]) for r in rows) / sum(int(r["decisions"]) for r in rows)
            return f"{value:.2f}"

        lo, hi = result["ci95"]
        print(
            f"| {name} | {success:.2f} | {result['delta'] * 100:.2f}"
            f" [{lo * 100:.2f}, {hi * 100:.2f}]"
            f" | {100 * sum(eff) / len(eff):.2f}"
            f" | {rate('unknown_states')} | {rate('unknown_actions')} |"
        )


if __name__ == "__main__":
    main()

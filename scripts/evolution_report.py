"""Write per-run scores, generation curves and paired validation contrasts."""

import argparse
import csv
import json
import statistics
from pathlib import Path

from e01b_metrics import paired

from mas_sandbox.rl.evolution import METHODS, NAMES


def report(root: Path) -> None:
    search = json.loads((root / "search.json").read_text())
    valid = json.loads((root / "validation.json").read_text())
    history = search["history"]
    train = {
        tuple(r["genes"]): r["result"][0] / len(search["spec"]["train"])
        for r in search["evaluations"]
    }
    n = len(search["spec"]["valid"])
    base_score, base_esc = valid["FM"]["total"][:2]
    with (root / "scores.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["run", *NAMES, "train_mean", "validation_mean", "escape_rate", "accepted"])
        for name, r in valid.items():
            score, esc = r["total"][:2]
            if len(r["rows"]) != n or list(map(sum, zip(*r["rows"], strict=True))) != r["total"]:
                raise ValueError(f"invalid totals for {name}")
            writer.writerow(
                [
                    name,
                    *r["genes"],
                    train[tuple(r["genes"])],
                    score / n,
                    esc / (3 * n),
                    score > base_score and esc >= base_esc if name != "FM" else "",
                ]
            )
    with (root / "generations.csv").open("w", newline="") as file:
        keys = ("seed", "method", "generation", "best", "median", "incumbent", "stale")
        writer2 = csv.DictWriter(file, fieldnames=keys, extrasaction="ignore")
        writer2.writeheader()
        writer2.writerows(history)
    # Each world counts once after averaging the independent search runs.
    scores = {}
    for method in ("FM", *METHODS):
        runs = [
            r["rows"] for key, r in valid.items() if key == method or key.endswith("-" + method)
        ]
        scores[method] = {
            seed: statistics.fmean(rows[i][0] for rows in runs)
            for i, (_, seed) in enumerate(search["spec"]["valid"])
        }
    contrasts = {
        f"{b}-{a}": paired(scores[a], scores[b])
        for a, b in [("FM", m) for m in METHODS]
        + [("random", "evolution"), ("failure", "evolution")]
    }
    (root / "paired.json").write_text(json.dumps(contrasts, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    report(parser.parse_args().directory)

"""SI-06: freeze verified development outcomes before playing any held-out games."""

import argparse
import csv
import json
import time
from pathlib import Path
from statistics import mean

from si_compare import aggregate, equal, verify_session
from si_session import measure

from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.rl import si_maps
from mas_sandbox.rl.evolution import DEFAULT, config
from mas_sandbox.rl.paired import summarize

SOURCES = (("03", "ABC"), ("04", "DE"), ("05", "F"))
DOCS = Path("docs/experiments")
PAIRS = (("F", "E"), ("E", "D"), ("D", "C"), ("F", "A"), ("F", "B"), ("F", "FM"))


def write_csv(path, rows):
    with path.open("x") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def freeze(runs):
    manifest = si_maps.manifest()
    with (DOCS / "20-maps.csv").open() as f:
        recorded = [dict(r, seed=int(r["seed"])) for r in csv.DictReader(f)]
    equal(manifest, recorded)
    strategies = [dict(arm="FM", train_seed=None, genes=list(DEFAULT))]
    rounds = []
    reference = None
    for stage, arms in SOURCES:
        root = runs / f"si-{stage}"
        baseline = json.loads((root / "baseline.json").read_text())
        with (root / "baseline.jsonl").open() as f:
            equal(aggregate([json.loads(line) for line in f], si_maps.GATE), baseline)
        if reference is None:
            reference = baseline
        equal(reference, baseline)
        with (DOCS / f"{int(stage) + 19}-summary.csv").open() as f:
            published = list(csv.DictReader(f))
        for arm in arms:
            for seed in si_maps.SEEDS:
                folder = root / f"{arm}-{seed}"
                history, summary = verify_session(folder, arm, seed, baseline)
                match = [r for r in published if r["arm"] == arm and r["seed"] == str(seed)]
                equal(match, [{k: str(v) for k, v in summary.items()}])
                strategies.append(
                    dict(
                        arm=arm,
                        train_seed=seed,
                        genes=json.loads(summary["strategy"]),
                        checkpoint=json.loads((folder / "checkpoint.json").read_text())["digest"],
                    )
                )
                rounds.extend(history)
    return dict(
        strategies=strategies,
        panel=sha256_hex(canonical_json(manifest)),
        cases=[list(c) for c in si_maps.FINAL],
        pairs=[list(p) for p in PAIRS],
        bootstrap=dict(draws=5000, seed=42),
    ), rounds


def play(frozen):
    rows = []
    for item in frozen["strategies"]:
        _, games = measure(tuple(item["genes"]), si_maps.FINAL)
        aggregate(games, si_maps.FINAL)
        for game in games:
            weights = config(game["suffix"]).score
            secured, remainder = divmod(
                game["score"] - weights.extraction * game["escaped"], weights.loot
            )
            if remainder or secured < 0:
                raise ValueError("Invalid secured loot")
            rows.append(
                dict(arm=item["arm"], train_seed=item["train_seed"], **game, secured=secured)
            )
    return rows


def aligned(rows):
    """Sum the three training seeds per case before resampling matched cases."""
    indexed = {}
    for row in rows:
        key = (row["arm"], row["train_seed"], row["suffix"], row["seed"])
        if key in indexed:
            raise ValueError("Duplicate result")
        indexed[key] = row
    result = {}
    for arm in ("FM", *"ABCDEF"):
        seeds = (None,) if arm == "FM" else si_maps.SEEDS
        panel = []
        for suffix, seed in si_maps.FINAL:
            group = []
            for train in seeds:
                key = (arm, train, suffix, seed)
                if key not in indexed:
                    raise ValueError("Missing result")
                group.append(indexed.pop(key))
            multiplier = len(si_maps.SEEDS) // len(group)
            panel.append({k: multiplier * sum(r[k] for r in group) for k in ("score", "escaped")})
        result[arm] = panel
    if indexed:
        raise ValueError("Unexpected result")
    return result


def comparisons(rows):
    panel = aligned(rows)
    scale = len(si_maps.SEEDS)
    for a, b in PAIRS:
        scores = summarize([r["score"] for r in panel[b]], [r["score"] for r in panel[a]], scale)
        lo, hi = scores["ci95"]
        escapes = sum(x["escaped"] - y["escaped"] for x, y in zip(panel[a], panel[b], strict=True))
        yield dict(
            pair=f"{a}-{b}",
            delta=scores["delta"],
            low=lo,
            high=hi,
            wins=scores["wins"],
            ties=scores["ties"],
            losses=scores["losses"],
            escape_delta=escapes / (3 * scale * len(si_maps.FINAL)),
            supports_adaptation=(lo > 0 and escapes >= 0) if (a, b) == ("F", "E") else "",
        )


def metrics(rows):
    for arm in ("FM", *"ABCDEF"):
        games = [r for r in rows if r["arm"] == arm]
        for terrain in (None, *dict.fromkeys(s for s, _ in si_maps.FINAL)):
            group = [r for r in games if terrain is None or r["suffix"] == terrain]
            yield dict(
                arm=arm,
                terrain="all" if terrain is None else terrain or "base",
                games=len(group),
                score=mean(r["score"] for r in group),
                escape_rate=sum(r["escaped"] for r in group) / (3 * len(group)),
                secured=mean(r["secured"] for r in group),
                lost=mean(r["lost"] for r in group),
            )


def proposals(rounds):
    for arm in "ABCDEF":
        group = [r for r in rounds if r["arm"] == arm]
        n = len(group)
        times = [r["elapsed_ms"] for r in group if r["elapsed_ms"] != ""]
        yield dict(
            arm=arm,
            proposals=n,
            acceptance_rate=sum(r["decision"] == "accept" for r in group) / n,
            regression_rate=sum(
                r["decision"] in ("lower_score", "terrain_drop", "fewer_escapes") for r in group
            )
            / n,
            error_rate=sum(r["decision"] == "error" for r in group) / n,
            model_ms=mean(times) if times else "",
        )


def load_games(path, frozen):
    with path.open() as f:
        rows = [
            {k: v if k in ("arm", "suffix") else int(v) if v else None for k, v in row.items()}
            for row in csv.DictReader(f)
        ]
    known = {}
    for item in frozen["strategies"]:
        games = [
            r for r in rows if (r["arm"], r["train_seed"]) == (item["arm"], item["train_seed"])
        ]
        aggregate(games, si_maps.FINAL)
        for row in games:
            weights = config(row["suffix"]).score
            if (
                row["secured"] < 0
                or row["score"]
                != weights.extraction * row["escaped"] + weights.loot * row["secured"]
            ):
                raise ValueError("Inconsistent loot")
        outcomes = [{k: v for k, v in r.items() if k not in ("arm", "train_seed")} for r in games]
        equal(known.setdefault(tuple(item["genes"]), outcomes), outcomes)
    return rows


def run(out, report_only=False):
    frozen, rounds = freeze(out.parent)
    lock = out / "frozen.json"
    if not report_only:
        out.mkdir(parents=True, exist_ok=False)
        lock.write_text(json.dumps(frozen, indent=2) + "\n")
        start = time.monotonic()
        rows = play(json.loads(lock.read_text()))
        print(len(rows), "games in", time.monotonic() - start, "seconds", flush=True)
        write_csv(out / "games.csv", rows)
    equal(json.loads(lock.read_text()), frozen)
    games = load_games(out / "games.csv", frozen)
    for name, data in (
        ("paired", comparisons(games)),
        ("metrics", metrics(games)),
        ("proposals", proposals(rounds)),
    ):
        path = out / f"{name}.csv"
        results = list(data)
        if report_only and path.exists():
            with path.open() as f:
                equal(list(csv.DictReader(f)), [{k: str(v) for k, v in r.items()} for r in results])
        else:
            write_csv(path, results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()
    run(args.out, args.report_only)

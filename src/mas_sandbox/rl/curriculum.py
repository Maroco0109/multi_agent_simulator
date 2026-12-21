"""RL-06: compare promotion-based and mixed schedules at equal training ticks."""

import argparse
import csv
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from time import perf_counter

from mas_sandbox.core.rng import DeterministicRng, derive_seed
from mas_sandbox.rl.curriculum_maps import Stage, build_maps
from mas_sandbox.rl.generalization import measure
from mas_sandbox.rl.paired import summarize
from mas_sandbox.rl.qlearning import Bonus, QLearner, episode
from mas_sandbox.rl.relative_study import SEEDS, TRIALS

LIMIT = 75000
INTERVAL = 5000


@dataclass
class Progress:
    ticks: int = 0
    level: int = 1
    streak: int = 0
    spent: list[int] = field(default_factory=lambda: [0] * 5)

    def check(self, wins: int, trials: int) -> bool:
        self.streak = self.streak + 1 if wins * 100 >= 85 * trials else 0
        if self.streak < 2:
            return False
        self.level += 1
        self.streak = 0
        return True


def advance(
    model: QLearner,
    state: Progress,
    stages: tuple[Stage, ...],
    mixed: bool,
    until: int,
    limit: int,
    *,
    bonus: Bonus = Bonus.BASE,
) -> None:
    while state.ticks < until:
        rng = DeterministicRng(derive_seed(model.seed, "curriculum", model.episodes))
        index = rng.randbelow(len(stages)) if mixed else min(state.level, len(stages)) - 1
        cfg = rng.choice(stages[index].training)
        row = episode(
            cfg,
            model,
            100000 + model.episodes,
            training=True,
            training_budget=(state.ticks, limit),
            bonus=bonus,
        )
        ticks = int(row["ticks"])
        state.ticks += ticks
        state.spent[index] += ticks
        model.episodes += 1


def contract(stages: tuple[Stage, ...], seed: int, arm: str) -> str:
    maps = [
        [[m.map_sha256 for m in group] for group in (s.training, s.gate, s.audit)] for s in stages
    ]
    return hashlib.sha256(
        json.dumps(
            [
                maps,
                stages[0].training[0].to_dict(),
                seed,
                arm,
                LIMIT,
                INTERVAL,
                "relative-v4-tiny-v2-15ticks-v1",
            ],
            sort_keys=True,
        ).encode()
    ).hexdigest()


def save(path: Path, model: QLearner, state: Progress, signature: str) -> None:
    model.scenario = json.dumps([signature, asdict(state)], sort_keys=True)
    model.save(path)


def restore(path: Path, signature: str) -> tuple[QLearner, Progress]:
    model = QLearner.load(path)
    if not model.scenario or model.version != 4:
        raise ValueError("Invalid curriculum checkpoint")
    saved, data = json.loads(model.scenario)
    if saved != signature:
        raise ValueError("Curriculum configuration mismatch")
    state = Progress(**data)
    if sum(state.spent) != state.ticks or not 0 <= state.ticks <= LIMIT:
        raise ValueError("Invalid curriculum progress")
    return model, state


def run(job: tuple[Path, int, str, tuple[Stage, ...]]) -> None:
    out, seed, arm, stages = job
    mixed = arm == "mixed"
    model = QLearner(seed=seed, version=4)
    state = Progress()
    signature = contract(stages, seed, arm)
    checkpoint = out / f"{arm}-{seed}.json"
    elapsed = 0.0
    with (out / f"{arm}-{seed}.csv").open("x") as f:
        writer = csv.writer(f, lineterminator="\n")
        for boundary in range(INTERVAL, LIMIT + 1, INTERVAL):
            start = perf_counter()
            advance(model, state, stages, mixed, boundary, LIMIT)
            elapsed += perf_counter() - start
            active = 0 if mixed else min(state.level, len(stages))
            for group in ("gate", "audit") if boundary == LIMIT else ("gate",):
                for i, stage in enumerate(stages, 1):
                    maps = stage.gate if group == "gate" else stage.audit
                    outcomes = [measure(model, cfg, False) for cfg in maps]
                    wins = sum(x[0] for x in outcomes)
                    trials = len(maps) * len(TRIALS)
                    passed = (
                        group == "gate"
                        and i == active
                        and state.level == active
                        and state.check(wins, trials)
                    )
                    writer.writerow(
                        [
                            arm,
                            seed,
                            boundary,
                            state.ticks,
                            model.episodes,
                            active,
                            group,
                            i,
                            state.spent[i - 1],
                            trials,
                            wins,
                            int(passed),
                        ]
                    )
            save(checkpoint, model, state, signature)
            model, state = restore(checkpoint, signature)
    print(arm, seed, state.level, state.spent, round(elapsed, 2), flush=True)


def audit_saved(out: Path, stages: tuple[Stage, ...]) -> None:
    """Recheck final outcomes and compare arms by paired map, not individual episodes."""
    with (out / "results.csv").open() as f:
        expected = {
            (r["arm"], int(r["seed"]), int(r["level"])): int(r["wins"])
            for r in csv.DictReader(f)
            if r["group"] == "audit"
        }
    totals: dict[str, list[int]] = {}
    with (out / "audit.csv").open("x") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["arm", "seed", "level", "map", "sha256", "trials", "wins"])
        for arm in ("staged", "mixed"):
            by_map = [0] * sum(len(stage.audit) for stage in stages)
            for seed in SEEDS:
                model, state = restore(out / f"{arm}-{seed}.json", contract(stages, seed, arm))
                if state.ticks != LIMIT or model.seed != seed:
                    raise ValueError("Unexpected final checkpoint")
                index = 0
                for level, stage in enumerate(stages, 1):
                    hits = 0
                    for j, cfg in enumerate(stage.audit):
                        wins, _, _ = measure(model, cfg, False)
                        writer.writerow([arm, seed, level, j, cfg.map_sha256, len(TRIALS), wins])
                        by_map[index] += wins
                        index += 1
                        hits += wins
                    if hits != expected[arm, seed, level]:
                        raise ValueError("Checkpoint evaluation mismatch")
            totals[arm] = by_map
    print(
        "staged minus mixed", summarize(totals["mixed"], totals["staged"], len(SEEDS) * len(TRIALS))
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    stages = build_maps()
    args.out.mkdir(parents=True, exist_ok=False)
    jobs = [(args.out, s, arm, stages) for s in SEEDS for arm in ("staged", "mixed")]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(run, jobs))
    with (args.out / "results.csv").open("x") as f:
        f.write("arm,seed,boundary,ticks,episodes,active,group,level,spent,trials,wins,passed\n")
        for out, seed, arm, _ in jobs:
            f.write((out / f"{arm}-{seed}.csv").read_text())
    audit_saved(args.out, stages)


if __name__ == "__main__":
    main()

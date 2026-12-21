"""RL-05: paired Q-table study on fixed and varied training layouts."""

import argparse
import csv
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter

from mas_sandbox.core.rng import DeterministicRng, derive_seed
from mas_sandbox.rl.qlearning import ENCODINGS, QLearner, episode, train
from mas_sandbox.rl.relative_study import SEEDS, STAGES, TRIALS
from mas_sandbox.rl.splits import Split, generate
from mas_sandbox.rl.transfer import TINY, Probe, layout
from mas_sandbox.scenarios.config import ScenarioConfig, load_scenario_config


def train_varied(config: ScenarioConfig, split: Split, model: QLearner, count: int) -> int:
    """One seeded permutation per epoch. The saved episode count determines the cursor."""
    contract = json.dumps(
        {
            "split": split.digest(),
            "rules": config.to_dict(),
            "seed": model.seed,
            "encoding": ENCODINGS[model.version],
            "reward": "tiny-v2",
            "order": "shuffle-v1",
        },
        sort_keys=True,
    )
    if model.scenario is not None and model.scenario != contract:
        raise ValueError("training split or configuration mismatch")
    model.scenario = contract
    maps = [layout(config, *entry.cells) for entry in split.train]
    if any(cfg.map_sha256 != entry.digest for cfg, entry in zip(maps, split.train, strict=True)):
        raise ValueError("map digest mismatch")
    ticks = 0
    order: list[ScenarioConfig] = []
    for _ in range(count):
        epoch, index = divmod(model.episodes, len(maps))
        if not order or index == 0:
            rng = DeterministicRng(derive_seed(model.seed, "training-order", epoch))
            order = rng.shuffle(maps)
        ticks += int(episode(order[index], model, 100_000 + model.episodes, training=True)["ticks"])
        model.episodes += 1
    return ticks


def measure(model: QLearner, cfg: ScenarioConfig, greedy: bool) -> tuple[int, int, int | None]:
    successes = duration = arrivals = 0
    for trial in TRIALS:
        probe = Probe(seed=model.seed, version=model.version, table=model.table)
        row = episode(cfg, probe, trial, greedy=greedy)
        successes += int(row["extracted"])
        duration += int(row["ticks"])
        arrivals += probe.arrived
    return successes, duration, None if greedy else arrivals


def run(job: tuple[Path, Split, int, str]) -> None:
    out, split, seed, arm = job
    cfg = load_scenario_config(TINY)
    model = QLearner(seed=seed, version=4 if arm in ("C", "D") else 2)
    varied = arm in ("B", "D")
    greedy = arm == "Greedy"
    validation = [layout(cfg, *e.cells) for e in split.validation]
    training = [layout(cfg, *e.cells) for e in split.train] if varied else [cfg]
    ticks = 0
    seconds = 0.0
    with (out / f"{arm}-{seed}.csv").open("x") as f:
        writer = csv.writer(f, lineterminator="\n")
        for stage in (0,) if greedy else STAGES:
            count = stage - model.episodes
            start = perf_counter()
            ticks += train_varied(cfg, split, model, count) if varied else train(cfg, model, count)
            seconds += perf_counter() - start
            for group, maps in (("validation", validation), ("train", training)):
                if group == "train" and stage != STAGES[-1]:
                    continue
                for i, m in enumerate(maps):
                    writer.writerow(
                        [
                            arm,
                            seed,
                            stage,
                            ticks,
                            len(model.table),
                            group,
                            i,
                            len(TRIALS),
                            *measure(model, m, greedy),
                        ]
                    )
    if not greedy:
        model.save(out / f"{arm}-{seed}.json")
        print(arm, seed, ticks, round(seconds, 2), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    split = generate(load_scenario_config(TINY))
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    with (out / "maps.csv").open("x") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["seed", "group", "index", "start", "exit", "wall", "moves", "sha256"])
        for group, entries in (
            ("train", split.train),
            ("validation", split.validation),
            ("final", split.final),
        ):
            for i, entry in enumerate(entries):
                writer.writerow([split.seed, group, i, *entry.cells, entry.moves, entry.digest])
    print(split.digest(), flush=True)
    jobs = [(out, split, s, a) for s in SEEDS for a in ("A", "B", "C", "D", "Greedy")]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(run, jobs))
    with (out / "results.csv").open("x") as combined:
        combined.write(
            "arm,seed,episodes,train_ticks,states,group,index,trials,success,eval_ticks,arrived\n"
        )
        for _, _, seed, arm in jobs:
            combined.write((out / f"{arm}-{seed}.csv").read_text())


if __name__ == "__main__":
    main()

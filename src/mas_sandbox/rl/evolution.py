"""Equal-budget search over observable frontier policy parameters."""

import argparse
import json
import statistics
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from itertools import product
from pathlib import Path
from typing import NamedTuple

from mas_sandbox.core.actions import Outcome
from mas_sandbox.core.models import AgentStatus
from mas_sandbox.core.rng import DeterministicRng, derive_seed
from mas_sandbox.runner.episode import EpisodeRunner
from mas_sandbox.scenarios.config import ScenarioConfig, load_scenario_config

POLICY = "adaptive_fm"
NAMES = ("low_energy", "return_loot", "critical_energy", "exploration_weight", "contention_weight")
DOMAINS = (
    tuple(range(10, 61, 5)),
    tuple(range(1, 8)),
    tuple(range(5, 46, 5)),
    tuple(range(5)),
    tuple(range(5)),
)
DEFAULT = (30, 3, 20, 0, 0)
METHODS = ("random", "evolution", "failure")
TRAIN = tuple((("", "_open", "_maze", "_bottleneck")[i % 4], 5000 + i) for i in range(10))
VALID = tuple(("_rooms", 3000 + i) for i in range(30))
Genome = tuple[int, ...]


class Result(NamedTuple):
    score: int
    escaped: int
    lost: int
    empty: int
    collisions: int


@cache
def config(suffix: str) -> ScenarioConfig:
    return load_scenario_config(Path(f"configs/resource_race{suffix}.toml"))


def evaluate(job: tuple[Genome, bool]) -> list[Result]:
    genes, validation = job
    return evaluate_cases(genes, VALID if validation else TRAIN)


def evaluate_cases(genes: Genome, cases: tuple[tuple[str, int], ...]) -> list[Result]:
    params = {POLICY: dict(zip(NAMES, genes, strict=True))}
    rows = []
    for suffix, seed in cases:
        runner = EpisodeRunner(config(suffix), seed, [POLICY] * 3, policy_params=params)
        collisions = 0
        while not runner.done:
            frame = runner.step()
            if any(d.fallback for d in frame.decisions):
                raise RuntimeError(f"Policy fallback: {genes}, {seed}")
            collisions += sum(r.outcome is Outcome.COLLISION_LOST for r in frame.result.records)
        assert runner.result is not None
        agents = runner.result.agents
        winners = [a for a in agents if a.status is AgentStatus.EXTRACTED]
        rows.append(
            Result(
                sum(a.score for a in agents),
                len(winners),
                sum(a.inventory for a in agents if a not in winners),
                sum(a.inventory == 0 for a in winners),
                collisions,
            )
        )
    return rows


def total(rows: list[Result]) -> Result:
    return Result(*(sum(col) for col in zip(*rows, strict=True)))


def sample(rng: DeterministicRng) -> Genome:
    return tuple(rng.choice(domain) for domain in DOMAINS)


def child(
    method: str, elite: list[Genome], scores: dict[Genome, Result], rng: DeterministicRng
) -> Genome:
    if method == "random":
        return sample(rng)
    parent = rng.choice(elite)
    if method == "evolution":
        other = rng.choice(elite)
        genes = [rng.choice((x, y)) for x, y in zip(parent, other, strict=True)]
        i = rng.randbelow(len(genes))
        genes[i] = rng.choice([x for x in DOMAINS[i] if x != genes[i]])
        return tuple(genes)
    if method != "failure":
        raise ValueError(method)
    r = scores[parent]
    # Raise supply priority and return sooner after losses. Explore more on missed exits.
    moves = []
    if r.lost:
        moves.extend([(0, 1), (1, -1), (2, 1)])
    if r.empty:
        moves.extend([(1, 1), (2, -1)])
    if r.collisions:
        moves.append((4, 1))
    if r.escaped < 3 * len(TRAIN):
        moves.append((3, 1))
    if not moves:
        return sample(rng)
    genes = list(parent)
    i, direction = rng.choice(moves)
    domain = DOMAINS[i]
    index = domain.index(genes[i]) + direction * (1 + rng.randbelow(2))
    genes[i] = domain[max(0, min(index, len(domain) - 1))]
    return tuple(genes)


def population(
    seed: int, generation: int, method: str, elite: list[Genome], scores: dict[Genome, Result]
) -> list[Genome]:
    rng = DeterministicRng(derive_seed(seed, generation, method if generation else "initial"))
    group = list(elite) if method != "random" else []
    if generation == 0:
        group = [DEFAULT]
    for attempt in range(500):
        candidate = (
            sample(rng) if not generation or attempt >= 100 else child(method, elite, scores, rng)
        )
        if candidate not in group:
            group.append(candidate)
        if len(group) == 20:
            return group
    raise RuntimeError("Could not generate distinct candidates")


def run(out: Path, workers: int, limit: int, resume: bool) -> None:
    out.mkdir(parents=True, exist_ok=True)
    path = out / "search.json"
    spec = {
        "version": 1,
        "policy": POLICY,
        "train": TRAIN,
        "valid": VALID,
        "worlds": {s: [config(s).map_sha256, config(s).to_dict()] for s, _ in TRAIN + VALID},
    }
    spec = json.loads(json.dumps(spec))
    if resume:
        data = json.loads(path.read_text())
        if spec != data["spec"]:
            raise ValueError("incompatible checkpoint")
    else:
        if path.exists():
            raise FileExistsError(path)
        data = {"spec": spec, "history": [], "evaluations": []}
    scores = {tuple(x["genes"]): Result(*x["result"]) for x in data["evaluations"]}
    keys = list(product((11, 22, 33), METHODS))
    elite: dict[tuple[int, str], list[Genome]] = {k: [] for k in keys}
    stale = dict.fromkeys(keys, 0)
    for row in data["history"]:
        key = row["seed"], row["method"]
        elite[key] = [tuple(g) for g in row["elite"]]
        stale[key] = row["stale"]
    first = data.get("completed", 0)
    if limit < first:
        raise ValueError("generation limit below completed generations")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for gen in range(first, limit):
            groups = {
                k: population(k[0], gen, k[1], elite[k], scores)
                for k in keys
                if min(stale[k[0], m] for m in METHODS) < 3
            }
            if not groups:
                break
            pending = sorted({g for group in groups.values() for g in group if g not in scores})
            for g, rows in zip(
                pending, pool.map(evaluate, [(g, False) for g in pending]), strict=True
            ):
                scores[g] = total(rows)
                data["evaluations"].append({"genes": g, "result": scores[g]})
            for k, group in groups.items():
                previous = elite[k]
                ranked = sorted(
                    dict.fromkeys(previous + group), key=lambda g: scores[g][:2], reverse=True
                )
                elite[k] = ranked[:5]
                best = scores[ranked[0]][:2]
                stale[k] = stale[k] + 1 if previous and scores[previous[0]][:2] == best else 0
                data["history"].append(
                    dict(
                        seed=k[0],
                        method=k[1],
                        generation=gen + 1,
                        candidates=group,
                        elite=elite[k],
                        stale=stale[k],
                        best=max(scores[g].score for g in group) / len(TRAIN),
                        median=statistics.median(scores[g].score for g in group) / len(TRAIN),
                        incumbent=best[0] / len(TRAIN),
                    )
                )
            data["completed"] = gen + 1
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data))
            tmp.replace(path)
            print("generation", gen + 1, "distinct", len(scores), flush=True)
        selected = {"FM": DEFAULT, **{f"{s}-{m}": elite[s, m][0] for s, m in keys}}
        unique = list(dict.fromkeys(selected.values()))
        valid = dict(zip(unique, pool.map(evaluate, [(g, True) for g in unique]), strict=True))
        results = {
            k: dict(genes=g, rows=valid[g], total=total(valid[g])) for k, g in selected.items()
        }
        (out / "validation.json").write_text(json.dumps(results, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--generations", type=int, choices=range(1, 21), default=6)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    run(args.out, args.workers, args.generations, args.resume)


if __name__ == "__main__":
    main()

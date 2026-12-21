"""Bounded, offline strategy revision with a separate promotion gate."""

import argparse
import json
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.policies import ollama
from mas_sandbox.rl.evolution import (
    DEFAULT,
    DOMAINS,
    NAMES,
    Genome,
    Result,
    evaluate_cases,
    total,
)

SEEDS = (11, 22, 33)
ROUNDS = 5
GATE = tuple(("_bottleneck", 6100 + i) for i in range(30))
AUDIT = tuple(("_rooms", 6200 + i) for i in range(30))
# Each hypothesis maps to exactly one adjacent value on the ADV-05 grid.
OPTIONS = (
    ("save_supply_for_later", "refuel_earlier"),
    ("bank_loot_sooner", "carry_more_before_exit"),
    ("delay_emergency_exit", "escape_before_exhaustion"),
    ("prefer_near_frontiers", "reveal_more_tiles"),
    ("take_contested_shortcuts", "avoid_rivals"),
)
type Cases = tuple[tuple[str, int], ...]


def training(seed: int) -> Cases:
    return tuple((("", "_open", "_maze")[i % 3], 5000 + seed * 10 + i) for i in range(50))


def options(parent: Genome, seen: set[Genome]) -> dict[str, Genome]:
    result = {}
    for i, domain in enumerate(DOMAINS):
        for label, step in zip(OPTIONS[i], (-1, 1), strict=True):
            index = domain.index(parent[i]) + step
            if 0 <= index < len(domain):
                genes = (*parent[:i], domain[index], *parent[i + 1 :])
                if genes not in seen:
                    result[label] = genes
    return result


def verdict(before: Result, after: Result) -> str:
    if after.score < before.score or after.escaped < before.escaped:
        return "regression"
    return "accept" if after.score > before.score else "tie"


def prompt(
    genes: Genome, summary: Result, history: list[str], menu: dict[str, Genome], *, games: int = 50
) -> str:
    return (
        'Return JSON {"choice":"hypothesis_label"}. Pick one available change to raise '
        f"team score without reducing escapes. {games} games, {games * 3} agents. Escaping scores "
        "20 plus 10 per loot. Lost counts loot on failed agents, empty counts "
        "escapes without loot. Current parameters, totals, prior decisions and "
        "available hypotheses with replacement vectors in the same order: "
        + json.dumps([dict(zip(NAMES, genes, strict=True)), summary._asdict(), history, menu])
    )


def run(out: Path, model: str, workers: int) -> None:
    if model not in ollama.MODELS:
        raise ValueError("unsupported local model")
    out.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    cache: dict[tuple[Genome, Cases], list[Result]] = {}
    frozen: dict[str, Genome] = {"baseline": DEFAULT}
    with ProcessPoolExecutor(max_workers=workers) as pool, (out / "history.jsonl").open("x") as log:

        def measure(g: Genome, cases: Cases) -> list[Result]:
            key = (g, cases)
            if key not in cache:
                chunks = [cases[i : i + 5] for i in range(0, len(cases), 5)]
                batches = pool.map(evaluate_cases, [g] * len(chunks), chunks)
                cache[key] = [r for batch in batches for r in batch]
            return cache[key]

        for seed in SEEDS:
            for method in ("llm", "random"):
                rng = DeterministicRng(seed)
                current: Genome = DEFAULT
                seen: set[Genome] = {current}
                history: list[str] = []
                version = 0
                for step in range(1, ROUNDS + 1):
                    summary = total(measure(current, training(seed)))
                    before = total(measure(current, GATE))
                    menu = options(current, seen)
                    request = prompt(current, summary, history, menu)
                    record: dict[str, object] = dict(
                        seed=seed,
                        method=method,
                        step=step,
                        version=version,
                        parent=current,
                        summary=summary._asdict(),
                        before=before._asdict(),
                        model=model if method == "llm" else None,
                        prompt=request,
                    )
                    if method == "llm":
                        started = time.monotonic()
                        try:
                            label, inputs, outputs = ollama.generate(
                                model, request, tuple(menu), 30, 48
                            )
                            record.update(inputs=inputs, outputs=outputs)
                            if label not in menu:
                                raise ollama.ModelError("INVALID_CHOICE")
                        except ollama.ModelError as error:
                            record.update(
                                decision="error",
                                error=error.code,
                                active=current,
                                seconds=time.monotonic() - started,
                            )
                            print(json.dumps(record), file=log, flush=True)
                            continue
                        record["seconds"] = time.monotonic() - started
                    else:
                        label = rng.choice(tuple(menu))
                    candidate = menu[label]
                    seen.add(candidate)
                    after = total(measure(candidate, GATE))
                    decision = verdict(before, after)
                    if decision == "accept":
                        version += 1
                        current = candidate
                    history.append(f"{label}: {decision}")
                    record.update(
                        choice=label,
                        candidate=candidate,
                        after=after._asdict(),
                        decision=decision,
                        active=current,
                    )
                    print(json.dumps(record), file=log, flush=True)
                frozen[f"{method}-{seed}"] = current
        (out / "frozen.json").write_text(json.dumps(frozen, indent=2))
        audit = {k: [r._asdict() for r in measure(g, AUDIT)] for k, g in frozen.items()}
        (out / "audit.json").write_text(
            json.dumps(
                dict(
                    cases=AUDIT,
                    rows=audit,
                    episodes=sum(map(len, cache.values())),
                    seconds=time.monotonic() - start,
                ),
                indent=2,
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--model", choices=ollama.MODELS, required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    run(args.out, args.model, args.workers)

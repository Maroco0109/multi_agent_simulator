"""SI-03/04/05: frozen FM and six bounded proposal methods, on development/gate only."""

import argparse
import json
import time
from functools import cache
from pathlib import Path

from si_pilot import cli, guard, resources
from si_session import FAILURES, Session, atomic_write, contract, measure

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.policies import ollama
from mas_sandbox.rl import si_maps
from mas_sandbox.rl.evolution import DEFAULT

MODEL = "exaone3.5:7.8b"
INSTRUCTION = (
    'Return JSON {"choice":"one menu key"}. Pick one change to raise total team score '
    "without reducing escapes or losing over 10 mean points on any terrain. "
    "Each escape scores 20 plus 10 per secured loot. Summary covers 50 games, 150 agents. "
    "Each menu vector is [low_energy,return_loot,critical_energy,exploration_weight,"
    "contention_weight]. Lost counts loot on failed agents. Empty counts empty escapes."
)
PRIORITIES = (
    "reveal_more_tiles",
    "escape_before_exhaustion",
    "bank_loot_sooner",
    "carry_more_before_exit",
    "avoid_rivals",
)


def random_choice(step, prompt, menu, seed):
    return {"choice": DeterministicRng(seed).choice(menu)}


def rule_choice(step, prompt, menu, seed):
    counts = json.loads(prompt)["diagnosis"]["counts"]
    pairs = zip(FAILURES, PRIORITIES, strict=True)
    for key, choice in sorted(pairs, key=lambda pair: -counts[pair[0]]):
        if counts[key] and choice in menu:
            return {"choice": choice}
    return {"choice": menu[0]}


def llm_choice(step, prompt, menu, seed):
    start = time.monotonic()
    usage = {}
    try:
        choice, inputs, outputs = ollama.generate(MODEL, prompt, menu, 30, 48)
        usage.update(inputs=inputs, outputs=outputs)
        response = {"choice": choice}
    except ollama.ModelError as exc:
        response = {"error": exc.code}
    usage["elapsed_ms"] = round((time.monotonic() - start) * 1000)
    return response, usage


ARMS = {
    "A": random_choice,
    "B": rule_choice,
    "C": llm_choice,
    "D": llm_choice,
    "E": llm_choice,
    "F": llm_choice,
}
RETRIEVAL = {"D": "recent", "E": "similar", "F": "adaptive"}


def run(out, arms, resume):
    started = time.monotonic()
    initial = resources()
    guard(initial, initial)
    if not resume:
        out.mkdir(parents=True, exist_ok=False)
    elif not out.is_dir():
        raise ValueError("Missing study directory")

    @cache
    def cached(genes, cases):
        return measure(genes, cases)

    baseline, games = cached(DEFAULT, si_maps.GATE)
    for filename, data in (
        ("baseline.json", canonical_json(baseline)),
        ("baseline.jsonl", "".join(canonical_json(g) + "\n" for g in games)),
    ):
        path = out / filename
        if path.exists() and path.read_text() != data:
            raise ValueError("Baseline mismatch")
        atomic_write(path, data)
    with (out / "resources.jsonl").open("a") as log:

        def record(**fields):
            sample = resources()
            print(
                json.dumps(dict(**fields, **sample, elapsed=time.monotonic() - started)),
                file=log,
                flush=True,
            )
            guard(sample, initial)
            if time.monotonic() - started >= 3600:
                raise RuntimeError("Time limit; resume from checkpoint")

        record(event="start", initial=initial)
        for arm in arms:
            settings = dict(recall=0, policy="SI03-v1")
            if arm in RETRIEVAL:
                settings.update(
                    recall=3,
                    retrieval=RETRIEVAL[arm],
                    policy="SI05-v1" if arm == "F" else "SI04-v1",
                )
            model_id = "offline"
            if arm == "C" or arm in RETRIEVAL:
                if cli("ps").count("\n"):
                    raise RuntimeError("Ollama busy")
                ids = {s.split()[0]: s.split()[1] for s in cli("list").splitlines()[1:]}
                model_id = ids[MODEL]
                settings.update(
                    model=MODEL,
                    instruction=INSTRUCTION,
                    ollama=cli("--version"),
                    temperature=0,
                    model_seed=42,
                    context=2048,
                    output=48,
                    timeout=30,
                )
            used_model = False

            def propose(step, prompt, menu, rng, arm=arm):
                nonlocal used_model
                if arm == "C" or arm in RETRIEVAL:
                    guard(resources(), initial)
                    used_model = True
                return ARMS[arm](step, prompt, menu, rng)

            try:
                for seed in si_maps.SEEDS:
                    path = out / f"{arm}-{seed}"
                    identity = contract(seed, arm, model_id, settings)
                    run = Session(path, identity, resume=resume and path.exists(), evaluator=cached)
                    previous = len(run.history)
                    restored = run.pending is not None
                    while run.prepare(propose):
                        step = run.pending["step"]
                        event = "restored" if restored else "response"
                        record(event=event, arm=arm, seed=seed, step=step)
                        restored = False
                        run.finish()
                        record(event="decision", arm=arm, seed=seed, step=step)
                    run.export()
                    print(arm, seed, len(run.history), run.active, flush=True)
                    if (
                        len(run.history) > previous
                        and len(run.history) >= 3
                        and all(h["decision"] == "error" for h in run.history[-3:])
                    ):
                        raise RuntimeError("Three consecutive proposal errors")
            finally:
                if used_model and any(s.split()[0] == MODEL for s in cli("ps").splitlines()[1:]):
                    cli("stop", MODEL)
        record(event="end", cache=cached.cache_info()._asdict())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--arms", nargs="+", choices=tuple(ARMS), default=["A", "B", "C"])
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    run(args.out, args.arms, args.resume)

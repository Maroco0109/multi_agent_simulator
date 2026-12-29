"""LLM-06.7: collect or replay a fixed block of 24 fresh two-step carry trees."""

import argparse
from datetime import UTC, datetime
from time import monotonic

import llm_sequence as sequence
from llm_carry_split import read
from llm_frozen import distribution, world
from llm_pilot import CHECKPOINT, STEP, verify_parent
from llm_policy_gradient import PilotPolicy
from llm_reward_split import load_panel
from llm_sequence_stats import paths
from llm_sft import TrainingMonitor, fingerprints
from llm_splits import BASE, ROOT, provenance, save

from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.runner.llm_goal import simulate
from mas_sandbox.scenarios.cooperation import load_cooperation_config
from mas_sandbox.telemetry.cooperation_log import digest, event

FILES = [
    *sequence.FILES,
    "scripts/llm_reward.py",
    "scripts/llm_reward_split.py",
    "configs/experiments/llm067.json",
]
BLOCKS = range(1, 5)
SIZE = 24


def folder(block, attempt):
    if block not in BLOCKS or not 1 <= attempt <= 99:
        raise ValueError("invalid block or attempt")
    out = BASE / f"llm067-b{block}-v{attempt}"
    if out.resolve() != out.absolute():
        raise ValueError("linked output")
    return out


def block_ids(block):
    return [f"L6-I{i:03}" for i in range((block - 1) * SIZE + 1, block * SIZE + 1)]


def origin(args, group, count_tokens):
    """Replay recorded goals to recover pre-intervention cargo; no reward enters inference."""
    if group["choice"] is None:
        return None
    spec, initial, _, seat = args
    record = group["outcome"]
    goals = iter(record["goals"])

    def select(prompt):
        g = next(goals, None)
        if (
            g is None
            or g["prompt_hash"] != digest(prompt.text)
            or g["labels"] != list(prompt.labels)
            or g["label"] not in prompt.labels
        ):
            raise ValueError("changed goal prompt")
        return Choice(g["label"], g["log_probability"])

    frames, agent = simulate(*args, select, count_tokens=count_tokens)
    key = group["episode_id"]
    chain = digest((key, seat, spec.seed))
    for frame in frames:
        chain = event(frame, frame.state.tick, key, chain)["checksum"]
    if (
        chain != record["checksum"]
        or next(goals, None) is not None
        or any(op.fallback for op in agent.opportunities)
    ):
        raise ValueError("baseline replay mismatch")
    tick = group["choice"]["tick"]
    state = initial if tick == 1 else frames[tick - 2].state
    if state.tick != tick - 1 or seat not in (state.pair or ()):
        raise ValueError("invalid cargo origin")
    return list(state.cargo)


def contract(block, version):
    return dict(
        schema="llm067.v1",
        block=block,
        adapter=version,
        checkpoint=CHECKPOINT,
        inputs=fingerprints(ROOT, FILES),
    )


def run(block, attempt, check):
    out = folder(block, attempt)
    if out.exists() != check:
        raise ValueError("existing or missing run")
    monitor = TrainingMonitor(out)
    panel = load_panel()
    version = verify_parent()
    frozen = contract(block, version)
    started = datetime.now(UTC).isoformat()
    ids = block_ids(block)
    names = [f"{key}.json" for key in ids]
    if check:
        previous = read(out / "run.json")
        if previous["contract"] != frozen or previous["files"] != fingerprints(out, names):
            raise ValueError("changed block inputs or recordings")
    else:
        out.mkdir(mode=0o700)
        save(out / "source.json", dict(contract=frozen, started=started, source=provenance()))
    errors = []
    times = {"goal": [], "direction": []}
    games = 0
    try:
        config = load_cooperation_config(ROOT / "configs/cooperation.toml")
        monitor.sample(force=True)
        model = PilotPolicy(STEP, version)
        model.infer("Goal:")
        monitor.sample(force=True)
        for i, (key, name) in enumerate(zip(ids, names, strict=True), 1):
            row = panel[key]
            args = world(config, panel, row)
            group, timing = sequence.checked_group(model, monitor, args, row, errors)
            group["origin"] = origin(args, group, model.count_tokens)
            games += sum(1 for _ in paths(group))
            for k in times:
                times[k].extend(timing[k])
            if check:
                if read(out / name) != group:
                    raise ValueError(f"replay changed at {key}")
            else:
                save(out / name, group)
            if i in (1, 8, 24):
                monitor.sample(force=True)
            print(key, games, "cumulative games", flush=True)
        model.check_base()
        if panel != load_panel() or contract(block, verify_parent()) != frozen:
            raise ValueError("changed collection inputs")
        monitor.sample(force=True)
        report = dict(
            contract=frozen,
            files=fingerprints(out, names),
            games=games,
            errors=errors,
            started=started,
            ended=datetime.now(UTC).isoformat(),
            seconds=monotonic() - monitor.start,
            resources=monitor.samples,
            mlx_peak_bytes=model.mx.get_peak_memory(),
            latency_s={k: distribution(v) for k, v in times.items() if v},
        )
        if check:
            if any(report[k] != previous[k] for k in ("files", "games")):
                raise ValueError("collection changed during replay")
            if not (out / "verified.json").exists():
                save(out / "verified.json", report)
        else:
            save(out / "run.json", report)
        print("Verified" if check else "Collected", block, "games", games, "retries", len(errors))
    except Exception as exc:
        if not check:
            save(
                out / "failure.json",
                dict(error=str(exc), errors=errors, completed=len(list(out.glob("L6-I*.json")))),
            )
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", action="store_true", help="Collect one fresh block using M3")
    mode.add_argument("--check", action="store_true", help="Reload M3 and verify the block")
    parser.add_argument("--block", type=int, required=True, choices=BLOCKS)
    parser.add_argument(
        "--attempt", type=int, default=1, help="Use a new number after an interrupted collection"
    )
    args = parser.parse_args()
    run(args.block, args.attempt, args.check)

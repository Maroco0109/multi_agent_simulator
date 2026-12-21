"""Replay recorded decisions without Torch and verify every rule intervention."""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from mas_sandbox.core.models import AgentStatus, TileType
from mas_sandbox.rl.benchmark_data import playback
from mas_sandbox.rl.environment import ACTIONS, RaceEnv
from mas_sandbox.rl.hybrid import Mode, ReturnRule
from mas_sandbox.scenarios.config import load_scenario_config


def verify(record, config):
    row, steps, changes = record["row"], record["steps"], record["changes"]
    metrics = replay_metrics(config, row["world"], Mode(row["mode"]), steps, changes)
    if any(row[k] != v for k, v in metrics.items() if k != "collisions"):
        raise ValueError((row, metrics))


def replay_metrics(config, world, mode, steps, changes):
    env = RaceEnv(config)
    frames = playback(env, world, steps)
    seen, arrived = set(), set()
    views, score = next(frames)
    rules = {key: ReturnRule(mode) for key in views}
    proposals = {(tick, key): i for tick, key, _, i, _ in changes}
    actual = []
    triggered = decisions = 0
    for step in steps:
        before = views
        views, score = next(frames)
        for key, obs in before.items():
            if any(tile.tile is TileType.EXIT for tile in obs.visible_tiles):
                seen.add(key)
            if obs.tile_at(obs.self_position()) is TileType.EXIT:
                arrived.add(key)
            applied = step[0][key]
            i = proposals.get((obs.tick, key), applied)
            if type(i) is not int or not 0 <= i < len(ACTIONS):
                raise ValueError("Invalid proposal index")
            action, reason = rules[key].decide(obs, ACTIONS[i])
            decisions += 1
            triggered += reason is not None
            if action != ACTIONS[applied]:
                raise ValueError("Rule action mismatch")
            if i != applied:
                actual.append([obs.tick, key, reason, i, applied])
    if next(frames, None) is not None or actual != changes:
        raise ValueError("Intervention log mismatch")
    agents = env.state.agents
    winners = [a for a in agents if a.status is AgentStatus.EXTRACTED]
    return dict(
        seen=len(seen),
        arrived=len(arrived),
        collisions=env.collisions,
        score=score,
        ticks=len(steps),
        decisions=decisions,
        triggered=triggered,
        overrides=len(actual),
        escaped=len(winners),
        secured=sum(a.inventory for a in winners),
        exhausted=sum(a.status is AgentStatus.EXHAUSTED for a in agents),
        timeout=sum(a.status is AgentStatus.TIMED_OUT for a in agents),
    )


def check(path):
    configs = {
        g: load_scenario_config(Path(f"configs/resource_race{suffix}.toml"))
        for g, suffix in (("fresh", ""), ("rooms", "_rooms"))
    }
    count = 0
    with path.open() as f:
        for line in f:
            record = json.loads(line)
            row = record["row"]
            verify(record, configs[row["group"]])
            count += 1
    if not count:
        raise ValueError("Empty replay file")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    with ProcessPoolExecutor(max_workers=4) as pool:
        print("Verified episodes", sum(pool.map(check, parser.parse_args().files)))

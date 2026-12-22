"""Export the published RL-11 PPO comparison and verified intervention evidence."""

import argparse
import csv
import json
from pathlib import Path

from ci_demo import frame_data

from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.core.models import TileType
from mas_sandbox.rl.benchmark_data import playback, scenario_config
from mas_sandbox.rl.environment import ACTIONS, RaceEnv
from mas_sandbox.rl.hybrid import Mode, ReturnRule

SOURCE = Path("docs/experiments")
OUTPUT = Path("docs/demo/ppo-replay.js")
NAMES = ("UP", "RIGHT", "DOWN", "LEFT", "COLLECT", "WAIT", "EXTRACT")
REASONS = {
    "loot": "전리품 3개 확보",
    "energy": "귀환 에너지 부족 임박",
    "deadline": "종료 시간 임박",
}


def build():
    rows = [json.loads(line) for line in (SOURCE / "19-demo.jsonl").read_text().splitlines()]
    if [row[:4] for row in rows] != [
        ["visits", 11, "fork", 610200],
        ["visits_conditional", 11, "fork", 610200],
    ]:
        raise ValueError("Unexpected PPO comparison")
    changes = json.loads((SOURCE / "19-demo-interventions.json").read_text())
    evidence = {
        (tick, key): (reason, before, after) for tick, key, reason, before, after in changes
    }
    manifest = json.loads((SOURCE / "19-race-manifest.json").read_text())
    with (SOURCE / "19-race.csv").open() as file:
        metrics = {
            row["method"]: row
            for row in csv.DictReader(file)
            if row["seed"] == "610200" and row["train"] == "11"
        }
    if len(evidence) != len(changes) or len(changes) != int(
        metrics["visits_conditional"]["overrides"]
    ):
        raise ValueError("Unexpected intervention count")
    teams, decisions = [], []
    for method, _, scenario, seed, steps in rows:
        env = RaceEnv(scenario_config(scenario))
        env.reset(seed)
        checksum = state_checksum(static_hash(env.spec), env.state)
        if manifest["worlds"][str(seed)] != [scenario, checksum]:
            raise ValueError("PPO initial world mismatch")
        resources = sorted(env.state.resources, key=lambda p: (p.y, p.x))
        tiles = {TileType.EMPTY: ".", TileType.WALL: "#", TileType.EXIT: "E"}
        grid = ["".join(tiles[t] for t in row) for row in env.spec.grid.tiles]
        items = [[p.x, p.y, env.state.resources[p].type.name] for p in resources]
        rules = {a.agent_id: ReturnRule(Mode.CONDITIONAL) for a in env.state.agents}
        frames, moves = [], []
        for tick, (views, score) in enumerate(playback(env, seed, steps)):
            frames.append(frame_data(env.state, score, resources))
            if not views:
                continue
            selected = []
            for agent in env.state.agents:
                key = agent.agent_id
                if key not in views:
                    selected.append(None)
                    continue
                applied = steps[tick][0][key]
                change = (
                    evidence.pop((tick + 1, key), None) if method.endswith("conditional") else None
                )
                override = change is not None
                reason = "저장된 PPO 행동 · 확률 표본 추출"
                if method.endswith("conditional"):
                    proposal = change[1] if change else applied
                    if not 0 <= proposal < len(ACTIONS) or (change and proposal == applied):
                        raise ValueError("Invalid original proposal")
                    result, trigger = rules[key].decide(views[key], ACTIONS[proposal])
                    if result != ACTIONS[applied] or (
                        change and (trigger, applied) != (change[0], change[2])
                    ):
                        raise ValueError("Intervention mismatch")
                    if trigger:
                        reason = "귀환 규칙 · " + REASONS[trigger]
                    if change:
                        reason += f" · {NAMES[proposal]} → {NAMES[applied]}"
                selected.append(dict(action=NAMES[applied], reason=reason, override=override))
            moves.append(selected)
        row = metrics[method]
        if (frames[-1]["score"], len(moves)) != (int(row["score"]), int(row["ticks"])):
            raise ValueError("PPO metrics mismatch")
        for tick, selected in enumerate(moves):
            for index, decision in enumerate(selected):
                if (
                    decision
                    and decision["action"] in NAMES[:4]
                    and (frames[tick]["agents"][index][:2] == frames[tick + 1]["agents"][index][:2])
                ):
                    decision["collision"] = True
        teams.append(frames)
        decisions.append(moves)
    if evidence:
        raise ValueError("Unmatched intervention")
    if teams[0][0] != teams[1][0]:
        raise ValueError("Different initial frames")
    data = dict(
        seed=610200, scenario="fork", grid=grid, items=items, teams=teams, decisions=decisions
    )
    return (
        "window.PPO_REPLAY = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = build()
    if args.check:
        if OUTPUT.read_text() != result:
            raise SystemExit("PPO replay mismatch")
    else:
        OUTPUT.write_text(result)

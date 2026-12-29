"""Reproduce all ADV-08 FM comparisons and run custom local matches."""

import argparse
import csv
import json
import subprocess
from pathlib import Path

from benchmark import play

from mas_sandbox.core.models import TileType
from mas_sandbox.rl.benchmark_data import CASES, playback, scenario_config
from mas_sandbox.rl.environment import ACTIONS, RaceEnv
from mas_sandbox.rl.evolution import DEFAULT, NAMES, POLICY
from mas_sandbox.viewer.comparison import load_pair

DEMO = Path("docs/demo")
OUTPUT = DEMO / "replay-data.js"


def frozen_genes(*, strategies=None):
    experiments = DEMO.parent / "experiments"
    methods = json.loads((experiments / "19-race-manifest.json").read_text())["methods"]
    if strategies is None:
        strategies = json.loads((experiments / "25-frozen.json").read_text())["strategies"]
    genes = {"fm": list(DEFAULT)}
    for method, train, _, params in methods:
        if method in {"failure", "evolution"} and train == 22:
            genes[method] = [params[name] for name in NAMES]
    genes["si"] = next(s["genes"] for s in strategies if s["arm"] == "F" and s["train_seed"] == 11)
    return genes


def frame_data(state, score, resources):
    agents = [
        [a.position.x, a.position.y, a.energy, a.inventory, a.status.name] for a in state.agents
    ]
    remaining = [i for i, point in enumerate(resources) if point in state.resources]
    return dict(score=score, agents=agents, remaining=remaining)


def simulate(seed: int, scenario: str, ids=("fm", "failure")) -> dict:
    env = RaceEnv(scenario_config(scenario))
    env.reset(seed)
    tiles = {TileType.WALL: "#", TileType.EXIT: "E", TileType.EMPTY: "."}
    grid = ["".join(tiles[cell] for cell in row) for row in env.spec.grid.tiles]
    resources = sorted(env.state.resources, key=lambda p: (p.y, p.x))
    items = [[p.x, p.y, env.state.resources[p].type.name] for p in resources]
    teams = []
    genes = frozen_genes()
    for method in ids:
        policy = POLICY if method in genes else method
        params = dict(zip(NAMES, genes[method], strict=True)) if method in genes else {}
        _, trajectory = play(scenario, seed, policy, params, env=env)
        steps = [
            ({key: ACTIONS.index(a) for key, a in moves.items()}, points, elapsed)
            for moves, points, elapsed in trajectory
        ]
        teams.append(
            [frame_data(env.state, score, resources) for _, score in playback(env, seed, steps)]
        )
    return dict(seed=seed, scenario=scenario, grid=grid, items=items, teams=teams)


def build() -> str:
    with (DEMO.parent / "experiments/09-scores.csv").open() as source:
        expected = {
            (int(row["seed"]), row["scenario"], row["method"]): (
                int(row["score"]),
                int(row["ticks"]),
            )
            for row in csv.DictReader(source)
            if (row["method"], row["train"]) in {("fm", "0"), ("failure", "22")}
        }
    matches = {}
    for scenario, seed in CASES:
        match = simulate(seed, scenario)
        for method, team in zip(("fm", "failure"), match["teams"], strict=True):
            if (team[-1]["score"], len(team) - 1) != expected[seed, scenario, method]:
                raise ValueError(f"ADV-08 result mismatch: {seed} {method}")
        if seed in (9000, 9015):
            pair = load_pair(DEMO / "actions.jsonl", seed, "fm", "failure:22")
            resources = sorted(pair[0].frames[0].state.resources, key=lambda p: (p.y, p.x))
            for replay, team in zip(pair, match["teams"], strict=True):
                if [frame_data(f.state, f.score, resources) for f in replay.frames] != team:
                    raise ValueError(f"Archive mismatch: {seed} {replay.label}")
        matches[seed] = match
    maps = {
        name: Path(f"configs/maps/resource_race_{name}.txt").read_text().splitlines()
        for name in ("loop", "fork")
    }
    return (
        "window.GENES = "
        + json.dumps(frozen_genes())
        + ";\nwindow.MAPS = "
        + json.dumps(maps)
        + ";\nwindow.MATCHES = "
        + json.dumps(matches, separators=(",", ":"))
        + ";\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--browser", action="store_true", help="Check browser engine with Node.js")
    args = parser.parse_args()
    if args.browser and not args.check:
        parser.error("--browser requires --check")
    result = build()
    if args.check:
        if result != OUTPUT.read_text():
            raise SystemExit(
                "Replay data mismatch. Review the archive and regenerate replay-data.js"
            )
        if args.browser:
            extra = [
                dict(simulate(seed, scenario, ids), ids=ids)
                for seed in (0, 42, 128, 65535, 2147483647)
                for scenario in ("loop", "fork")
                for ids in (("fm", "failure"), ("greedy", "planner"), ("evolution", "si"))
            ]
            subprocess.run(
                ["node", "scripts/check_browser.cjs"],
                input=json.dumps(extra),
                text=True,
                check=True,
            )
    else:
        OUTPUT.write_text(result)

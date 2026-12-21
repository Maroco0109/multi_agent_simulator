"""Select and render an RL-11 matched PPO failure and hybrid success."""

import argparse
import json
import subprocess
from pathlib import Path

import pygame as pg
from compare_render import NAMES, Renderer

from mas_sandbox.core.models import AgentStatus
from mas_sandbox.rl.benchmark_data import playback
from mas_sandbox.rl.environment import RaceEnv
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.viewer.comparison import Frame, Replay
from mas_sandbox.viewer.controller import vision_from_observation

METHODS = ("visits", "visits_conditional", "none", "none_conditional")


def replay(row):
    method, train, scenario, seed, steps = row
    if scenario not in ("base", "loop", "fork"):
        raise ValueError("Unknown scenario")
    suffix = "" if scenario == "base" else "_" + scenario
    env = RaceEnv(load_scenario_config(Path(f"configs/resource_race{suffix}.toml")))
    frames = []
    active = set()
    for views, score in playback(env, seed, steps):
        failures = tuple(
            a.agent_id
            for a in env.state.agents
            if a.agent_id in active and a.status in (AgentStatus.EXHAUSTED, AgentStatus.TIMED_OUT)
        )
        frames.append(
            Frame(
                env.state,
                env.spec,
                score,
                {k: vision_from_observation(v).cells for k, v in views.items()},
                failures,
            )
        )
        active = set(views)
    return Replay(f"{method}:{train}", scenario, seed, tuple(frames))


def escapes(replay):
    return sum(a.status is AgentStatus.EXTRACTED for a in replay.frames[-1].state.agents)


def select(path):
    rows = {}
    with path.open() as f:
        for line in f:
            row = json.loads(line)
            if row[0] not in METHODS:
                continue
            key = tuple(row[:4])
            if key in rows:
                raise ValueError("Duplicate episode")
            rows[key] = row
    for method in ("visits", "none"):
        candidates = []
        for key, row in rows.items():
            other = (method + "_conditional", *key[1:])
            if key[0] != method or other not in rows:
                continue
            a, b = replay(row), replay(rows[other])
            if a.frames[0] != b.frames[0]:
                raise ValueError("Different initial worlds")
            gain = escapes(b) - escapes(a)
            score_gain = b.frames[-1].score - a.frames[-1].score
            if escapes(a) == 0 and escapes(b) > 0:
                candidates.append(((gain, score_gain), (row, rows[other]), (a, b)))
        if candidates:
            return max(candidates, key=lambda c: c[0])[1:]
    raise ValueError("No matched zero-escape failure and hybrid success")


def render(pair, out):
    out.mkdir(parents=True, exist_ok=True)
    NAMES.update(
        none="PPO",
        none_conditional="PPO + return",
        visits="Memory PPO",
        visits_conditional="Memory PPO + return",
    )
    pg.font.init()
    surface = pg.Surface((1280, 720))
    renderer = Renderer()
    end = max(len(r.frames) - 1 for r in pair)
    footer = "Selected failure/success example. Full benchmark results are reported separately."
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-n",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "1280x720",
        "-r",
        "24",
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out / "comparison.mp4"),
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as proc:
        for i in range(24 * 18):
            tick = min(end, int(i * end / (24 * 15)))
            renderer.draw(surface, pair, tick, 0, True, True, footer)
            proc.stdin.write(pg.image.tobytes(surface, "RGB"))
    if proc.returncode:
        raise RuntimeError(f"ffmpeg exited {proc.returncode}")
    pg.image.save(surface, str(out / "comparison.png"))
    pg.quit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("actions", type=Path)
    parser.add_argument("--selected", type=Path, default=Path("docs/experiments/19-demo.jsonl"))
    parser.add_argument("--out", type=Path, default=Path("runs/rl11-demo"))
    args = parser.parse_args()
    rows, pair = select(args.actions)
    args.selected.parent.mkdir(parents=True, exist_ok=True)
    args.selected.write_text("".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows))
    render(pair, args.out)
    for r in pair:
        print(r.label, r.scenario, r.seed, "score", r.frames[-1].score, "escaped", escapes(r))


if __name__ == "__main__":
    main()

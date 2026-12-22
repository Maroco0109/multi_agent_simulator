"""Acceptance checks for the shipped offline portfolio replay."""

import csv
import os
import subprocess
import sys
from pathlib import Path

from mas_sandbox.viewer.comparison import load_pair

ARCHIVE = Path("docs/demo/actions.jsonl")


def test_shipped_examples_match_benchmark():
    with Path("docs/experiments/09-scores.csv").open() as file:
        rows = [r for r in csv.DictReader(file) if int(r["seed"]) in (9000, 9015)]
    assert len(rows) == len(ARCHIVE.read_text().splitlines()) == 40
    for row in rows:
        train = int(row["train"])
        name = row["method"] + (f":{train}" if train else "")
        replay, _ = load_pair(ARCHIVE, int(row["seed"]), name, "fm")
        last = replay.frames[-1]
        assert last.score == int(row["score"])
        assert last.state.tick == int(row["ticks"])
        assert sum(a.status.name == "EXTRACTED" for a in last.state.agents) == int(row["escaped"])


def test_narrated_failure_moments():
    a, b = load_pair(ARCHIVE, 9000, "fm", "failure:22")
    assert [(f.state.tick, f.failures) for f in a.frames if f.failures] == [
        (120, ("agent_02",)),
        (140, ("agent_03",)),
    ]
    assert [b.frames[i].score for i in (53, 56, 99)] == [60, 120, 180]
    assert a.frames[-1].score == 70
    assert [agent.inventory for agent in a.frames[-1].state.agents] == [5, 3, 4]


def test_window_controls_and_second_map_without_display():
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
sys.path.insert(0,'scripts')
import compare
import pygame as pg
from compare_render import Renderer
frames = []
draw = Renderer.draw
def capture(self, surface, pair, tick, selected, paths, vision, footer):
    frames.append((tick, selected, paths, vision, footer.split()[0]))
    draw(self, surface, pair, tick, selected, paths, vision, footer)
Renderer.draw = capture
keys=iter([pg.K_f,pg.K_2,pg.K_v,pg.K_p,pg.K_LEFT,pg.K_r,pg.K_SPACE,pg.K_ESCAPE])
pg.event.get=lambda:[pg.event.Event(pg.KEYDOWN,key=next(keys),unicode='')]
compare.main()
assert [frame[0] for frame in frames[:6]] == [120,120,120,120,119,0], frames
assert frames[3][1:4] == (1, False, False), frames
assert frames[6][4] == "PLAY", frames
frames.clear()
sys.argv=['compare.py','--seed','9015','--left','ppo:11','--right','goal']
keys=iter([pg.K_RIGHT,pg.K_ESCAPE])
compare.main()
assert frames[0][0] == 1, frames
""",
        ],
        env={**os.environ, "SDL_VIDEODRIVER": "dummy"},
        check=True,
        timeout=20,
    )

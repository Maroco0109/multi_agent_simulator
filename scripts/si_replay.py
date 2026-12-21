"""Render largest matched FM-to-F gain and regression from the frozen SI-06 panel."""

import argparse
import csv
import json
from pathlib import Path

from compare_render import NAMES, font
from final_demo import render

from mas_sandbox.core.models import AgentStatus
from mas_sandbox.core.observation import build_all
from mas_sandbox.rl.evolution import NAMES as GENES
from mas_sandbox.rl.evolution import POLICY, config
from mas_sandbox.runner.episode import EpisodeRunner
from mas_sandbox.scenarios.resource_race import score
from mas_sandbox.viewer.comparison import Frame, Replay
from mas_sandbox.viewer.controller import vision_from_observation


def select(rows):
    indexed = {}
    for row in rows:
        if row["arm"] != "FM" and (row["arm"], str(row["train_seed"])) != ("F", "11"):
            continue
        key = row["arm"], row["suffix"], int(row["seed"])
        if key in indexed:
            raise ValueError("Duplicate selected episode")
        indexed[key] = row
    pairs = []
    for (arm, suffix, seed), left in indexed.items():
        if arm == "FM":
            right = indexed.get(("F", suffix, seed))
            if right is None:
                raise ValueError("Missing matched episode")
            pairs.append((int(right["score"]) - int(left["score"]), left, right))
    if not pairs or min(p[0] for p in pairs) >= 0 or max(p[0] for p in pairs) <= 0:
        raise ValueError("Both gain and regression examples required")
    return {
        "success": max(pairs, key=lambda p: p[0])[1:],
        "failure": min(pairs, key=lambda p: p[0])[1:],
    }


def replay(row, genes):
    cfg = config(row["suffix"])
    runner = EpisodeRunner(
        cfg,
        int(row["seed"]),
        [POLICY] * 3,
        policy_params={POLICY: dict(zip(GENES, genes, strict=True))},
    )
    frames = []
    previous = set()
    while True:
        state = runner.state
        views = build_all(runner.spec, state, runner.public_rules)
        frames.append(
            Frame(
                state,
                runner.spec,
                sum(score(a, cfg.score) for a in state.agents),
                {k: vision_from_observation(v).cells for k, v in views.items()},
                tuple(
                    a.agent_id
                    for a in state.agents
                    if a.agent_id in previous
                    and a.status in (AgentStatus.EXHAUSTED, AgentStatus.TIMED_OUT)
                ),
            )
        )
        if runner.done:
            break
        previous = set(views)
        frame = runner.step()
        if any(d.fallback for d in frame.decisions):
            raise ValueError("Policy fallback in replay")
    agents = runner.result.agents
    escaped = [a for a in agents if a.status is AgentStatus.EXTRACTED]
    actual = dict(
        score=sum(a.score for a in agents),
        escaped=len(escaped),
        secured=sum(a.inventory for a in escaped),
        lost=sum(a.inventory for a in agents if a not in escaped),
    )
    if any(actual[k] != int(row[k]) for k in actual):
        raise ValueError("Replay differs from recorded final evaluation")
    return Replay(row["arm"], row["suffix"].lstrip("_") or "base", int(row["seed"]), tuple(frames))


def main(root):
    frozen = json.loads((root / "frozen.json").read_text())
    genes = {(r["arm"], r["train_seed"]): r["genes"] for r in frozen["strategies"]}
    with (root / "games.csv").open() as f:
        selected = select(csv.DictReader(f))
    for name in selected:
        if any((root / f"{name}.{ext}").exists() for ext in ("mp4", "png")):
            raise FileExistsError(f"Existing {name} replay")
    NAMES.update(FM="Frozen FM", F="Adaptive search F")
    for name, rows in selected.items():
        pair = tuple(replay(r, genes[(r["arm"], None if r["arm"] == "FM" else 11)]) for r in rows)
        if pair[0].frames[0] != pair[1].frames[0]:
            raise ValueError("Different initial worlds")
        font.cache_clear()
        render(pair, root / name)
        (root / name / "comparison.mp4").rename(root / f"{name}.mp4")
        (root / name / "comparison.png").rename(root / f"{name}.png")
        (root / name).rmdir()
    (root / "replays.json").write_text(json.dumps(selected, indent=2) + "\n")
    print(json.dumps(selected, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    main(parser.parse_args().root)

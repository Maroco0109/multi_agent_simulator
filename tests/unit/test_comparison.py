import json

import pytest

from mas_sandbox.policies import make_policy
from mas_sandbox.rl.benchmark_data import world_manifest
from mas_sandbox.rl.environment import ACTIONS, RaceEnv
from mas_sandbox.rl.evolution import config
from mas_sandbox.viewer.comparison import load_pair


@pytest.fixture
def archive(tmp_path):
    env = RaceEnv(config("_loop"))
    views = env.reset(9000)
    policies = {k: make_policy("planner") for k in views}
    for k, p in policies.items():
        p.reset(agent_id=k, seed=42)
    steps = []
    while views:
        actions = {k: policies[k].decide(v).action for k, v in views.items()}
        views, _, _, _, scores = env.step(actions)
        steps.append(
            [
                {k: ACTIONS.index(a) for k, a in actions.items()},
                sum(scores.values()),
                env.state.tick / 10,
            ]
        )
    rows = [["planner", 0, "loop", 9000, steps], ["failure", 22, "loop", 9000, steps]]
    path = tmp_path / "actions.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    path.with_name("manifest.json").write_text(json.dumps(world_manifest()))
    return path, rows, env


def test_pair_reproduces_state_score_and_failure_transitions(archive):
    path, _, env = archive
    left, right = load_pair(path, 9000, "planner", "failure:22")
    assert left.frames == right.frames
    assert left.frames[-1].state == env.state
    assert left.frames[0].state.tick == 0
    assert len(left.frames) == env.state.tick + 1
    assert left.frames[-1].score == sum(
        20 + a.inventory * 10 for a in env.state.agents if a.status.name == "EXTRACTED"
    )
    seen = []
    for frame in left.frames:
        seen.extend(frame.failures)
        for key, cells in frame.vision.items():
            assert frame.state.agent(key).position in cells
    assert len(seen) == len(set(seen))
    assert set(seen) == {
        a.agent_id for a in env.state.agents if a.status.name in ("EXHAUSTED", "TIMED_OUT")
    }


@pytest.mark.parametrize("mutation", ["missing", "duplicate", "map", "score", "illegal", "short"])
def test_corrupt_archive_rejected(archive, mutation):
    path, rows, _ = archive
    if mutation == "missing":
        rows.pop()
    elif mutation == "duplicate":
        rows.append(rows[0])
    elif mutation == "map":
        rows[0][2] = "fork"
    elif mutation == "score":
        rows[0][4][0][1] += 1
    elif mutation == "illegal":
        rows[0][4][0][0]["agent_01"] = -1
    else:
        rows[0][4].pop()
    path.write_text("\n".join(json.dumps(r) for r in rows))
    with pytest.raises(ValueError):
        load_pair(path, 9000, "planner", "failure:22")


@pytest.mark.parametrize(
    ("seed", "label"), [(9000, "failure"), (9030, "planner"), (9000, "ppo:42"), (9000, "unknown")]
)
def test_invalid_selection(archive, seed, label):
    with pytest.raises(ValueError):
        load_pair(archive[0], seed, label, "planner")


def test_rejects_different_visibility_and_initial_state(archive):

    path, _, _ = archive
    for branch in ("scenarios", "initial"):
        metadata = world_manifest()
        if branch == "scenarios":
            metadata[branch]["loop"]["vision"]["radius"] += 1
        else:
            metadata[branch]["9000"] = "wrong"
        path.with_name("manifest.json").write_text(json.dumps(metadata))
        with pytest.raises(ValueError, match="scenario|initial"):
            load_pair(path, 9000, "planner", "failure:22")


def test_legacy_trace_warns_before_playback(archive):
    path, _, _ = archive
    path.with_name("manifest.json").unlink()
    with pytest.warns(UserWarning, match="legacy"):
        load_pair(path, 9000, "planner", "failure:22")

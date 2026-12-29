import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from mas_sandbox.core.actions import Action
from mas_sandbox.core.engine import step
from mas_sandbox.core.observation import build_all, public_rules_from
from mas_sandbox.core.rng import derive_seed
from mas_sandbox.policies import make_policy
from mas_sandbox.rl.benchmark_data import scenario_config
from mas_sandbox.rl.environment import ACTIONS
from mas_sandbox.rl.evolution import DEFAULT, NAMES, POLICY
from mas_sandbox.scenarios.resource_race import generate_world, score

DEMO = Path("docs/demo")
EXPERIMENTS = Path("docs/experiments")
SEED = 610200
SCENARIO = "fork"
PREFIX = "window.PORTFOLIO_REPLAY = "


@pytest.fixture
def replay(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import portfolio_replay

    return portfolio_replay


def read_script(script, prefix):
    assert script.startswith(prefix)
    assert script.endswith(";\n")
    return json.loads(script[len(prefix) : -2])


def read_archive():
    return [json.loads(line) for line in (EXPERIMENTS / "19-demo.jsonl").read_text().splitlines()]


def observation_summary(view):
    return {
        "tiles": [[*tile["position"], tile["tile"]] for tile in view["visible_tiles"]],
        "resources": [
            [*resource["position"], resource["type"], resource["amount"]]
            for resource in view["visible_resources"]
        ],
        "peers": [[peer["agent_id"], *peer["position"]] for peer in view["visible_agents"]],
        "legalActions": [
            ACTIONS.index(Action.from_dict(action)) for action in view["legal_actions"]
        ],
    }


def assert_frames_and_turns(policy, config, spec, initial, ppo_steps, genes):
    state = initial
    rules = public_rules_from(spec, config.score.loot, config.score.extraction)
    agents = {}
    if policy["id"] != "ppo":
        params = dict(zip(NAMES, genes[policy["id"]], strict=True))
        for key in spec.agent_ids:
            agents[key] = make_policy(POLICY, params)
            agents[key].reset(agent_id=key, seed=derive_seed(SEED, "policy", key))
    positions = sorted(initial.resources, key=lambda position: (position.y, position.x))
    if policy["id"] == "ppo":
        assert len(policy["turns"]) == len(ppo_steps)
    observations = build_all(spec, state, rules)
    outcomes = set()
    for before, turn in zip(policy["frames"][:-1], policy["turns"], strict=True):
        assert_frame(before, state, positions, config)
        assert turn["tick"] == state.tick + 1
        if agents:
            commands = {key: agents[key].decide(view).action for key, view in observations.items()}
        else:
            commands = {key: ACTIONS[i] for key, i in ppo_steps[state.tick][0].items()}
        result = step(spec, state, commands)
        records = {record.agent_id: record for record in result.records}
        for key, slot in zip(spec.agent_ids, turn["agents"], strict=True):
            if key not in observations:
                assert slot is None
                continue
            record = records[key]
            assert slot == {
                "observation": observation_summary(observations[key].to_dict()),
                "submitted": ACTIONS.index(commands[key]),
                "applied": ACTIONS.index(record.applied),
                "outcome": record.outcome.name,
            }
            outcomes.add(
                (record.submitted.type.name, record.applied.type.name, record.outcome.name)
            )
        state = result.state
        observations = build_all(spec, state, rules)
    assert not observations
    assert_frame(policy["frames"][-1], state, positions, config)
    return outcomes


def assert_frame(frame, state, positions, config):
    assert frame["score"] == sum(score(agent, config.score) for agent in state.agents)
    assert frame["agents"] == [
        [agent.position.x, agent.position.y, agent.energy, agent.inventory, agent.status.name]
        for agent in state.agents
    ]
    assert frame["remaining"] == [
        i for i, position in enumerate(positions) if position in state.resources
    ]


def test_export_matches_same_world_and_independent_transitions(replay):
    output = replay.build()
    assert replay.OUTPUT.read_bytes() == output.encode("utf-8")
    assert replay.build() == output
    data = read_script(output, PREFIX)

    config = scenario_config(SCENARIO)
    spec, initial = generate_world(config, SEED)
    manifest = json.loads((EXPERIMENTS / "19-race-manifest.json").read_text())
    assert (data["schemaVersion"], data["scenario"], data["seed"]) == (1, SCENARIO, SEED)
    assert [data["scenario"], data["initialChecksum"]] == manifest["worlds"][str(SEED)]
    assert data["agentIds"] == list(spec.agent_ids)
    assert (
        data["rules"]
        == public_rules_from(spec, config.score.loot, config.score.extraction).to_dict()
    )
    assert data["actions"] == manifest["actions"] == [action.to_dict() for action in ACTIONS]

    policies = {policy["id"]: policy for policy in data["policies"]}
    assert tuple(policies) == ("fm", "ppo", "si")
    assert len(data["policies"]) == len(policies)
    assert [(p["version"], p["mode"], p["trainingSeed"]) for p in policies.values()] == [
        ("adaptive_fm", "generated", None),
        ("visits-v2", "archived", 11),
        ("F-11", "generated", 11),
    ]
    assert "docs/experiments/19-demo.jsonl" in {s["path"] for s in policies["ppo"]["sources"]}
    assert "docs/experiments/25-frozen.json" in {s["path"] for s in policies["si"]["sources"]}
    for policy in policies.values():
        assert policy["sources"]
        for source in policy["sources"]:
            path = Path(source["path"])
            assert not path.is_absolute()
            assert source["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()

    original = read_script((DEMO / "ppo-replay.js").read_text(), "window.PPO_REPLAY = ")
    assert data["grid"] == original["grid"]
    assert data["items"] == original["items"]
    assert policies["ppo"]["frames"] == original["teams"][0]
    (archived,) = (row for row in read_archive() if row[:4] == ["visits", 11, SCENARIO, SEED])
    frozen = json.loads((EXPERIMENTS / "25-frozen.json").read_text())
    (f11,) = (
        strategy["genes"]
        for strategy in frozen["strategies"]
        if (strategy["arm"], strategy["train_seed"]) == ("F", 11)
    )
    genes = {"fm": DEFAULT, "si": f11}
    for key, parameters in genes.items():
        assert policies[key]["parameters"] == dict(zip(NAMES, parameters, strict=True))
    outcomes = {
        key: assert_frames_and_turns(policy, config, spec, initial, archived[4], genes)
        for key, policy in policies.items()
    }
    assert ("WAIT", "WAIT", "SUCCESS") in outcomes["ppo"]
    assert ("MOVE", "WAIT", "COLLISION_LOST") in outcomes["si"]
    assert {key: policy["frames"][-1]["score"] for key, policy in policies.items()} == {
        "fm": 150,
        "ppo": 0,
        "si": 150,
    }


@pytest.mark.parametrize(
    ("opponent", "team_first", "agent_first"),
    [
        ("si", (85, "agent_02"), {"agent_01": 94, "agent_02": 85, "agent_03": None}),
        ("ppo", (0, "agent_01"), {"agent_01": 0, "agent_02": 0, "agent_03": 0}),
    ],
)
def test_first_submitted_command_differences(replay, opponent, team_first, agent_first):
    data = read_script(replay.build(), PREFIX)
    agent_ids = data["agentIds"]
    turns = {policy["id"]: policy["turns"] for policy in data["policies"]}
    differences = [
        (tick, agent_id)
        for tick, (left, right) in enumerate(zip(turns["fm"], turns[opponent], strict=False))
        for agent_id, fm, other in zip(agent_ids, left["agents"], right["agents"], strict=True)
        if fm is not None and other is not None and fm["submitted"] != other["submitted"]
    ]
    assert differences[0] == team_first
    assert {
        agent_id: next((tick for tick, key in differences if key == agent_id), None)
        for agent_id in agent_ids
    } == agent_first


@pytest.mark.parametrize(
    ("mutation", "error"),
    [
        ("policy", "pure visits PPO"),
        ("environment_seed", "pure visits PPO"),
        ("training_seed", "pure visits PPO"),
        ("action", "invalid replay action"),
    ],
)
def test_rejects_invalid_ppo_commands_or_identity(replay, tmp_path, monkeypatch, mutation, error):
    rows = read_archive()
    if mutation == "action":
        rows[0][4][0][0]["agent_01"] = 99
    else:
        index, value = {
            "policy": (0, "visits_conditional"),
            "environment_seed": (3, SEED + 1),
            "training_seed": (1, 22),
        }[mutation]
        rows[0][index] = value
    source = tmp_path / "19-demo.jsonl"
    source.write_text("\n".join(json.dumps(row) for row in rows) + "\n")
    monkeypatch.setattr(replay, "PPO_ARCHIVE_SHA", hashlib.sha256(source.read_bytes()).hexdigest())
    monkeypatch.setattr(replay, "PPO_ARCHIVE", source)
    with pytest.raises(ValueError, match=error):
        replay.build()


def test_rejects_wrong_initial_checksum(replay, tmp_path, monkeypatch):
    original = EXPERIMENTS / "19-race-manifest.json"
    content = json.loads(original.read_text())
    content["worlds"][str(SEED)][1] = "0" * 64
    source = tmp_path / original.name
    source.write_text(json.dumps(content))
    monkeypatch.setattr(replay, "MANIFEST_SHA", hashlib.sha256(source.read_bytes()).hexdigest())
    monkeypatch.setattr(replay, "MANIFEST", source)
    with pytest.raises(ValueError, match="initial world mismatch"):
        replay.build()


def test_rejects_changed_frozen_source(replay, tmp_path, monkeypatch):
    source = tmp_path / "25-frozen.json"
    source.write_bytes((EXPERIMENTS / source.name).read_bytes() + b"\n")
    monkeypatch.setattr(replay, "FROZEN", source)
    with pytest.raises(ValueError, match="Frozen PF-01 source changed"):
        replay.build()


def test_rejects_unequal_observation_budget(replay, monkeypatch):
    config = scenario_config(SCENARIO)
    changed_config = replace(config, rules=replace(config.rules, vision_radius=2))
    monkeypatch.setattr(replay, "scenario_config", lambda _: changed_config)
    with pytest.raises(ValueError, match="rules or action budget"):
        replay.build()


def test_check_is_byte_strict_and_read_only(replay, tmp_path, monkeypatch):
    output = tmp_path / "portfolio-replay.js"
    data = "window.PORTFOLIO_REPLAY = {};\n"
    monkeypatch.setattr(replay, "OUTPUT", output)
    monkeypatch.setattr(replay, "build", lambda: data)
    monkeypatch.setattr(sys, "argv", ["portfolio_replay.py", "--check"])
    output.write_bytes(data.replace("\n", "\r\n").encode("utf-8"))
    before = output.read_bytes()
    with pytest.raises(SystemExit):
        replay.main()
    assert output.read_bytes() == before
    output.write_bytes(data.encode("utf-8"))
    replay.main()
    assert output.read_bytes() == data.encode("utf-8")

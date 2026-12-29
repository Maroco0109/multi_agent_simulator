"""Build the three-policy PF-01 replay from frozen sources and command traces."""

import argparse
import hashlib
import json
from pathlib import Path

import ppo_replay
from benchmark import play
from ci_demo import frame_data, frozen_genes

from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.core.engine import step
from mas_sandbox.core.observation import Observation
from mas_sandbox.rl.benchmark_data import playback, scenario_config
from mas_sandbox.rl.environment import ACTIONS, RaceEnv
from mas_sandbox.rl.evolution import NAMES, POLICY

SCENARIO = "fork"
SEED = 610200
PPO_VERSION = "v2"
TRAINING_SEED = 11
OUTPUT = Path("docs/demo/portfolio-replay.js")
MANIFEST = Path("docs/experiments/19-race-manifest.json")
PPO_ARCHIVE = Path("docs/experiments/19-demo.jsonl")
FROZEN = Path("docs/experiments/25-frozen.json")
FM_SOURCES = (
    Path("src/mas_sandbox/policies/greedy.py"),
    Path("src/mas_sandbox/rl/evolution.py"),
)
# Original public inputs, independent of the generated asset and --check.
MANIFEST_SHA = "06917ec4b880f0e81b1692fd9ba45473e2e958f74e0754b09bbc71093d472df9"
PPO_ARCHIVE_SHA = "8b20e9033405d255bc5ed3756f7a092452457ca51a6b4f7f19e72c1c251a73db"
FROZEN_SHA = "6c7beaf7cc401128e1b6dcf3b5429af12d3c7da2676f450cfe59edc9bb30770a"


def checked_source(path: Path, expected_sha: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha:
        raise ValueError(f"Frozen PF-01 source changed: {path}")
    return data


def source_entry(path: Path, digest: str | None = None) -> dict[str, str]:
    return {
        "path": path.as_posix(),
        "sha256": digest if digest is not None else hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def observation_summary(obs: Observation) -> dict:
    return dict(
        tiles=[[v.position.x, v.position.y, v.tile.name] for v in obs.visible_tiles],
        resources=[
            [v.position.x, v.position.y, v.type.name, v.amount] for v in obs.visible_resources
        ],
        peers=[[v.agent_id, v.position.x, v.position.y] for v in obs.visible_agents],
        legalActions=[ACTIONS.index(action) for action in obs.legal_actions],
    )


def capture(env, steps, expected_checksum):
    # The shared replay checks legal commands, active agent sets, awarded score and completion.
    states = playback(env, SEED, steps)
    views, score = next(states)
    if state_checksum(static_hash(env.spec), env.state) != expected_checksum:
        raise ValueError("PF-01 initial world mismatch")
    resources = sorted(env.state.resources, key=lambda p: (p.y, p.x))
    agent_ids = env.spec.agent_ids
    frames = [frame_data(env.state, score, resources)]
    turns = []
    before = env.state
    for (moves, _, _), (after_views, score) in zip(steps, states, strict=True):
        # Independently step the shared engine to obtain its actual per-agent outcomes.
        commands = {agent_id: ACTIONS[i] for agent_id, i in moves.items()}
        result = step(env.spec, before, commands)
        if result.state != env.state:
            raise ValueError(f"PF-01 playback disagrees with engine at tick {result.tick}")
        agents = {}
        for record in result.records:
            key = record.agent_id
            observation = views[key]
            if observation.tick != result.tick:
                raise ValueError("PF-01 observation and command ticks do not match")
            agents[key] = dict(
                observation=observation_summary(observation),
                submitted=ACTIONS.index(record.submitted),
                applied=ACTIONS.index(record.applied),
                outcome=record.outcome.name,
            )
        turns.append(dict(tick=result.tick, agents=[agents.get(key) for key in agent_ids]))
        frames.append(frame_data(result.state, score, resources))
        before, views = result.state, after_views
    return dict(frames=frames, turns=turns)


def verify_ppo(trace, published):
    commands = [
        [
            None if entry is None else ppo_replay.NAMES[entry["submitted"]]
            for entry in turn["agents"]
        ]
        for turn in trace["turns"]
    ]
    expected = [
        [None if entry is None else entry["action"] for entry in turn]
        for turn in published["decisions"][0]
    ]
    if trace["frames"] != published["teams"][0] or commands != expected:
        raise ValueError("PF-01 pure PPO replay differs from its published frames or commands")


def build() -> str:
    manifest = json.loads(checked_source(MANIFEST, MANIFEST_SHA))
    archive = [
        json.loads(line) for line in checked_source(PPO_ARCHIVE, PPO_ARCHIVE_SHA).splitlines()
    ]
    strategies = json.loads(checked_source(FROZEN, FROZEN_SHA))["strategies"]
    ppo_method = ["visits", TRAINING_SEED, PPO_VERSION, {}]
    if (
        archive[0][:4] != ["visits", TRAINING_SEED, SCENARIO, SEED]
        or ppo_method not in manifest["methods"]
    ):
        raise ValueError("PF-01 requires the pure visits PPO v2 archive")

    config = scenario_config(SCENARIO)
    actions = [action.to_dict() for action in ACTIONS]
    if (
        config.map_sha256 != manifest["maps"][SCENARIO]
        or config.to_dict() != manifest["scenarios"][SCENARIO]
        or actions != manifest["actions"]
    ):
        raise ValueError("PF-01 map, rules or action budget differs from RL-11")
    scenario, initial_checksum = manifest["worlds"][str(SEED)]
    if scenario != SCENARIO:
        raise ValueError("PF-01 world must be the frozen fork map")
    env = RaceEnv(config)
    initial_views = env.reset(SEED)
    rules = next(iter(initial_views.values())).public_rules.to_dict()
    agent_ids = env.spec.agent_ids
    published_js = ppo_replay.build()
    if published_js.encode("utf-8") != ppo_replay.OUTPUT.read_bytes():
        raise ValueError("PF-01 source differs from the checked-in PPO replay")
    published = json.loads(published_js.removeprefix("window.PPO_REPLAY = ").removesuffix(";\n"))
    ppo = capture(env, archive[0][4], initial_checksum)
    verify_ppo(ppo, published)

    match_source = source_entry(MANIFEST, MANIFEST_SHA)
    fm_sources = [source_entry(path) for path in FM_SOURCES]
    genes = frozen_genes(strategies=strategies)
    policies = []
    for method in ("fm", "ppo", "si"):
        if method == "ppo":
            policies.append(
                dict(
                    id=method,
                    version=f"visits-{PPO_VERSION}",
                    mode="archived",
                    trainingSeed=TRAINING_SEED,
                    sources=[source_entry(PPO_ARCHIVE, PPO_ARCHIVE_SHA), match_source],
                    **ppo,
                )
            )
            continue

        params = dict(zip(NAMES, genes[method], strict=True))
        simulated = RaceEnv(config)
        result, trajectory = play(SCENARIO, SEED, POLICY, params, env=simulated)
        steps = [
            ({key: ACTIONS.index(action) for key, action in moves.items()}, points, 0)
            for moves, points, _ in trajectory
        ]
        trace = capture(env, steps, initial_checksum)
        if (
            env.state != simulated.state
            or trace["frames"][-1]["score"] != result["score"]
            or len(trace["turns"]) != result["ticks"]
        ):
            raise ValueError(f"PF-01 state, score or duration differs after replaying {method}")
        frozen = method == "si"
        sources = [*fm_sources, match_source]
        if frozen:
            sources.append(source_entry(FROZEN, FROZEN_SHA))
        policies.append(
            dict(
                id=method,
                version="F-11" if frozen else POLICY,
                mode="generated",
                trainingSeed=TRAINING_SEED if frozen else None,
                sources=sources,
                parameters=params,
                **trace,
            )
        )
    match = dict(
        schemaVersion=1,
        scenario=SCENARIO,
        seed=SEED,
        initialChecksum=initial_checksum,
        grid=published["grid"],
        items=published["items"],
        agentIds=agent_ids,
        rules=rules,
        actions=actions,
        policies=policies,
    )
    return "window.PORTFOLIO_REPLAY = " + json.dumps(match, separators=(",", ":")) + ";\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    generated = build().encode("utf-8")
    if args.check:
        if OUTPUT.read_bytes() != generated:
            raise SystemExit("PF-01 replay mismatch. Review sources and regenerate the asset.")
    else:
        OUTPUT.write_bytes(generated)


if __name__ == "__main__":
    main()

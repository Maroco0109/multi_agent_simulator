"""CO-08 development examples and immutable evaluation exclusions for phase six."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from cooperation_final import locked_inputs
from cooperation_pilot import ROOT

from mas_sandbox.core.communication import RadioState
from mas_sandbox.runner.cooperation import advance, make_team
from mas_sandbox.runner.cooperation_study import cases, layout_hash
from mas_sandbox.scenarios.cooperation_maps import generate_world
from mas_sandbox.telemetry.cooperation_samples import extract_samples as _extract_samples
from mas_sandbox.telemetry.recorder import record_cooperation
from mas_sandbox.telemetry.replay import replay_cooperation

PUBLIC = ROOT / "docs/experiments/43-co08-handoff.json"


def exclusions(batch):
    return {
        "layouts": [asdict(x) for x in batch],
        "episode_ids": sorted(c.key for c in cases(batch)),
        "scope": "All groups, seats and dropout schedules sharing a seed or initial layout",
    }


def require_development(seed, initial_hash, episode_id, excluded):
    if (
        seed in {x["seed"] for x in excluded["layouts"]}
        or initial_hash in {x["layout_hash"] for x in excluded["layouts"]}
        or episode_id in excluded["episode_ids"]
    ):
        raise ValueError("evaluation data excluded even when relabelled")


class DevelopmentExporter:
    """Check the complete generated rule-policy run before releasing its first sample."""

    def __init__(self):
        self.config, batch = locked_inputs()
        self.excluded = exclusions(batch)

    def samples(self, run, episode_id, *, terrain, group):
        seed = run.spec.seed
        spec, state = generate_world(self.config, seed, terrain)
        require_development(seed, layout_hash(spec, state), episode_id, self.excluded)
        if spec != run.spec:
            raise ValueError("development layout mismatch")

        # Policy-free replay verifies transitions but reads assignments from the log.
        # Rebuild every decision from the approved initial state and observed departures.
        team, limits = make_team(group, self.config, seed)
        radio = RadioState()
        for tick, recorded in enumerate(run.frames, 1):
            frame = advance(spec, state, radio, team, limits, departures=recorded.departures)
            if frame != recorded:
                raise ValueError(f"development policy mismatch at tick {tick}")
            state, radio = frame.state, frame.radio
        return _extract_samples(run, episode_id, split="development")


def build():
    exporter = DevelopmentExporter()
    config = exporter.config
    examples = []
    for terrain, schedule in (("default", {7: ("B",)}), ("rooms", {})):
        episode_id = f"co08-development-{terrain}-42-E"
        spec, state = generate_world(config, 42, terrain)
        digest = layout_hash(spec, state)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "run"
            live = record_cooperation(path, spec, state, config, "E", schedule)
            replay = replay_cooperation(path)
            if live != replay:
                raise ValueError("development replay mismatch")
            samples = list(exporter.samples(replay, episode_id, terrain=terrain, group="E"))
            selected = {0, len(samples) - 1}
            for field in ("inbox", "assignment"):
                index = next((i for i, s in enumerate(samples) if s["input"][field]), None)
                if index is not None:
                    selected.add(index)
            examples.append(
                dict(
                    episode_id=episode_id,
                    split="development",
                    seed=42,
                    terrain=terrain,
                    group="E",
                    schedule={str(k): list(v) for k, v in schedule.items()},
                    layout_hash=digest,
                    checksum=replay.checksum,
                    reason=replay.frames[-1].state.reason,
                    validated_decisions=len(samples),
                    samples=[samples[i] for i in sorted(selected)],
                )
            )
    return dict(schema="cooperation.handoff.v1", excluded=exporter.excluded, examples=examples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = json.loads(json.dumps(build()))
    if args.check:
        if result != json.loads(PUBLIC.read_text()):
            raise SystemExit("CO-08 handoff mismatch")
        print("CO-08 handoff verified: 60 excluded layouts, 720 episodes, 2 development runs")
    else:
        PUBLIC.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()

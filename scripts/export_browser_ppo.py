"""Export the verified local visits PPO actor for optional browser inference."""

import hashlib
import json
from pathlib import Path

from ppo_study import actor_for

from mas_sandbox.scenarios.config import load_scenario_config


def main():
    checkpoint = Path("runs/rl09-study/visits/11-100000.pt")
    manifest = json.loads(Path("docs/experiments/19-race-manifest.json").read_text())
    digest = hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    if digest != manifest["checkpoints"][str(checkpoint)]:
        raise ValueError("PPO checkpoint differs from the published RL-11 manifest")
    net, ticks, _ = actor_for(
        Path("runs/rl09-study/visits"),
        11,
        100000,
        load_scenario_config(Path("configs/resource_race.toml")),
        "visits",
    )
    output = Path("runs/browser-ppo/weights.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "weights": {k: v.tolist() for k, v in net.state_dict().items()},
        "checkpoint_sha256": digest,
        "memory": "visits",
        "seed": 11,
        "ticks": ticks,
        "selection": "argmax",
    }
    output.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(output)


if __name__ == "__main__":
    main()

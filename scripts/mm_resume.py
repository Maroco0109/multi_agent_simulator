"""MM-02: bounded resume checks on temporary copies of registered checkpoints."""

import argparse
import contextlib
import hashlib
import io
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from mas_sandbox.rl.generalization import train_varied
from mas_sandbox.rl.qlearning import QLearner
from mas_sandbox.rl.splits import generate
from mas_sandbox.rl.transfer import TINY
from mas_sandbox.scenarios.config import load_scenario_config


def _resume_q(path: Path) -> dict:
    model = QLearner.load(path)
    before = model.episodes
    config = load_scenario_config(TINY)
    ticks = train_varied(config, generate(config), model, 1)
    model.save(path)
    restored = QLearner.load(path)
    if restored != model or restored.episodes != before + 1 or ticks <= 0:
        raise ValueError("Q resume did not persist one complete training episode")
    return {
        "episodes_before": before,
        "episodes_after": restored.episodes,
        "training_ticks": ticks,
        "states": len(restored.table),
        "reload_verified": True,
    }


def _resume_ppo(path: Path) -> dict:
    # Torch remains optional for inventory and the standard unit-test environment.
    import ppo
    import torch

    before = torch.load(path, map_location="cpu", weights_only=True)
    spec = before["spec"]
    if spec["device"] != "cpu" or "contract" not in spec:
        raise ValueError("Resume verification requires a current CPU PPO checkpoint")
    args = argparse.Namespace(
        out=path,
        resume=True,
        steps=before["ticks"] + 1,
        seed=spec["seed"],
        shaped=spec["shaped"],
        memory=spec.get("memory", "none"),
        device="cpu",
        skip_eval=True,
        allow_legacy_resume=False,
    )
    with contextlib.redirect_stdout(io.StringIO()):
        ppo.train(args)
    after = torch.load(path, map_location="cpu", weights_only=True)
    if (
        after["spec"] != spec
        or after["ticks"] <= before["ticks"]
        or after["episodes"] != before["episodes"] + 4
        or len(after["history"]) != len(before["history"]) + 1
        or after["history"][:-1] != before["history"]
    ):
        raise ValueError("PPO resume did not persist exactly one training update")
    restored = ppo.model(memory=args.memory)
    restored.load_state_dict(after["weights"])
    optimizer = torch.optim.Adam(restored.parameters(), lr=0.0005)
    optimizer.load_state_dict(after["optimizer"])
    generator = torch.Generator()
    generator.set_state(after["rng"])
    if not all(torch.isfinite(value).all().item() for value in restored.state_dict().values()):
        raise ValueError("PPO resume produced non-finite parameters")
    return {
        "ticks_before": before["ticks"],
        "ticks_after": after["ticks"],
        "episodes_before": before["episodes"],
        "episodes_after": after["episodes"],
        "updates": 1,
        "device": "cpu",
        "evaluation_skipped": True,
        "reload_verified": True,
    }


def verify_resume(q_path: Path, ppo_path: Path) -> dict:
    """Resume copies only; accept registry hash filenames without interpreting their names."""
    sources = {"q": Path(q_path), "ppo": Path(ppo_path)}
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in sources.items()}
    try:
        with TemporaryDirectory(prefix="mm-resume-") as directory:
            q_copy, ppo_copy = Path(directory) / "q.json", Path(directory) / "ppo.pt"
            shutil.copyfile(q_path, q_copy)
            shutil.copyfile(ppo_path, ppo_copy)
            result = {"q": _resume_q(q_copy), "ppo": _resume_ppo(ppo_copy)}
    finally:
        for name, path in sources.items():
            if hashlib.sha256(path.read_bytes()).hexdigest() != hashes[name]:
                raise ValueError(f"Source checkpoint changed during resume verification: {name}")
    return {**result, "sources_unchanged": True, "source_sha256": hashes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("q", type=Path)
    parser.add_argument("ppo", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify_resume(args.q, args.ppo), indent=2))

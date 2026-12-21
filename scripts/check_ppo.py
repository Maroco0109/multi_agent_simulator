"""Optional Torch checks. Run with the same isolated interpreter as ppo.py."""

import tempfile
import warnings
from argparse import Namespace
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import ppo
import ppo_study
import torch
from ppo import advantages, distribution, model, train


def check_study():
    for count in (0, 12, 92, 952):
        rows = list(ppo_study.panel(count))
        seen = {world for group, _, world in rows if group == "train"}
        assert len(seen) == min(30, count) and all(100000 <= x < 100000 + count for x in seen)
        assert len({world for _, _, world in rows}) == len(rows) == len(seen) + 60
    cfg = ppo.load_scenario_config(Path("configs/resource_race.toml"))
    env = ppo_study.ObservedRace(cfg)
    actor = ppo.model()
    torch.manual_seed(400000)
    plain = ppo.episode(actor, ppo.RaceEnv(cfg), 200000)
    torch.manual_seed(400000)
    recorded = ppo.episode(actor, env, 200000)
    assert recorded == plain
    assert env.arrived <= env.seen and len(env.visits) <= env.observations
    views = env.reset(200001)
    assert len(views) == env.observations == len(env.visits) == 3
    assert all(len(ppo.encode(obs)) == 297 and ppo.encode(obs)[-1] == 1 for obs in views.values())


def check_memory():
    cfg = ppo.load_scenario_config(Path("configs/resource_race.toml"), {"scenario.max_ticks": 2})
    torch.manual_seed(11)
    original = model()
    expected = torch.get_rng_state()
    for mode, width in ppo.WIDTH.items():
        torch.manual_seed(11)
        net = model(memory=mode)
        assert torch.equal(expected, torch.get_rng_state())
        assert net[0].in_features == 297 + width
        assert torch.equal(net[0].weight[:, :297], original[0].weight)
        assert not net[0].weight[:, 297:].count_nonzero()
        batches = []
        for _ in range(2):
            torch.manual_seed(11)
            timings = []
            batch = []
            ppo.episode(net, ppo.RaceEnv(cfg), 42, batch, timings=timings)
            assert len(timings) == 2 and min(timings) > 0
            batches.append(torch.stack([row[0] for row in batch]))
        assert torch.equal(*batches)
        if mode == "visits":
            # Three independent paths, each with an empty patch on its first tick.
            assert not batches[0][::2, -49:].count_nonzero()
            assert batches[0][1::2, -49:].sum() == 3


def main():
    check_memory()
    check_study()
    assert advantages([1.0], [0.5], 0.0) == [0.5]
    assert abs(advantages([1.0], [0.5], 1.0)[0] - 1.49) < 1e-6
    mask = torch.tensor([[True] + [False] * 6])
    dist, _ = distribution(model(), torch.zeros((1, 297)), mask)
    assert dist.probs.tolist() == [[1.0] + [0.0] * 6]
    cfg = ppo.load_scenario_config(Path("configs/resource_race.toml"), {"scenario.max_ticks": 1})
    net = model()
    with torch.no_grad():
        for parameter in net.parameters():
            parameter.zero_()
        net[-1].bias[-1] = 2
    batch = []
    ppo.episode(net, ppo.RaceEnv(cfg), 42, batch)
    assert [row[-1] for row in batch] == [0.0] * 3
    with tempfile.TemporaryDirectory() as tmp:
        full = Path(tmp) / "full.pt"
        split = Path(tmp) / "split.pt"
        args = Namespace(
            seed=11, shaped=False, device="cpu", steps=1000, out=full, skip_eval=True, resume=False
        )
        train(args)
        args.out, args.steps = split, 1
        train(args)
        args.resume, args.steps = True, 1000
        train(args)
        a, b = (torch.load(path, weights_only=True) for path in (full, split))
        assert a["history"] == b["history"]
        assert torch.equal(a["rng"], b["rng"])
        assert all(torch.equal(v, b["weights"][k]) for k, v in a["weights"].items())
        args.memory = "seen"
        try:
            train(args)
        except ValueError as error:
            assert "configuration mismatch" in str(error)
        else:
            raise AssertionError("Incompatible memory encoder accepted on resume")
        args.memory = "none"
        original = ppo.load_scenario_config(Path("configs/resource_race.toml"))
        changed = replace(original, rules=replace(original.rules, initial_energy=90))
        with patch.object(ppo, "load_scenario_config", return_value=changed):
            try:
                train(args)
            except ValueError as error:
                assert "configuration mismatch" in str(error)
            else:
                raise AssertionError("Changed energy rules accepted on resume")
        legacy = torch.load(split, weights_only=True)
        del legacy["spec"]["scenario"]
        del legacy["spec"]["contract"]
        legacy["weights"] = model(legacy=True).state_dict()
        legacy["optimizer"] = torch.optim.Adam(model(legacy=True).parameters()).state_dict()
        torch.save(legacy, split)
        try:
            train(args)
        except ValueError as error:
            assert "legacy checkpoint" in str(error)
        else:
            raise AssertionError("Legacy resume accepted without opt-in")
        args.allow_legacy_resume = True
        args.skip_eval = False
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            train(args)
        assert len(caught) == 1 and "unverified" in str(caught[0].message)
        args.seed = 12
        try:
            train(args)
        except ValueError as error:
            assert "configuration mismatch" in str(error)
        else:
            raise AssertionError("Known legacy metadata mismatch accepted")


if __name__ == "__main__":
    main()

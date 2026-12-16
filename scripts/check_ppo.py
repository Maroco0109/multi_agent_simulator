"""Optional Torch checks. Run with the same isolated interpreter as ppo.py."""

import tempfile
from argparse import Namespace
from pathlib import Path

import torch
from ppo import advantages, distribution, model, train


def main():
    assert advantages([1.0], [0.5], 0.0) == [0.5]
    assert abs(advantages([1.0], [0.5], 1.0)[0] - 1.49) < 1e-6
    mask = torch.tensor([[True] + [False] * 6])
    dist, _ = distribution(model(), torch.zeros((1, 296)), mask)
    assert dist.probs.tolist() == [[1.0] + [0.0] * 6]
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


if __name__ == "__main__":
    main()

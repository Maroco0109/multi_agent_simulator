"""Check MLX-LM adapter portability and compare choices on the same frozen P inputs."""

import argparse
import json
import re
from collections import Counter

from llm_frozen import Monitor
from llm_model import MANIFEST, MODEL, FrozenModel, sha256, verify_files
from llm_sft import fingerprints, read_state
from llm_splits import BASE, load_panel

from mas_sandbox.policies.llm_scores import check_reload, score


def compare_inputs(policy, panel, source, monitor):
    """Fixed inputs only. Do not simulate new trajectories or read V outcomes."""
    before, after = Counter(), Counter()
    changed = 0
    available = Counter()
    for key, row in panel.items():
        record = json.loads((source / f"{key}.json").read_text())
        if any(record[field] != row[field] for field in ("episode_id", "seat", "layout_hash")):
            raise ValueError("not an approved P trajectory")
        for d in record["decisions"]:
            monitor.sample()
            labels = tuple(d["labels"])
            original = score(d["logits"], labels).label
            if d["label"] != original:
                raise ValueError("inconsistent P baseline")
            current = score(policy(d["tokens"]), labels).label
            before[str(original)] += 1
            after[str(current)] += 1
            available.update(map(str, labels))
            changed += original != current
    return dict(
        n=before.total(),
        before=dict(before),
        after=dict(after),
        changed=changed,
        available=dict(available),
    )


def main(run_id):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", run_id):
        raise ValueError("invalid run ID")
    out = BASE / run_id
    monitor = Monitor(out)
    report = json.loads((out / "run.json").read_text())
    folder = out / f"step-{report['steps']:03d}"
    read_state(folder, sha256(out / "training.json"))
    if report["checkpoint"] != sha256(folder / "state.json") or report["outputs"] != fingerprints(
        out, ("training.json", "train.json", "validation.json")
    ):
        raise ValueError("SFT result mismatch")
    source = BASE / "llm03-v2"
    baseline = json.loads((source / "run.json").read_text())
    panel = load_panel(BASE / "llm01-v1", "pilot")
    verify_files(MODEL, MANIFEST["sha256"])
    model = FrozenModel()
    if model.ids != baseline["action_token_ids"] or baseline["identity"]["model"] != MANIFEST:
        raise ValueError("different model or tokenizer")
    from mlx_lm.tuner.utils import load_adapters

    load_adapters(model.model, str(folder))
    model.model.eval()
    model.model.freeze()
    mx = model.mx

    def policy(tokens):
        return (
            model.model(mx.array(tokens)[None])[0, -1, mx.array(model.ids)]
            .astype(mx.float32)
            .tolist()
        )

    # Use the saved final S logits to verify a standard inference-only adapter import.
    from llm_sft_data import load_training

    train = load_training(BASE / "llm04-v1", load_panel(BASE / "llm01-v1", "sft"), model.tokenizer)
    expected = json.loads((out / "train.json").read_text())["predictions"]
    error = 0.0
    for row, saved in zip(train, expected, strict=True):
        monitor.sample()
        if row["sample_id"] != saved["sample_id"]:
            raise ValueError("sample mismatch")
        error = max(error, check_reload(saved["logits"], policy(row["tokens"]), row["labels"]))
    comparison = compare_inputs(policy, panel, source, monitor)
    if comparison["before"] != baseline["summary"]["labels"]:
        raise ValueError("unexpected P distribution")
    monitor.sample(force=True)
    print(json.dumps(dict(portable_max_error=error, comparison=comparison), sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="llm05-v1")
    main(parser.parse_args().run_id)

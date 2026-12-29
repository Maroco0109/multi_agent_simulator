"""LLM-05: supervised LoRA with a disposable eight-case gate and atomic resume."""

import argparse
import gc
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from llm_frozen import Monitor
from llm_lora import ADAPTER, RATE, LoRA, evaluate, flat
from llm_model import CONFIG, MANIFEST, MODEL, sha256, verify_files, versions
from llm_sft_data import batches, load_training
from llm_sft_validation import validate
from llm_splits import BASE, PUBLIC, ROOT, load_panel, provenance, save
from llm_teacher import local_tokenizer

from mas_sandbox.policies.llm_scores import check_reload

SEED = 6101
PILOT_SEED = 6103
PILOT_STEPS = 16
STATE = ("adapter_config.json", "adapters.safetensors", "optimizer.safetensors")
TIMEOUT = 0.19029762293212116  # llm03-v2, 3 x warm P p95


class TrainingMonitor(Monitor):
    def sample(self, force=False):
        super().sample(force)
        if force and sum(p.stat().st_size for p in self.out.rglob("*") if p.is_file()) >= 2**31:
            raise RuntimeError("checkpoint budget exceeded")


def fingerprints(folder, names):
    result = {}
    for name in names:
        path = folder / name
        if path.resolve() != path.absolute() or not path.is_file():
            raise ValueError("missing or linked artifact")
        result[name] = sha256(path)
    return result


def identity():
    inputs = [
        PUBLIC,
        CONFIG / "llm04.json",
        CONFIG / "qwen.json",
        CONFIG / "requirements.txt",
        *(
            ROOT / "scripts" / f"llm_{key}.py"
            for key in (
                "lora",
                "sft",
                "sft_data",
                "sft_validation",
                "model",
                "frozen",
                "teacher",
                "splits",
                "resources",
            )
        ),
        ROOT / "configs/cooperation.toml",
        ROOT / "src/mas_sandbox/runner/llm_goal.py",
        *(
            ROOT / "src/mas_sandbox/policies" / f"llm_{name}.py"
            for name in ("scores", "goal", "prompt")
        ),
    ]
    return dict(
        schema="llm05.v1",
        seed=SEED,
        adapter=ADAPTER,
        learning_rate=RATE,
        timeout_s=TIMEOUT,
        packages=versions(),
        inputs=fingerprints(ROOT, [str(p.relative_to(ROOT)) for p in inputs]),
    )


def checkpoint(folder, model, history, contract):
    step = len(history)
    path = folder / f"step-{step:03d}"
    if path.exists():
        raise ValueError("checkpoint exists")
    with TemporaryDirectory(dir=folder, prefix=".writing-") as tmp:
        stage = Path(tmp)
        model.save_state(stage)
        save(stage / "adapter_config.json", ADAPTER)
        meta = dict(contract=contract, step=step, history=history, files=fingerprints(stage, STATE))
        save(stage / "state.json", meta)
        (stage / "complete").write_text(sha256(stage / "state.json"))
        stage.rename(path)
    return path


def read_state(path, contract):
    if path.resolve() != path.absolute() or (path / "complete").read_text() != sha256(
        path / "state.json"
    ):
        raise ValueError("incomplete or altered checkpoint")
    meta = json.loads((path / "state.json").read_text())
    if (
        meta["contract"] != contract
        or meta["files"] != fingerprints(path, STATE)
        or meta["step"] != len(meta["history"])
        or path.name != f"step-{meta['step']:03d}"
        or json.loads((path / "adapter_config.json").read_text()) != ADAPTER
    ):
        raise ValueError("checkpoint contract mismatch")
    return meta


def restore_latest(folder, model, contract):
    paths = sorted(folder.glob("step-[0-9][0-9][0-9]"))
    if not paths:
        return []
    path = paths[-1]
    meta = read_state(path, contract)
    model.restore(path, meta["step"])
    return meta["history"]


def compare(rows, before, after):
    errors = []
    for row, a, b in zip(rows, before["predictions"], after["predictions"], strict=True):
        if a["sample_id"] != row["sample_id"] or b["sample_id"] != row["sample_id"]:
            raise ValueError("sample order changed")
        errors.append(check_reload(a["logits"], b["logits"], row["labels"]))
    return max(errors)


def pilot(rows, monitor):
    # Independent smoke-test parameters. No optimizer state or weights are carried forward.
    model = LoRA(PILOT_SEED)
    eight = rows[:8]
    before = evaluate(model, eight, monitor)
    history = []
    for i in range(PILOT_STEPS):
        monitor.sample(force=True)
        offset = 4 * (i % 2)
        history.append(model.update(eight[offset : offset + 4]))
    after = evaluate(model, eight, monitor)
    if after["loss"] >= before["loss"] or history[-1]["delta"] <= 0:
        raise ValueError("eight-case overfit failed")
    with TemporaryDirectory() as tmp:
        path = checkpoint(Path(tmp).resolve(), model, history, "pilot")
        monitor.sample(force=True)
        continuous = model.update(eight[:4])
        weights = model.weights()
        moments = flat(model.optimizer.state)
        read_state(path, "pilot")
        model.restore(path, PILOT_STEPS)
        error = compare(eight, after, evaluate(model, eight, monitor))
        monitor.sample(force=True)
        resumed = model.update(eight[:4])
        if continuous != resumed:
            raise ValueError("resumed update mismatch")
        for old, new in ((weights, model.weights()), (moments, flat(model.optimizer.state))):
            if old.keys() != new.keys() or any(
                not model.mx.array_equal(old[k], new[k]).item() for k in old
            ):
                raise ValueError("restored optimizer or weights diverged")
    return dict(
        seed=PILOT_SEED,
        before=before,
        after=after,
        history=history,
        reload_error=error,
        next_update=resumed,
    )


def release(mx):
    gc.collect()
    mx.clear_cache()


def prepare(out, rows, order, config, monitor):
    import mlx.core as mx

    monitor.sample(force=True)
    probe = pilot(rows, monitor)
    release(mx)
    save(out / "pilot.json", probe)
    print("8-case loss", probe["before"]["loss"], "->", probe["after"]["loss"], flush=True)
    spec = dict(
        identity=config,
        source=provenance(),
        order=order,
        seed=SEED,
        pilot_hash=sha256(out / "pilot.json"),
        samples=[r["sample_id"] for r in rows],
    )
    save(out / "training.json", spec)


def train(out, rows, order, contract, model, monitor, stop_after):
    history = restore_latest(out, model, contract)
    if len(history) > len(order) or (stop_after and not len(history) < stop_after <= len(order)):
        raise ValueError("invalid cursor")
    print("resume step", len(history), "of", len(order), flush=True)
    for i in range(len(history), len(order)):
        monitor.sample(force=True)
        step = i + 1
        record = model.update([rows[index] for index in order[i]])
        if record["step"] != step:
            raise ValueError("step mismatch")
        history.append(record)
        if step % 20 == 0 or step in (stop_after, len(order)):
            checkpoint(out, model, history, contract)
            print("committed step", step, "loss", record["loss"], flush=True)
        if step == stop_after:
            return False
    if not history or history[-1]["delta"] <= 0 or not any(x["grad_norm"] > 0 for x in history):
        raise ValueError("no adapter update")
    return True


def main(run_id, resume=False, check=False, stop_after=None):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", run_id):
        raise ValueError("invalid run ID")
    out = BASE / run_id
    if out.resolve() != out.absolute() or out.exists() != (resume or check):
        raise ValueError("linked, missing or existing run")
    if resume and (out / "run.json").exists():
        raise ValueError("completed run")
    monitor = TrainingMonitor(out)
    verify_files(MODEL, MANIFEST["sha256"])
    config = identity()
    panel = load_panel(BASE / "llm01-v1", "sft")

    rows = load_training(BASE / "llm04-v1", panel, local_tokenizer())
    order = batches(rows, SEED)
    if stop_after is not None and (check or not 0 < stop_after <= len(order)):
        raise ValueError("invalid stop step")
    if not (resume or check):
        with TemporaryDirectory(dir=BASE, prefix=".sft-pilot-") as tmp:
            staging = Path(tmp)
            prepare(staging, rows, order, config, monitor)
            staging.rename(out)
    spec = json.loads((out / "training.json").read_text())
    if (
        spec["identity"] != config
        or spec["order"] != order
        or spec["samples"] != [r["sample_id"] for r in rows]
        or sha256(out / "pilot.json") != spec["pilot_hash"]
    ):
        raise ValueError("training manifest mismatch")
    contract = sha256(out / "training.json")
    monitor.sample(force=True)
    model = LoRA(SEED)
    shapes = {k: list(v.shape) for k, v in model.initial.items()}
    print("trainable", sum(v.size for v in model.initial.values()), sorted(shapes), flush=True)
    path = out / f"step-{len(order):03d}"
    if check:
        report = json.loads((out / "run.json").read_text())
        if report["outputs"] != fingerprints(
            out, ("training.json", "train.json", "validation.json")
        ):
            raise ValueError("altered run")
        read_state(path, contract)
        if report["checkpoint"] != sha256(path / "state.json"):
            raise ValueError("altered final checkpoint")
        model.restore(path, len(order))
        expected = json.loads((out / "train.json").read_text())
        error = compare(rows, expected, evaluate(model, rows, monitor))
        monitor.sample(force=True)
        print("verified full S reload; maximum error", error)
        return
    if not train(out, rows, order, contract, model, monitor, stop_after):
        save(
            out / f"paused-{stop_after:03d}.json",
            dict(
                resources=monitor.samples,
                seconds=monotonic() - monitor.start,
                mlx_peak_bytes=model.mx.get_peak_memory(),
            ),
        )
        return
    training = evaluate(model, rows, monitor)
    mx = model.mx
    del model
    release(mx)
    monitor.sample(force=True)
    model = LoRA(SEED)
    read_state(path, contract)
    model.restore(path, len(order))
    drift = compare(
        rows[:8], dict(predictions=training["predictions"][:8]), evaluate(model, rows[:8], monitor)
    )
    verify_files(MODEL, MANIFEST["sha256"])
    monitor.sample(force=True)
    # V is only opened at the pre-registered final step. Rechecks use S only.
    checkpoint_hash = sha256(path / "state.json")
    if not (out / "validation.json").exists():
        validation = validate(model, monitor, TIMEOUT)
        with TemporaryDirectory(dir=out) as tmp:
            staged = Path(tmp) / "validation.json"
            save(staged, dict(checkpoint=checkpoint_hash, result=validation))
            staged.rename(out / "validation.json")
    else:
        cached = json.loads((out / "validation.json").read_text())
        if cached["checkpoint"] != checkpoint_hash:
            raise ValueError("stale V results")
        validation = cached["result"]
    monitor.sample(force=True)
    if not (out / "train.json").exists():
        save(out / "train.json", training)
    elif json.loads((out / "train.json").read_text()) != training:
        raise ValueError("training results changed")
    summary = dict(
        steps=len(order),
        shapes=shapes,
        parameters=sum(v.size for v in model.initial.values()),
        train_loss=training["loss"],
        train_accuracy=training["accuracy"],
        majority=sum(r["label"] == 1 for r in rows) / len(rows),
        validation={k: v for k, v in validation.items() if k != "records"},
        delta=model.delta(),
        reload_error=drift,
        checkpoint=sha256(path / "state.json"),
        outputs=fingerprints(out, ("training.json", "train.json", "validation.json")),
        seconds=monotonic() - monitor.start,
        resources=monitor.samples,
        mlx_peak_bytes=mx.get_peak_memory(),
    )
    save(out / "run.json", summary)
    print("SFT complete", training["loss"], training["accuracy"], summary["validation"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="llm05-v1")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--resume", action="store_true")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--stop-after", type=int)
    args = parser.parse_args()
    main(args.run_id, args.resume, args.check, args.stop_after)

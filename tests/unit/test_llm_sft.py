"""Exercise the SFT contract and checkpoint boundaries without MLX, model files or V."""

import math
from types import SimpleNamespace

import pytest


@pytest.fixture
def sft(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_sft

    return llm_sft


class Dummy:
    def __init__(self):
        self.cursor = 0
        self.actions = []

    def save_state(self, path):
        for name in ("adapters", "optimizer"):
            (path / f"{name}.safetensors").write_text(str(self.cursor))

    def restore(self, path, step):
        assert (path / "optimizer.safetensors").read_text() == str(step)
        self.cursor = step

    def update(self, rows):
        self.cursor += 1
        self.actions.extend(rows)
        return dict(step=self.cursor, delta=self.cursor, grad_norm=1.0, loss=0.1)


def test_pause_and_resume_never_repeats_incomplete_batch(sft, tmp_path):
    monitor = SimpleNamespace(sample=lambda force: None)
    rows = list(range(9))
    order = [[0, 1, 2, 3], [4, 5, 6, 7], [8]]
    first = Dummy()
    assert not sft.train(tmp_path, rows, order, "run", first, monitor, 1)
    assert first.actions == rows[:4]
    resumed = Dummy()
    assert sft.train(tmp_path, rows, order, "run", resumed, monitor, None)
    assert resumed.actions == rows[4:]
    meta = sft.read_state(tmp_path / "step-003", "run")
    assert [r["step"] for r in meta["history"]] == [1, 2, 3]
    with pytest.raises(ValueError, match="contract"):
        sft.restore_latest(tmp_path, Dummy(), "other")


@pytest.mark.parametrize(
    "artifact",
    [
        "adapters.safetensors",
        "optimizer.safetensors",
        "adapter_config.json",
        "state.json",
        "complete",
    ],
)
def test_checkpoint_tampering_fails_before_restore(sft, tmp_path, artifact):
    model = Dummy()
    saved = sft.checkpoint(tmp_path, model, [model.update([1])], "run")
    (saved / artifact).write_text("edited")
    with pytest.raises(ValueError):
        sft.restore_latest(tmp_path, Dummy(), "run")


def test_write_failure_preserves_previous_committed_step(sft, tmp_path, monkeypatch):
    model = Dummy()
    hist = [model.update([1])]
    sft.checkpoint(tmp_path, model, hist, "a")
    hist.append(model.update([2]))

    def fail(path):
        (path / "adapters.safetensors").touch()
        raise OSError("interrupted")

    monkeypatch.setattr(model, "save_state", fail)
    with pytest.raises(OSError):
        sft.checkpoint(tmp_path, model, hist, "a")
    assert [p.name for p in tmp_path.iterdir()] == ["step-001"]
    assert sft.restore_latest(tmp_path, Dummy(), "a") == hist[:1]


def test_recheck_verifies_order_and_masked_logits(sft):
    rows = [dict(sample_id="a", labels=(0, 2))]
    a = dict(predictions=[dict(sample_id="a", logits=[1, 2, 3, 4])])
    assert sft.compare(rows, a, a) == 0
    for key, values in [("a", [1, 9, 3, 4]), ("b", [1, 2, 3, 4])]:
        b = dict(predictions=[dict(sample_id=key, logits=values)])
        with pytest.raises(ValueError):
            sft.compare(rows, a, b)


def test_adapters_are_qv_only_and_missing_gradient_rejected(sft):
    import llm_lora

    expected = {
        f"model.layers.{n}.self_attn.{p}_proj.lora_{m}"
        for n in range(20, 24)
        for p in ("q", "v")
        for m in ("a", "b")
    }
    llm_lora.check_keys(expected)
    with pytest.raises(ValueError):
        llm_lora.check_keys(expected | {"model.embed_tokens.weight"})
    with pytest.raises(ValueError):
        llm_lora.check_keys(sorted(expected)[1:])


def test_loss_normalizes_only_legal_response_digits(sft):
    class Vector(tuple):
        def __getitem__(self, key):
            if isinstance(key, tuple):
                return [self[n] for n in key]
            return super().__getitem__(key)

    mx = SimpleNamespace(array=tuple, logsumexp=lambda xs: math.log(sum(math.exp(x) for x in xs)))
    trainer = SimpleNamespace(mx=mx, logits=lambda model, tokens: Vector([2, 10000, 2, 3]))
    row = dict(tokens=[5, 6], labels=(0, 2), label=2)
    assert sft.LoRA.loss(trainer, None, row) == pytest.approx(math.log(2))


def test_same_inputs_comparison_and_layout_check(sft, tmp_path):
    import json

    from llm_sft_compare import compare_inputs

    monitor = SimpleNamespace(sample=lambda: None)
    row = dict(episode_id="L6-P001", seat="A", layout_hash="fixture")
    decision = dict(labels=[0, 1, 2], logits=[1, 2, 0, 99], label=1, tokens=[123])
    stored = tmp_path / "L6-P001.json"
    stored.write_text(json.dumps(dict(**row, decisions=[decision])))

    def policy(tokens):
        assert tokens == [123]
        return [0, 1, 3, 99]

    panel = {"L6-P001": row}
    result = compare_inputs(policy, panel, tmp_path, monitor)
    assert result["changed"] == 1 and result["before"] == {"1": 1} and result["after"] == {"2": 1}
    row["layout_hash"] = "different"
    with pytest.raises(ValueError, match="approved P"):
        compare_inputs(policy, panel, tmp_path, monitor)

"""LLM-05: train only Q/V LoRA tensors; keep MLX out of the base CI environment."""

import math
from collections import Counter
from statistics import fmean

from llm_model import FrozenModel

from mas_sandbox.policies.llm_scores import score

ADAPTER = dict(
    fine_tune_type="lora",
    num_layers=4,
    lora_parameters=dict(
        rank=4, scale=1.0, dropout=0.0, keys=["self_attn.q_proj", "self_attn.v_proj"]
    ),
)
RATE = 0.0001


def allowed_names():
    return {
        f"model.layers.{i}.{projection}.lora_{factor}"
        for i in range(20, 24)
        for projection in ADAPTER["lora_parameters"]["keys"]
        for factor in ("a", "b")
    }


def check_keys(values):
    if set(values) != allowed_names():
        raise ValueError("unexpected or missing LoRA parameters")


def flat(tree):
    from mlx.utils import tree_flatten

    return dict(tree_flatten(tree))


class LoRA(FrozenModel):
    def __init__(self, seed):
        super().__init__()
        import mlx.nn as nn
        import mlx.optimizers as optim
        from mlx_lm.tuner.utils import linear_to_lora_layers

        self.mx.random.seed(seed)
        linear_to_lora_layers(self.model, ADAPTER["num_layers"], ADAPTER["lora_parameters"])
        self.model.eval()  # No dropout. Autodiff only sees the unfrozen adapter.
        self.initial = self.weights()
        self.mx.eval(self.initial)
        self.base = {
            k: v for k, v in flat(self.model.parameters()).items() if k not in self.initial
        }
        self.optimizer = optim.Adam(learning_rate=RATE)
        self.gradient = nn.value_and_grad(self.model, self.loss)

    def weights(self):
        result = flat(self.model.trainable_parameters())
        check_keys(result)
        return result

    def check_base(self):
        current = flat(self.model.parameters())
        if set(current) != self.base.keys() | allowed_names() or any(
            current[name] is not tensor for name, tensor in self.base.items()
        ):
            raise ValueError("base parameters changed")

    def logits(self, model, tokens):
        mx = self.mx
        return model(mx.array(tokens)[None])[0, -1, mx.array(self.ids)].astype(mx.float32)

    def loss(self, model, row):
        # No padding, no prompt-token loss, no normalization over masked actions.
        logits = self.logits(model, row["tokens"])
        legal = logits[self.mx.array(row["labels"])]
        return self.mx.logsumexp(legal) - logits[row["label"]]

    def norm(self, values):
        mx = self.mx
        norm = mx.sqrt(sum(mx.sum(mx.square(x.astype(mx.float32))) for x in values)).item()
        if not math.isfinite(norm):
            raise ValueError("nonfinite tensor norm")
        return norm

    def delta(self):
        return self.norm(v - self.initial[k] for k, v in self.weights().items())

    def update(self, rows):
        from mlx.utils import tree_map

        if not 1 <= len(rows) <= 4:
            raise ValueError("expected 1..4 microbatches")
        losses = []
        total = None
        for row in rows:
            loss, grads = self.gradient(self.model, row)
            check_keys(flat(grads))
            self.mx.eval(loss, grads)
            losses.append(loss.item())
            total = grads if total is None else tree_map(lambda x, y: x + y, total, grads)
        if not all(math.isfinite(loss) for loss in losses):
            raise ValueError("nonfinite loss")
        average = tree_map(lambda x: x / len(rows), total)
        grad_norm = self.norm(flat(average).values())
        self.optimizer.update(self.model, average)
        self.mx.eval(self.model.trainable_parameters(), self.optimizer.state)
        self.check_base()
        return dict(
            step=self.optimizer.step.item(),
            loss=fmean(losses),
            grad_norm=grad_norm,
            delta=self.delta(),
            n=len(rows),
            labels=dict(Counter(str(r["label"]) for r in rows)),
        )

    def save_state(self, folder):
        self.mx.save_safetensors(str(folder / "adapters.safetensors"), self.weights())
        state = flat(self.optimizer.state)
        state["rng"] = self.mx.random.state[0]
        self.mx.save_safetensors(str(folder / "optimizer.safetensors"), state)

    def restore(self, folder, step):
        from mlx.utils import tree_unflatten

        mx = self.mx
        tensors = mx.load(str(folder / "adapters.safetensors"))
        check_keys(tensors)
        for key, tensor in tensors.items():
            if tensor.shape != self.initial[key].shape or tensor.dtype != self.initial[key].dtype:
                raise ValueError("adapter shape or precision mismatch")
        self.model.load_weights(list(tensors.items()), strict=False)
        state = mx.load(str(folder / "optimizer.safetensors"))
        # Only adapter initialization draws from MLX. Re-seeding and rebuilding the
        # same layers must reproduce the saved key (dropout is zero).
        if not mx.array_equal(mx.random.state[0], state.pop("rng")).item():
            raise ValueError("MLX random state mismatch")
        self.optimizer.state = tree_unflatten(list(state.items()))
        mx.eval(self.weights(), self.optimizer.state)
        if self.optimizer.step.item() != step:
            raise ValueError("optimizer step mismatch")
        self.check_base()
        self.delta()


def evaluate(model, rows, monitor):
    predictions = []
    losses = []
    for row in rows:
        monitor.sample()
        logits = model.logits(model.model, row["tokens"]).tolist()
        result = score(logits, row["labels"])
        target = row["label"]
        peak = max(logits[k] for k in row["labels"])
        losses.append(
            peak - logits[target] + math.log(sum(math.exp(logits[k] - peak) for k in row["labels"]))
        )
        predictions.append(
            dict(
                sample_id=row["sample_id"],
                logits=logits,
                label=result.label,
                teacher=target,
                probability=result.probabilities[target],
            )
        )
    return dict(
        loss=fmean(losses),
        accuracy=fmean(r["label"] == r["teacher"] for r in predictions),
        predictions=predictions,
    )

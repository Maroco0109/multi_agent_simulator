"""One disposable, on-policy MLX RLOO update from the verified SFT adapter."""

import hashlib
import math

from llm_lora import LoRA, check_keys, flat
from llm_rloo import GROUP_SIZE, advantages, objective, sample
from llm_sft import SEED

from mas_sandbox.policies.llm_scores import score
from mas_sandbox.telemetry.cooperation_log import digest

RATE = 1e-5
MAX_DRIFT = 0.001


def check_logp(stored, recomputed):
    drift = abs(stored - recomputed)
    if not math.isfinite(drift) or drift > MAX_DRIFT:
        raise ValueError("off-policy log probability")
    return drift


def update(model, group, monitor):
    if group["version"] != model.version or model.delta() != 0:
        raise ValueError("stale policy")
    branches = group["branches"]
    rewards = [b["reward"] for b in branches]
    weights = advantages(rewards)
    if not any(weights):
        return dict(step=0, grad_norm=0.0, delta=0.0, loss=0.0)
    from mlx.utils import tree_map

    total = None
    drift = 0.0
    logs = []
    for weight, branch in zip(weights, branches, strict=True):
        trajectory = []
        for d in branch["decisions"]:
            monitor.sample()
            label, logp, _ = sample(d["logits"], d["labels"], d["draw"])
            if label != d["label"]:
                raise ValueError("recorded action does not match the draw")
            check_logp(d["log_probability"], logp)
            loss, grads = model.gradient(model.model, d)
            check_keys(flat(grads))
            model.mx.eval(loss, grads)
            trajectory.append(-loss.item())
            drift = max(drift, check_logp(d["log_probability"], trajectory[-1]))
            scaled = tree_map(lambda x, w=weight: x * (w / GROUP_SIZE), grads)
            total = scaled if total is None else tree_map(lambda x, y: x + y, total, scaled)
            model.mx.eval(total)
        if not trajectory:
            raise ValueError("missing decisions in mixed group")
        logs.append(trajectory)

    loss = objective(rewards, logs)
    norm = model.norm(flat(total).values())
    monitor.sample(force=True)
    if norm:
        clipped = tree_map(lambda x: x / max(1.0, norm), total)
        model.optimizer.update(model.model, clipped)
        model.mx.eval(model.model.trainable_parameters(), model.optimizer.state)
    model.check_base()
    after = []
    for branch in branches:
        for d in branch["decisions"]:
            monitor.sample()
            logits = model.logits(model.model, d["tokens"]).tolist()
            probability = score(logits, d["labels"]).probabilities[d["label"]]
            after.append(
                dict(
                    branch=branch["branch"], tick=d["tick"], logits=logits, probability=probability
                )
            )
    tensors = hashlib.sha256()
    for name, tensor in sorted(model.weights().items()):
        tensors.update(name.encode())
        tensors.update(memoryview(tensor.astype(model.mx.float32)).tobytes())
    return dict(
        episode_id=group["episode_id"],
        step=model.optimizer.step.item() if norm else 0,
        loss=loss,
        grad_norm=norm,
        clipped_norm=min(1.0, norm),
        delta=model.delta(),
        max_logp_error=drift,
        backward_calls=len(after),
        after=after,
        adapter_hash=tensors.hexdigest(),
    )


class PilotPolicy(LoRA):
    def __init__(self, folder, version):
        super().__init__(SEED)
        import mlx.optimizers as optim

        tensors = self.mx.load(str(folder / "adapters.safetensors"))
        check_keys(tensors)
        for name, tensor in tensors.items():
            if tensor.shape != self.initial[name].shape or tensor.dtype != self.initial[name].dtype:
                raise ValueError("adapter shape or precision mismatch")
        self.model.load_weights(list(tensors.items()), strict=False)
        self.initial = self.weights()
        self.mx.eval(self.initial)
        self.optimizer = optim.Adam(learning_rate=RATE)
        self.version = version
        self.check_base()

    def draw(self, prompt, number):
        tokens, logits = self.infer(prompt.text)
        mx = self.mx
        values = mx.array(logits, dtype=mx.float32)
        log_probs = values - mx.logsumexp(values[mx.array(prompt.labels)])
        label, _, probabilities = sample(log_probs.tolist(), prompt.labels, number)
        return dict(
            prompt_hash=digest(prompt.text),
            tokens=tokens,
            labels=list(prompt.labels),
            logits=logits,
            label=label,
            log_probability=log_probs[label].item(),
            probabilities=list(probabilities),
            draw=number,
        )

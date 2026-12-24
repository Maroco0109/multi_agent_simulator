"""LLM-06.3: physical direction distributions under alternate output encodings."""

import math

from llm_model import encode, render
from llm_policy_gradient import PilotPolicy
from llm_rloo import sample

from mas_sandbox.policies.llm_prompt import TOKEN_LIMIT
from mas_sandbox.policies.llm_scores import score
from mas_sandbox.telemetry.cooperation_log import digest

COMPASS = "NESW"
ARMS = ("raw", "cycle", "letters", "uniform")


def average(logits_by_shift, labels):
    """Mask each prompt separately, undo its permutation, then average probabilities."""
    aligned = []
    for shift, logits in zip(range(4), logits_by_shift, strict=True):
        mask = tuple((d + shift) % 4 for d in labels)
        probs = score(logits, mask).probabilities
        aligned.append([probs[(d + shift) % 4] for d in range(4)])
    return tuple(math.fsum(values) / 4 for values in zip(*aligned, strict=True))


def menus(prompt):
    prefix, sep, tail = prompt.text.rpartition("\nAllowed ")
    if not sep or "Choose one allowed digit." not in prefix:
        raise ValueError("unexpected carry template")

    def digits(shift):
        menu = " ".join(f"{(d + shift) % 4}:{COMPASS[d]}" for d in prompt.labels)
        return menu + "\nDirection:"

    if digits(0) != tail:
        raise ValueError("invalid carry menu")
    return [prefix + sep + digits(s) for s in range(4)]


def letters(prompt):
    prefix, _, _ = menus(prompt)[0].rpartition("\nAllowed ")
    prefix = prefix.replace("Choose one allowed digit.", "Choose one allowed direction letter.")
    return prefix + "\nAllowed " + " ".join(COMPASS[d] for d in prompt.labels) + "\nDirection:"


def letter_ids(tokenizer, text):
    prefix = render(tokenizer, text)
    tokens = encode(tokenizer, prefix)
    if not 0 < len(tokens) <= TOKEN_LIMIT:
        raise ValueError("invalid letter prompt length")
    ids = []
    for ch in COMPASS:
        full = encode(tokenizer, prefix + ch)
        if full[:-1] != tokens:
            raise ValueError("direction letter is not a single continuation token")
        ids.append(full[-1])
    if len(set(ids)) != 4:
        raise ValueError("ambiguous direction tokens")
    return tokens, ids


class DirectionPolicy(PilotPolicy):
    """Reuse frozen M3 goal selection. Differentiate only the cycle policy."""

    def logits(self, model, tokens):
        if not isinstance(tokens, dict):
            return super().logits(model, tokens)
        mx = self.mx
        aligned = []
        for shift, ids in zip(range(4), tokens["inputs"], strict=True):
            logits = super().logits(model, ids)
            physical = logits[mx.array([(d + shift) % 4 for d in range(4)])]
            aligned.append(physical - mx.logsumexp(physical[mx.array(tokens["legal"])]))
        # The inherited loss normalizes on legal actions only. Taking the log
        # AFTER the mixture keeps the gradient on the sampled physical policy.
        return mx.logsumexp(mx.stack(aligned), axis=0) - math.log(4)


class Selector:
    def __init__(self, policy, arm):
        if arm not in ARMS:
            raise ValueError("unknown arm")
        self.policy = policy
        self.arm = arm
        self.count_tokens = policy.count_tokens
        self.infer = policy.infer
        self.version = policy.version

    def draw(self, prompt, number):
        model = self.policy
        labels = prompt.labels
        if self.arm == "raw":
            record = model.draw(prompt, number)
            record["log_probability"] = math.log(record["probabilities"][record["label"]])
            return record
        extra = {}
        text = prompt.text
        if self.arm == "cycle":
            inputs, values = zip(*(model.infer(t) for t in menus(prompt)), strict=True)
            tokens = dict(inputs=list(inputs), legal=list(labels))
            probs = average(values, labels)
            logits = [math.log(p) if d in labels else 0.0 for d, p in enumerate(probs)]
            extra["digit_logits"] = list(values)
        elif self.arm == "letters":
            text = letters(prompt)
            tokens, ids = letter_ids(model.tokenizer, text)
            mx = model.mx
            logits = (
                model.model(mx.array(tokens)[None])[0, -1, mx.array(ids)]
                .astype(mx.float32)
                .tolist()
            )
            extra["letter_ids"] = ids
        else:
            tokens = []
            logits = [0.0] * 4
        label, logp, probs = sample(logits, labels, number)
        return dict(
            prompt_hash=digest(text),
            tokens=tokens,
            logits=logits,
            labels=list(labels),
            label=label,
            log_probability=logp,
            probabilities=list(probs),
            draw=number,
            **extra,
        )

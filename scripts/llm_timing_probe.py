"""Score all eligible observations without making reward or timing information available."""

from time import perf_counter

from llm_causal_rollout import collect
from llm_debias_policy import average, menus
from llm_frozen import predict
from llm_rollout import TechnicalFailure
from llm_sft import TIMEOUT
from llm_timing_observations import recover

from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.policies.llm_prompt import TOKEN_LIMIT
from mas_sandbox.policies.llm_scores import score
from mas_sandbox.telemetry.cooperation_log import digest


def probe(model, prompt, times):
    """Use the zero-shift forward pass for both the raw and the cycle policy."""
    start = perf_counter()
    inputs, logits = [], []
    for text in menus(prompt):
        tokens, values = model.infer(text)
        if not 0 < len(tokens) <= TOKEN_LIMIT:
            raise TechnicalFailure("direction token budget exceeded")
        inputs.append(tokens)
        logits.append(values)
    raw = score(logits[0], prompt.labels).probabilities
    cycle = average(logits, prompt.labels)
    elapsed = perf_counter() - start
    times["direction"].append(elapsed)
    times["direction_tokens"] += sum(map(len, inputs))
    if elapsed > TIMEOUT:
        raise TechnicalFailure("direction timeout")
    return dict(
        prompt_hash=digest(prompt.text),
        input_hash=digest(inputs),
        logits=logits,
        raw=list(raw),
        cycle=list(cycle),
    )


def measure(model, monitor, args, row, reference, times):
    def select(prompt):
        record = predict(model, prompt)
        times["goal"].append(record["seconds"])
        size = len(record["tokens"])
        times["goal_tokens"] += size
        if not 0 < size <= TOKEN_LIMIT or record["seconds"] > TIMEOUT:
            raise TechnicalFailure("goal budget exceeded")
        return Choice(record["label"], record["log_probability"])

    group = collect(args, row, model.version, select, model.count_tokens, monitor.sample)
    group["goal_tokens"] = times["goal_tokens"]
    if reference is not None and group != reference:
        raise ValueError("LLM-06.4 trajectory or fork changed")
    prompts = recover(args, group, model.count_tokens)
    for state, prompt in zip(group["states"], prompts, strict=True):
        monitor.sample()
        state.update(probe(model, prompt, times))
    if model.delta() != 0:
        raise ValueError("M3 adapter changed")
    return group


def checked_group(model, monitor, args, row, reference, errors):
    for attempt in (1, 2):
        times = dict(goal=[], direction=[], goal_tokens=0, direction_tokens=0)
        try:
            group = measure(model, monitor, args, row, reference, times)
        except TechnicalFailure as exc:
            errors.append(
                dict(episode_id=row["episode_id"], attempt=attempt, reason=str(exc), timings=times)
            )
            if attempt == 2:
                raise
        else:
            return group, times

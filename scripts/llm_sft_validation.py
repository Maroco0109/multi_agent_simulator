"""Final-only validation on V: teacher accuracy and paired autonomous delivery."""

import json
from collections import Counter
from dataclasses import asdict
from math import isfinite
from time import perf_counter

from llm_frozen import ROOT, distribution, predict, world
from llm_splits import BASE, load_panel
from llm_teacher import BY_GOAL

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.runner.llm_goal import simulate
from mas_sandbox.scenarios.cooperation import load_cooperation_config
from mas_sandbox.telemetry.cooperation_log import digest, event


def _audit(row, frames, opportunities):
    decisions = []
    for op in opportunities:
        decisions.append(
            dict(
                sample_id=digest(
                    dict(episode_id=row["episode_id"], agent_id=row["seat"], tick=op.tick)
                ),
                tick=op.tick,
                event=op.event,
                prompt_hash=digest(op.prompt.text) if op.prompt is not None else None,
                labels=list(op.labels),
                executed=json.loads(
                    canonical_json(asdict(frames[op.tick - 1].decisions[row["seat"]]))
                ),
                fallback=op.fallback,
                proposed=op.proposed,
            )
        )
    chain = digest((row["episode_id"], row["seat"], row["layout_hash"]))
    for tick, frame in enumerate(frames, 1):
        chain = event(frame, tick, row["episode_id"], chain)["checksum"]
    return dict(
        reason=frames[-1].state.reason,
        ticks=len(frames),
        checksum=chain,
        decisions=decisions,
    )


def validate(model, monitor, timeout_s):
    """Evaluate frozen final adapter once on the approved V panel, without writing data."""
    if not isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("positive finite timeout required")
    panel = load_panel(BASE / "llm01-v1", "validation")
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    records = []
    confusion = {str(i): {str(j): 0 for j in range(4)} for i in range(4)}
    errors = Counter()
    frequencies = Counter()
    latencies = []
    teacher_skipped = 0
    for row in panel.values():
        monitor.sample()
        args = world(config, panel, row)
        reference_frames, reference_agent = simulate(*args, None, count_tokens=model.count_tokens)
        reference = _audit(row, reference_frames, reference_agent.opportunities)
        for op, decision in zip(reference_agent.opportunities, reference["decisions"], strict=True):
            label = BY_GOAL.get(decision["executed"]["goal"])
            if op.prompt is None or label not in op.labels:
                teacher_skipped += 1
                continue
            monitor.sample()
            pred = predict(model, op.prompt)
            decision.update(teacher=label, prediction=pred["label"])
            confusion[str(label)][str(pred["label"])] += 1

        attempts = []

        def select(prompt, attempts=attempts):
            monitor.sample()
            start = perf_counter()
            try:
                pred = predict(model, prompt)
            except TimeoutError:
                attempts.append(dict(seconds=perf_counter() - start))
                raise
            attempts.append(
                dict(
                    seconds=pred["seconds"],
                    prediction=pred["label"],
                    probabilities=pred["probabilities"],
                )
            )
            if pred["seconds"] > timeout_s:
                raise TimeoutError("validation inference exceeded budget")
            return Choice(pred["label"], pred["log_probability"])

        live_frames, live_agent = simulate(*args, select, count_tokens=model.count_tokens)
        live = _audit(row, live_frames, live_agent.opportunities)
        prediction_records = iter(attempts)
        for op, decision in zip(live_agent.opportunities, live["decisions"], strict=True):
            if op.prompt is not None:
                attempt = next(prediction_records)
                decision.update(attempt)
                latencies.append(attempt["seconds"])
            if op.fallback:
                errors[op.fallback] += 1
            elif op.proposed is not None:
                frequencies[str(op.proposed)] += 1
        if next(prediction_records, None) is not None:
            raise ValueError("unmatched live prediction")
        records.append(
            dict(
                episode_id=row["episode_id"],
                seat=row["seat"],
                layout_hash=row["layout_hash"],
                reference=reference,
                live=live,
            )
        )

    teacher_n = sum(sum(values.values()) for values in confusion.values())
    correct = sum(values[label] for label, values in confusion.items())
    gather_n = sum(confusion["1"].values())
    wins = losses = ties = 0
    for record in records:
        live_win = record["live"]["reason"] == "DELIVERED"
        ref_win = record["reference"]["reason"] == "DELIVERED"
        wins += live_win and not ref_win
        losses += ref_win and not live_win
        ties += live_win == ref_win
    return dict(
        games=len(records),
        teacher=dict(
            n=teacher_n,
            skipped=teacher_skipped,
            correct=correct,
            accuracy=correct / teacher_n if teacher_n else None,
            gather_accuracy=gather_n / teacher_n if teacher_n else None,
            confusion=confusion,
        ),
        live=dict(
            delivered=sum(r["live"]["reason"] == "DELIVERED" for r in records),
            no_choice=sum(not r["live"]["decisions"] for r in records),
            opportunities=sum(len(r["live"]["decisions"]) for r in records),
            choices=dict(frequencies),
            fallbacks=dict(errors),
            latency_s=distribution(latencies) if latencies else None,
            timeout_s=timeout_s,
        ),
        reference=dict(
            delivered=sum(r["reference"]["reason"] == "DELIVERED" for r in records),
            no_choice=sum(not r["reference"]["decisions"] for r in records),
        ),
        paired=dict(wins=wins, losses=losses, ties=ties),
        records=records,
    )

"""LLM-04: extract the designated seat's verified rule decisions from S only."""

import json
import os
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from llm_model import MANIFEST, MODEL, encode, render, token_ids, verify_files
from llm_splits import require_member

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.policies.llm_goal import Choice, GoalAgent
from mas_sandbox.policies.llm_prompt import GOALS
from mas_sandbox.scenarios.cooperation_maps import generate_world
from mas_sandbox.telemetry.cooperation_log import digest
from mas_sandbox.telemetry.recorder import record_cooperation

BY_GOAL = {name: label for label, name in GOALS.items()}


def local_tokenizer():
    verify_files(MODEL, MANIFEST["sha256"])
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    from mlx_lm.utils import load_tokenizer

    return load_tokenizer(MODEL, {"local_files_only": True, "trust_remote_code": False})


def replay_teacher(run, config, seat, tokenizer):
    """Replay one decision at a time on B's trajectory, without imposing five-tick holds."""
    agent = GoalAgent(
        run.spec.seed,
        config.bid_ticks,
        config.lease_ticks,
        None,
        lambda text: len(encode(tokenizer, render(tokenizer, text))),
    )
    for frame in run.frames:
        if frame.departures:
            raise ValueError("unexpected S departure")
        if seat not in frame.views:
            break
        teacher = frame.decisions[seat]
        label = BY_GOAL.get(teacher.goal)
        agent.selector = lambda prompt, label=label: Choice(label)
        decision = agent(frame.views[seat])
        if decision != teacher or (agent.opportunities and agent.opportunities[-1].fallback):
            raise ValueError("invalid or unrestorable teacher decision")
        # The next decision is again made by the original B teacher.
        agent.held = None
        for message in frame.radio.pending:
            if message.sender == seat:
                agent.confirm(message)
        agent.finish_tick(
            active=any(a.agent_id == seat for a in frame.state.agents),
            paired=seat in (frame.state.pair or ()),
        )
    return agent.opportunities


def extract(exporter, panel, row, tokenizer, ids):
    from llm_retrieval import features

    config = exporter.config
    key, seat = row["episode_id"], row["seat"]
    if not key.startswith("L6-S") or row["departure"] is not None:
        raise ValueError("only normal S layouts are allowed")
    spec, initial = generate_world(config, row["seed"], row["terrain"])
    require_member(panel, row, spec, initial)
    with TemporaryDirectory() as tmp:
        run = record_cooperation(Path(tmp) / "teacher", spec, initial, config, "B")
    # CO-08 checks the generated world, every decision and all radio links before publication.
    samples = exporter.samples(run, key, terrain=row["terrain"], group="B")
    opportunities = replay_teacher(run, config, seat, tokenizer)
    ticks = {op.tick for op in opportunities}
    validated = {}
    for sample in samples:
        ref = sample["key"]
        if ref["agent_id"] == seat and ref["tick"] in ticks:
            validated[ref["tick"]] = sample
    if set(validated) != ticks:
        raise ValueError("incomplete teacher links")

    examples = []
    audit = dict(
        episode_id=key,
        seat=seat,
        layout_hash=row["layout_hash"],
        ticks=len(run.frames),
        checksum=run.checksum,
        decisions=[],
    )
    for op in opportunities:
        sample = validated[op.tick]
        frame = run.frames[op.tick - 1]
        action = sample["action"]
        if action != json.loads(canonical_json(asdict(frame.decisions[seat]))):
            raise ValueError("teacher action mismatch")
        label = BY_GOAL.get(action["goal"])
        if op.prompt is None or label not in op.labels or op.proposed != label:
            raise ValueError("invalid teacher label")
        tokens, observed_ids = token_ids(tokenizer, op.prompt.text)
        if observed_ids != ids:
            raise ValueError("changed action tokens")
        sample_id = digest(sample["key"])
        observation = dict(
            sample_id=sample_id, text=op.prompt.text, labels=list(op.labels), tokens=tokens
        )
        target = dict(sample_id=sample_id, label=label, token_id=ids[label])
        case = dict(
            sample_id=sample_id,
            episode_id=key,
            seat=seat,
            layout_hash=row["layout_hash"],
            features=features(frame.views[seat], op.event, op.labels),
            label=label,
        )
        audit["decisions"].append(
            dict(
                sample_id=sample_id,
                tick=op.tick,
                event=op.event,
                action=action,
                outcome=sample["outcome"],
            )
        )
        examples.append((observation, target, case))
    return examples, audit


def coverage(teacher, episodes):
    labels = Counter(str(t["label"]) for t in teacher)
    if len(teacher) < 64 or len(labels) < 2:
        raise ValueError(
            f"insufficient SFT diversity: {len(teacher)} samples, {len(labels)} labels"
        )
    return dict(
        samples=len(teacher),
        labels=dict(sorted(labels.items())),
        episodes=len(episodes),
        examples_per_episode=dict(Counter(str(len(e["decisions"])) for e in episodes)),
    )

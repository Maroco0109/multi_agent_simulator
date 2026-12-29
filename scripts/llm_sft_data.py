"""Read the immutable S demonstrations and define reproducible SFT update batches."""

import hashlib
import json
import random
import re
from pathlib import Path

from llm_model import CONFIG, token_ids

from mas_sandbox.policies.llm_prompt import GOALS
from mas_sandbox.telemetry.cooperation_log import digest

MANIFEST_PATH = CONFIG / "llm04.json"
FILES = {"inputs.jsonl", "targets.jsonl", "audit.jsonl", "cases.sqlite3"}


def _read_rows(folder, manifest):
    if set(manifest["files"]) != FILES:
        raise ValueError("incomplete S data manifest")
    rows = {}
    for name, expected in manifest["files"].items():
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"missing or linked S data file: {name}")
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError(f"S data checksum mismatch: {name}")
        if name.endswith(".jsonl"):
            rows[name] = [json.loads(line) for line in content.splitlines()]
    return rows


def _unique(rows):
    indexed = {}
    for row in rows:
        identity = row["sample_id"]
        if identity in indexed:
            raise ValueError("duplicate S sample ID")
        indexed[identity] = row
    return indexed


def _audited_decisions(audit, panel):
    seen = set()
    decisions = []
    for episode in audit:
        key = episode["episode_id"]
        approved = panel.get(key)
        if (
            approved is None
            or key in seen
            or episode["seat"] != approved["seat"]
            or episode["layout_hash"] != approved["layout_hash"]
        ):
            raise ValueError("unapproved S audit episode")
        seen.add(key)
        last_tick = -4
        entries = episode["decisions"]
        if len(entries) > 3:
            raise ValueError("too many teacher opportunities")
        for decision in entries:
            tick = decision["tick"]
            expected = digest(dict(episode_id=key, agent_id=episode["seat"], tick=tick))
            if (
                type(tick) is not int
                or not 1 <= tick <= episode["ticks"]
                or tick - last_tick < 5
                or expected != decision["sample_id"]
            ):
                raise ValueError("teacher identity or timing mismatch")
            last_tick = tick
            decisions.append(decision)
    if seen != set(panel):
        raise ValueError("incomplete S audit panel")
    return _unique(decisions)


def load_training(folder, panel, tokenizer):
    """Verify the fixed LLM-04 snapshot and return training pairs in input-file order."""
    folder = Path(folder).absolute()
    if folder.resolve() != folder:
        raise ValueError("linked S dataset path")
    manifest = json.loads(MANIFEST_PATH.read_text())
    if manifest["schema"] != "llm04.v1":
        raise ValueError("unsupported S dataset")
    if (
        not panel
        or any(
            not re.fullmatch(r"L6-S\d{3}", key)
            or row["episode_id"] != key
            or row["departure"] is not None
            for key, row in panel.items()
        )
        or digest(list(panel.values())) != manifest["panel_sha256"]
    ):
        raise ValueError("unapproved S training panel")
    rows = _read_rows(folder, manifest)
    decisions = _audited_decisions(rows["audit.jsonl"], panel)
    inputs = _unique(rows["inputs.jsonl"])
    targets = _unique(rows["targets.jsonl"])
    if set(inputs) != set(targets) or set(inputs) != set(decisions):
        raise ValueError("incomplete S sample joins")

    result = []
    for key, observation in inputs.items():
        target = targets[key]
        if set(observation) != {"sample_id", "text", "tokens", "labels"} or set(target) != {
            "sample_id",
            "label",
            "token_id",
        }:
            raise ValueError("unexpected S sample fields")
        labels = tuple(observation["labels"])
        label = target["label"]
        if (
            len(labels) < 2
            or any(type(value) is not int or value not in GOALS for value in labels)
            or labels != tuple(sorted(set(labels)))
            or labels[0] != 0
            or type(label) is not int
            or label not in labels
            or GOALS[label] != decisions[key]["action"]["goal"]
        ):
            raise ValueError("masked or inconsistent teacher label")
        text = observation["text"]
        allowed = [line for line in text.splitlines() if line.startswith("Allowed ")]
        expected = [f"{value}:{GOALS[value]}" for value in labels]
        if len(allowed) != 1 or [item.split("@")[0] for item in allowed[0].split()[1:]] != expected:
            raise ValueError("prompt and label mask mismatch")
        tokens, ids = token_ids(tokenizer, text)
        if (
            ids != manifest["token_ids"]
            or tokens != observation["tokens"]
            or any(type(value) is not int for value in observation["tokens"])
            or type(target["token_id"]) is not int
            or target["token_id"] != ids[label]
        ):
            raise ValueError("S sample tokenization mismatch")
        result.append(dict(sample_id=key, text=text, tokens=tokens, labels=labels, label=label))

    if (
        len(result) != manifest["samples"]
        or len(result) < 64
        or len({row["label"] for row in result}) < 2
    ):
        raise ValueError("insufficient or incomplete S examples")
    return result


def batches(rows, seed=6101):
    """Shuffle each epoch independently using a seeded RNG and preserve short final batches."""
    rng = random.Random(seed)
    result = []
    for _ in range(2):
        indices = list(range(len(rows)))
        rng.shuffle(indices)
        result.extend(indices[start : start + 4] for start in range(0, len(indices), 4))
    return result[:180]

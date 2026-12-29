"""LLM-04: materialize and independently rebuild verified SFT pairs and the S index."""

import argparse
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter

from cooperation_handoff import DevelopmentExporter
from cooperation_pilot import ROOT, percentile
from llm_model import CONFIG, encode, render, sha256, token_ids, versions
from llm_resources import guard, snapshot
from llm_retrieval import Index, build_index
from llm_splits import BASE, PUBLIC, load_panel, provenance, save
from llm_teacher import coverage, extract, local_tokenizer

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.policies.llm_prompt import TOKEN_LIMIT
from mas_sandbox.telemetry.cooperation_log import digest

DB = "cases.sqlite3"
FILES = ("inputs.jsonl", "targets.jsonl", "audit.jsonl")


def with_example(text, hit, tokenizer):
    """Insert one retrieved case, retaining the current menu and nearest memory first."""
    if hit is None:
        return text, 0
    f = hit["features"]
    example = (
        f"Earlier {f['event']} example: energy band {f['energy']}/10, "
        f"peers {f['peer_count']}, supplies {f['supply_count']}, "
        f"cargo report {f['cargo_report']}, goal {hit['label']}."
    )
    core, marker, tail = text.rpartition("\nMemory ")
    memory, end, suffix = tail.partition("\nGoal:")
    if not marker or not end or suffix:
        raise ValueError("unexpected prompt format")
    items = memory.split() if memory != "-" else []
    extra = len(encode(tokenizer, render(tokenizer, core + "\n" + example + marker + tail))) - len(
        encode(tokenizer, render(tokenizer, text))
    )
    while True:
        candidate = core + "\n" + example + marker + (" ".join(items) or "-") + end
        if len(encode(tokenizer, render(tokenizer, candidate))) <= TOKEN_LIMIT:
            return candidate, extra
        if not items:
            return text, 0
        items.pop()


def measure_index(index, observations, cases, tokenizer, sample):
    """Hold out the entire source layout for each query. No P/R/V/T data are loaded."""
    durations, added, selected = [], [], []
    for observation, row in zip(observations, cases, strict=True):
        sample()
        start = perf_counter()
        hit = index.lookup(row["features"], exclude_layout=row["layout_hash"])
        durations.append(perf_counter() - start)
        selected.append(hit)
        text, extra = with_example(observation["text"], hit, tokenizer)
        if text != observation["text"]:
            token_ids(tokenizer, text)
            added.append(extra)
    results = dict(
        queries=len(cases),
        hits=sum(hit is not None for hit in selected),
        inserted=len(added),
        lookup_digest=digest(selected),
        added_tokens_p50=percentile(added, 0.5) if added else 0,
        added_tokens_p95=percentile(added, 0.95) if added else 0,
    )
    return results, dict(p50=percentile(durations, 0.5), p95=percentile(durations, 0.95))


def write_or_compare(folder, rows, check):
    for name, values in zip(FILES, rows, strict=True):
        data = "".join(canonical_json(row) + "\n" for row in values).encode()
        path = folder / name
        if check:
            if path.is_symlink() or path.read_bytes() != data:
                raise ValueError(f"teacher replay mismatch: {name}")
        else:
            with path.open("xb") as stream:
                stream.write(data)


def create(folder, source, check):
    start = monotonic()
    samples = []

    def sample(force=False):
        elapsed = monotonic() - start
        if samples and not force and elapsed - samples[-1]["seconds"] < 5:
            return
        measurements = snapshot(ROOT)
        samples.append(dict(seconds=elapsed, **measurements))
        guard(samples[0], measurements, elapsed, sum(p.stat().st_size for p in folder.iterdir()))

    sample()
    panel = load_panel(source, "sft")
    retrieval = load_panel(source, "retrieval")
    if panel != retrieval:
        raise ValueError("different S panels")
    exporter = DevelopmentExporter()
    tokenizer = local_tokenizer()
    ids = token_ids(tokenizer, "Goal:")[1]
    observations, targets, cases, episodes = [], [], [], []
    for row in panel.values():
        sample()
        examples, audit = extract(exporter, panel, row, tokenizer, ids)
        episodes.append(audit)
        for observation, target, case in examples:
            observations.append(observation)
            targets.append(target)
            cases.append(case)
    summary = coverage(targets, episodes)
    write_or_compare(folder, (observations, targets, episodes), check)
    if check:
        report = json.loads((folder / "run.json").read_text())
        expected = report["files"][DB]
    else:
        expected = build_index(folder / DB, cases, retrieval)
    with Index(folder / DB, retrieval, expected) as index:
        if index.cases() != sorted(cases, key=lambda c: c["sample_id"]):
            raise ValueError("retrieval cases differ from regenerated S examples")
        summary["retrieval"], latency = measure_index(index, observations, cases, tokenizer, sample)
    sample(force=True)
    files = {name: sha256(folder / name) for name in (*FILES, DB)}
    inputs = [
        CONFIG / "qwen.json",
        CONFIG / "requirements.txt",
        PUBLIC,
        ROOT / "configs/cooperation.toml",
        *(
            ROOT / "scripts" / f"llm_{s}.py"
            for s in ("dataset", "teacher", "retrieval", "splits", "model")
        ),
        ROOT / "scripts/cooperation_handoff.py",
        *(ROOT / "src/mas_sandbox/policies" / f"llm_{s}.py" for s in ("goal", "prompt")),
    ]
    identity = dict(
        schema="llm04.v1",
        panel_sha256=digest(list(panel.values())),
        token_ids=ids,
        inputs={str(p.relative_to(ROOT)): sha256(p) for p in inputs},
        packages=versions(),
    )
    if check:
        if (report["identity"], report["files"], report["summary"]) != (identity, files, summary):
            raise ValueError("dataset manifest mismatch")
    else:
        save(
            folder / "run.json",
            dict(
                identity=identity,
                source=provenance(),
                files=files,
                summary=summary,
                lookup_seconds=latency,
                resources=samples,
                seconds=monotonic() - start,
            ),
        )
    print(json.dumps(summary, sort_keys=True))


def main(run_id, out_id, check):
    for identifier in (run_id, out_id):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", identifier):
            raise ValueError("invalid run ID")
    out = BASE / out_id
    if out.resolve() != out.absolute() or out.exists() != check:
        raise ValueError("linked, missing or existing dataset")
    if check:
        create(out, BASE / run_id, True)
    else:
        with TemporaryDirectory(dir=BASE, prefix=".llm04-") as tmp:
            create(Path(tmp), BASE / run_id, False)
            Path(tmp).rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="llm01-v1")
    parser.add_argument("--out-id", default="llm04-v1")
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    main(options.run_id, options.out_id, options.check)

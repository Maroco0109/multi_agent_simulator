"""Audit cyclic digit averaging on the saved LLM-06.2 D observations."""

from collections import defaultdict
from itertools import product
from statistics import fmean

from llm_bias import FILES, analyze, dataset
from llm_bias_replay import ADAPTER, SOURCE_DIGEST
from llm_bias_stats import summarize
from llm_carry_split import read
from llm_sft import fingerprints
from llm_splits import BASE, ROOT

from mas_sandbox.policies.llm_scores import score
from mas_sandbox.telemetry.cooperation_log import digest

SOURCE = BASE / "llm062-v1"
M3_SHA256 = "339233b188628bd49dd299357256e0b287cd757d7f95cd891eed70628c5547f9"
DIRECTIONS = range(4)


def uniform_tv(probs, labels):
    uniform = 1 / len(labels)
    return sum(abs(probs[d] - uniform) for d in labels) / 2


def cycle_case(row, grid, records):
    from llm_debias_policy import average

    labels = tuple(row["decision"]["labels"])
    cells = []
    max_shift_error = 0.0
    for rotation, order in product(DIRECTIONS, range(len(labels))):
        displayed = tuple(sorted((d + rotation) % 4 for d in labels))
        logits = [records[grid[rotation, s, order]]["logits"] for s in DIRECTIONS]
        physical = average(logits, displayed)
        for shift in DIRECTIONS:
            shifted = logits[shift:] + logits[:shift]
            shifted_labels = tuple(sorted((d + shift) % 4 for d in displayed))
            encoded = average(shifted, shifted_labels)
            max_shift_error = max(
                max_shift_error,
                max(abs(encoded[(d + shift) % 4] - physical[d]) for d in DIRECTIONS),
            )
            cells.append(dict(rotation=rotation, shift=shift, order=order, probabilities=encoded))
        if rotation == order == 0:
            raw_tv = uniform_tv(score(logits[0], labels).probabilities, labels)
            cycle_tv = uniform_tv(physical, labels)

    return (
        dict(
            episode_id=row["episode_id"],
            branch=row["branch"],
            tick=row["tick"],
            labels=labels,
            cells=cells,
        ),
        max_shift_error,
        raw_tv,
        cycle_tv,
    )


def audit(tick=lambda: None):
    """Verify the source run and measure equivariance without any new inference."""
    run = read(SOURCE / "run.json")
    if (
        run["metrics"]["M3"]["sha256"] != M3_SHA256
        or fingerprints(SOURCE, ["M3.json"])["M3.json"] != M3_SHA256
    ):
        raise ValueError("changed LLM-06.2 M3 logits")
    rows, prompts, grids = dataset(tick)
    coverage = dict(
        layouts=len({r["episode_id"] for r in rows}),
        cases=len(rows),
        originals=len(grids),
        prompts=len(prompts),
        cells=sum(len(grids[r["decision"]["prompt_hash"]]) for r in rows),
    )
    if run["contract"] != dict(
        schema="llm062.v1",
        source=SOURCE_DIGEST,
        adapter=ADAPTER,
        inputs=fingerprints(ROOT, FILES),
        grid=digest(sorted(prompts)),
        coverage=coverage,
        bootstrap_seed=42,
        bootstrap_draws=5000,
    ):
        raise ValueError("changed LLM-06.2 contract or grid")
    records = read(SOURCE / "M3.json")
    raw = analyze("M3", rows, prompts, grids, records)
    if raw != run["results"]["M3"]:
        raise ValueError("changed LLM-06.2 M3 statistics")
    cases = []
    diagnostics = defaultdict(list)
    max_error = 0.0
    for row in rows:
        tick()
        case, error, raw_tv, cycle_tv = cycle_case(
            row, grids[row["decision"]["prompt_hash"]], records
        )
        cases.append(case)
        diagnostics[row["episode_id"]].append((raw_tv, cycle_tv))
        max_error = max(max_error, error)
    return dict(
        raw=raw,
        cycle=summarize(cases),
        max_shift_error=max_error,
        original_tv_from_uniform_pp={
            name: 100 * fmean(fmean(x[i] for x in values) for values in diagnostics.values())
            for i, name in enumerate(("raw", "cycle"))
        },
    )

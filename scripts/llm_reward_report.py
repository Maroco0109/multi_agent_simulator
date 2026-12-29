"""Offline aggregation of all four independently replayed LLM-06.7 blocks."""

import argparse
from collections import Counter
from statistics import fmean
from time import monotonic

import llm_reward as pilot
from llm_carry_split import read
from llm_carry_stats import STRATA
from llm_frozen import world
from llm_resources import guard, snapshot
from llm_reward_design import assess, decision, observations
from llm_reward_split import COUNT, load_panel
from llm_sequence_stats import layout, paths
from llm_sft import fingerprints
from llm_splits import BASE, ROOT, save
from llm_timing_stats import _paired, _passes, _samples

from mas_sandbox.scenarios.cooperation import load_cooperation_config

FILES = [
    "scripts/llm_reward_report.py",
    "scripts/llm_reward_design.py",
    "scripts/llm_reward_metrics.py",
]


def load_block(block, attempt, panel):
    out = pilot.folder(block, attempt)
    run = read(out / "run.json")
    replay = read(out / "verified.json")
    ids = pilot.block_ids(block)
    version = run["contract"]["adapter"]
    if (
        not version
        or run["contract"] != pilot.contract(block, version)
        or run["files"] != fingerprints(out, [f"{key}.json" for key in ids])
        or any(run[k] != replay[k] for k in ("contract", "games", "files"))
    ):
        raise ValueError("changed block or incomplete replay")
    groups = []
    for key in ids:
        group = read(out / f"{key}.json")
        if group["version"] != version or any(
            group[k] != panel[key][k] for k in ("episode_id", "seat", "terrain", "layout_hash")
        ):
            raise ValueError("unpaired collection")
        groups.append(group)
    if sum(1 for g in groups for _ in paths(g)) != run["games"]:
        raise ValueError("inconsistent game count")
    return groups


def policy_stats(rows):
    if (
        len(rows) != COUNT
        or {r["episode_id"] for r in rows}
        != {key for b in pilot.BLOCKS for key in pilot.block_ids(b)}
        or Counter((r["terrain"], r["seat"]) for r in rows)
        != Counter({k: COUNT // len(STRATA) for k in STRATA})
    ):
        raise ValueError("expected a complete balanced I panel")
    samples = _samples(rows)

    def compare(a, b):
        return _paired([r["rewards"][a] - r["rewards"][b] for r in rows], samples)

    keys = rows[0]["rewards"]
    effects = {k: compare(k, "rule") for k in keys if k != "rule"}
    change = compare("two_cycle", "one_cycle")
    return dict(
        policies={k: 100 * fmean(r["rewards"][k] for r in rows) for k in keys},
        against_rule=effects,
        two_vs_one=change,
        cycle_vs_uniform=compare("two_cycle", "two_uniform"),
        sequence_improves=_passes(change),
        replaces_rule=_passes(change) and _passes(effects["two_cycle"]),
        ceilings={k: 100 * fmean(r[k] for r in rows) for k in ("first_ceiling", "second_ceiling")},
        new_rescues=[r["episode_id"] for r in rows if r["new_rescue"]],
        no_choice=sum(not r["first_paths"] for r in rows),
        second_layouts=sum(bool(r["second_paths"]) for r in rows),
        per_layout=rows,
    )


def game_stats(outcomes):
    return dict(
        count=len(outcomes),
        reasons=dict(Counter(t["reason"] for t in outcomes)),
        mean={
            k: fmean(t[k] for t in outcomes) if outcomes else None
            for k in ("ticks", "sent", "energy")
        },
    )


def summarize(groups, panel, config, monitor):
    if len({g["version"] for g in groups}) != 1 or len({g["layout_hash"] for g in groups}) != COUNT:
        raise ValueError("mixed adapter or missing/duplicate layouts")
    records = {1: [], 2: []}
    games = [[], [], []]
    rows = []
    for group in sorted(groups, key=lambda g: g["episode_id"]):
        monitor()
        rows.append(layout(group))
        row = panel[group["episode_id"]]
        spec, _, _, _ = world(config, panel, row)
        windows = observations(group, spec.grid)
        for k in records:
            records[k].append(windows[k])
        for path in paths(group):
            outcome = path["outcome"]
            games[len(outcome["applied"])].append(outcome)
    policy = policy_stats(rows)
    one = assess(records[1], 1)
    two = assess(records[2], 2)
    return dict(
        policy=policy,
        one=one,
        two=two,
        decision=decision(two["ranking"]),
        games=[game_stats(g) for g in games],
        budget={k: sum(g["budget"][k] for g in groups) for k in groups[0]["budget"]},
    )


def run(attempts, check):
    if len(attempts) != len(pilot.BLOCKS):
        raise ValueError("one attempt per block required")
    output = BASE / ("llm067-report-" + "-".join(map(str, attempts)))
    if output.resolve() != output.absolute() or output.exists() != check:
        raise ValueError("linked, existing or missing report")
    initial = snapshot(BASE)
    start = last = monotonic()

    def monitor(force=False):
        nonlocal last
        now = monotonic()
        if force or now - last >= 5:
            guard(initial, snapshot(BASE), now - start, 0)
            last = now

    monitor(True)
    inputs = fingerprints(ROOT, FILES)
    panel = load_panel()
    groups = []
    sources = []
    for b, a in zip(pilot.BLOCKS, attempts, strict=True):
        groups.extend(load_block(b, a, panel))
        sources.append(
            fingerprints(pilot.folder(b, a), ["run.json", "verified.json", "source.json"])
        )
        monitor()
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    result = summarize(groups, panel, config, monitor)
    monitor(True)
    if inputs != fingerprints(ROOT, FILES) or panel != load_panel():
        raise ValueError("analysis inputs changed")
    report = dict(
        schema="llm067.report.v1",
        inputs=inputs,
        sources=sources,
        attempts=list(attempts),
        result=result,
    )
    if check:
        if report != read(output / "report.json"):
            raise ValueError("reward report changed")
    else:
        output.mkdir(mode=0o700)
        save(output / "report.json", report)
    print("Verified" if check else "Saved", output.name, result["decision"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--evaluate", action="store_true", help="Write a fresh offline report")
    mode.add_argument(
        "--check", action="store_true", help="Recompute the report without loading M3"
    )
    parser.add_argument("--attempts", nargs=4, type=int, default=[1] * 4)
    args = parser.parse_args()
    run(args.attempts, args.check)

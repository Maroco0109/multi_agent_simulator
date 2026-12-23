"""LLM-01: freeze generated layouts without running a policy or loading an LLM."""

import argparse
import json
import re
import secrets
import subprocess
import sys
from datetime import UTC, datetime
from time import monotonic
from types import MappingProxyType

import cooperation_handoff as handoff
import cooperation_report as report
from cooperation_final import checksum, locked_inputs
from cooperation_pilot import FREEZE, ROOT
from llm_resources import guard, snapshot

from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.core.rng import SEED_LIMIT, derive_seed
from mas_sandbox.runner.cooperation_study import DEV_SEEDS, TERRAINS, cases, layout_hash, layouts
from mas_sandbox.scenarios.cooperation_maps import generate_world

COUNTS = {"P": 24, "S": 120, "R": 96, "V": 24, "T": 120}
PURPOSES = {"pilot": "P", "sft": "S", "retrieval": "S", "rl": "R", "validation": "V"}
BASE = ROOT / "runs/llm06"
PUBLIC = ROOT / "configs/experiments/llm01.json"
PLAN = ROOT / "docs/SIXTH_ADVANCED_PLAN.md"


def verify_previous():
    """Verify both existing publications in memory, never refresh them on failure."""
    config, batch = locked_inputs()
    summary = report.rebuild(
        report.PUBLIC / "42-co07-episodes.csv", report.PUBLIC / "42-co07-profile.json"
    )
    published = report.PUBLIC / "42-co07-summary.json"
    if summary != json.loads(published.read_text()):
        raise ValueError("CO-07 summary mismatch")
    if json.loads(json.dumps(handoff.build())) != json.loads(handoff.PUBLIC.read_text()):
        raise ValueError("CO-08 handoff mismatch")
    return config, batch


def previous_identities(config, batch):
    # Include the CLI replay test seed outside the original CO-06 development panel.
    development = {*DEV_SEEDS, 31}
    seeds = development | {x.seed for x in batch}
    hashes = {x.layout_hash for x in batch}
    for seed in sorted(development):
        for terrain in TERRAINS:
            hashes.add(layout_hash(*generate_world(config, seed, terrain)))
    ids = {c.key for c in cases((*batch, *layouts(config)))}
    ids.update(e["episode_id"] for e in json.loads(handoff.PUBLIC.read_text())["examples"])
    return seeds, hashes, ids


def generate(config, roots, previous, tick=lambda: None):
    """Deterministic given private roots. Collision retries never depend on scores."""
    seeds, hashes, ids = map(set, previous)
    panels = {}
    for split, count in COUNTS.items():
        rows = []
        for i in range(count):
            tick()
            key = f"L6-{split}{i + 1:03}"
            if key in ids:
                raise ValueError("episode ID collision")
            terrain = TERRAINS[i % 4]
            seat = "ABC"[(i // 4) % 3]
            others = "ABC".replace(seat, "")
            for attempt in range(100):
                # Keep small legacy experiment seeds outside the candidate namespace.
                seed = derive_seed(roots[split], key, attempt) | (1 << 60)
                if seed in seeds:
                    continue
                digest = layout_hash(*generate_world(config, seed, terrain))
                if digest not in hashes:
                    break
            else:
                raise ValueError("exhausted layout candidates")
            seeds.add(seed)
            hashes.add(digest)
            ids.add(key)
            rows.append(
                dict(
                    episode_id=key,
                    terrain=terrain,
                    seat=seat,
                    seed=seed,
                    layout_hash=digest,
                    attempt=attempt,
                    departure=others[(i // 12) % 2] if split == "T" else None,
                )
            )
        panels[split] = rows
    return panels


def commitment(panels):
    return {
        "schema": "llm01.split.v1",
        "freeze_sha256": checksum(FREEZE),
        "handoff_sha256": checksum(handoff.PUBLIC),
        "panels": {
            k: {"count": len(rows), "sha256": sha256_hex(canonical_json(rows))}
            for k, rows in panels.items()
        },
    }


def panel_path(run, split):
    return run / ("sealed" if split == "T" else "panels") / f"{split}.json"


def load_panel(run, purpose):
    """Read only the requested allowlist. No evaluation access via a training purpose."""
    if purpose not in PURPOSES:
        raise ValueError("unsupported purpose")
    split = PURPOSES[purpose]
    manifest = json.loads(PUBLIC.read_text())
    path = panel_path(run, split)
    if path.resolve() != path.absolute() or not (run / "run.json").is_file():
        raise ValueError("incomplete run or linked panel")
    rows = json.loads(path.read_text())
    if commitment({split: rows}) != {**manifest, "panels": {split: manifest["panels"][split]}}:
        raise ValueError("unapproved panel")
    return MappingProxyType({row["episode_id"]: MappingProxyType(row) for row in rows})


def require_member(panel, row, spec, initial):
    """Check metadata and the actual generated world before creating an input."""
    approved = panel.get(row["episode_id"])
    if (
        approved is None
        or canonical_json(approved) != canonical_json(row)
        or spec.seed != approved["seed"]
        or layout_hash(spec, initial) != approved["layout_hash"]
    ):
        raise ValueError("episode outside approved panel")


def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")


def provenance():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)

    files = (
        "scripts/llm_splits.py",
        "scripts/llm_resources.py",
        "configs/cooperation.toml",
        "uv.lock",
    )
    return dict(
        commit=git("rev-parse", "HEAD").decode().strip(),
        tree_status=git("status", "--porcelain").decode().splitlines(),
        inputs={f: checksum(ROOT / f) for f in files},
        plan_sha256=checksum(PLAN),
        python=sys.version.split()[0],
    )


def main(run_id, check=False):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", run_id):
        raise ValueError("invalid run ID")
    run = BASE / run_id
    if run.resolve() != run.absolute():
        raise ValueError("unexpected output link")
    if not check:
        run.mkdir(parents=True, mode=0o700, exist_ok=False)
    start = monotonic()
    started = datetime.now(UTC).isoformat()
    first = snapshot(run)
    samples = [first]
    guard(first, first, 0, 0)
    last_sample = start

    def monitor(force=False):
        nonlocal last_sample
        if not force and monotonic() - last_sample < 5:
            return
        current = snapshot(run)
        size = sum(f.stat().st_size for f in run.rglob("*") if f.is_file())
        guard(first, current, monotonic() - start, size)
        last_sample = monotonic()
        samples.append(current)
        return current

    config, batch = verify_previous()
    monitor(True)
    private = run / "sealed"
    if check:
        roots = json.loads((private / "roots.json").read_text())
    else:
        private.mkdir(mode=0o700)
        (run / "panels").mkdir(mode=0o700)
        roots = {s: secrets.randbelow(SEED_LIMIT) for s in COUNTS}
        save(private / "roots.json", roots)
    panels = generate(config, roots, previous_identities(config, batch), monitor)
    public = commitment(panels)
    for split, rows in panels.items():
        path = panel_path(run, split)
        if not check:
            save(path, rows)
        if canonical_json(json.loads(path.read_text())) != canonical_json(rows):
            raise ValueError(f"{split} layout mismatch")
    if check:
        if public != json.loads(PUBLIC.read_text()) or public != json.loads(
            (run / "commitment.json").read_text()
        ):
            raise ValueError("split commitment mismatch")
    else:
        save(run / "commitment.json", public)
        monitor(True)
        save(
            run / "run.json",
            dict(
                run_id=run_id,
                started=started,
                ended=datetime.now(UTC).isoformat(),
                elapsed_seconds=monotonic() - start,
                model=None,
                updates=0,
                samples=samples,
                exclusions=dict(co07_episodes=720, co08_examples=2),
                **provenance(),
            ),
        )
    if check:
        monitor(True)
    print("LLM-01", "verified" if check else "created", run_id, COUNTS, "model training: none")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True, help="new directory under runs/llm06")
    parser.add_argument(
        "--check", action="store_true", help="verify local split against published hashes"
    )
    args = parser.parse_args()
    main(args.run_id, args.check)

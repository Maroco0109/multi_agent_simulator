"""LLM-06.1: create a disjoint development panel for carry-action experiments."""

import argparse
import json
import secrets
from collections import Counter
from datetime import UTC, datetime
from time import monotonic
from types import MappingProxyType

import llm_splits as original
from llm_resources import guard, snapshot

from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.core.rng import SEED_LIMIT, derive_seed
from mas_sandbox.runner.cooperation_study import TERRAINS, layout_hash
from mas_sandbox.scenarios.cooperation_maps import generate_world

RUN = original.BASE / "llm061-split-v1"
PUBLIC = original.ROOT / "configs/experiments/llm061.json"
COUNT = 24


def read(path):
    if path.resolve() != path.absolute() or not path.is_file():
        raise ValueError("missing or linked split artifact")
    return json.loads(path.read_text())


def _exclusions(config, batch, monitor):
    """Reconstitute only identity exclusions in the split builder, without opening T.json."""
    previous = original.previous_identities(config, batch)
    roots = read(original.BASE / "llm01-v1" / "sealed/roots.json")
    panels = original.generate(config, roots, previous, monitor)
    if original.commitment(panels) != read(original.PUBLIC):
        raise ValueError("LLM-01 commitment mismatch")
    seeds, hashes, ids = map(set, previous)
    for rows in panels.values():
        for row in rows:
            seeds.add(row["seed"])
            hashes.add(row["layout_hash"])
            ids.add(row["episode_id"])
    return seeds, hashes, ids


def generate(config, root, previous, monitor=lambda: None):
    seeds, hashes, ids = map(set, previous)
    rows = []
    for i in range(COUNT):
        monitor()
        key = f"L6-D{i + 1:03}"
        if key in ids:
            raise ValueError("episode ID collision")
        terrain = TERRAINS[i % 4]
        seat = "ABC"[(i // 4) % 3]
        for attempt in range(100):
            seed = derive_seed(root, key, attempt) | (1 << 60)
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
                departure=None,
            )
        )
    return rows


def commitment(rows):
    if (
        len(rows) != COUNT
        or any(
            len({r[name] for r in rows}) != COUNT for name in ("seed", "layout_hash", "episode_id")
        )
        or any(
            r["episode_id"] != f"L6-D{i:03}" or r["departure"] is not None
            for i, r in enumerate(rows, 1)
        )
        or Counter((r["terrain"], r["seat"]) for r in rows)
        != Counter({(t, seat): 2 for t in TERRAINS for seat in "ABC"})
    ):
        raise ValueError("invalid D panel")
    return dict(
        schema="llm061.split.v1",
        llm01_sha256=original.checksum(original.PUBLIC),
        freeze_sha256=original.checksum(original.FREEZE),
        handoff_sha256=original.checksum(original.handoff.PUBLIC),
        panels={"D": dict(count=COUNT, sha256=sha256_hex(canonical_json(rows)))},
    )


def load_panel():
    """Load only the committed D panel, without accessing previous roots or panels."""
    read(RUN / "run.json")
    rows = read(RUN / "D.json")
    expected = commitment(rows)
    if expected != read(PUBLIC) or expected != read(RUN / "commitment.json"):
        raise ValueError("unapproved D panel")
    return MappingProxyType({row["episode_id"]: MappingProxyType(row) for row in rows})


def main(check=False):
    if RUN.resolve() != RUN.absolute():
        raise ValueError("unexpected output link")
    if not check:
        RUN.mkdir(mode=0o700, parents=True, exist_ok=False)
    started = datetime.now(UTC).isoformat()
    start = monotonic()
    first = snapshot(RUN)
    samples = [first]
    last = start
    guard(first, first, 0, 0)

    def monitor(force=False):
        nonlocal last
        if force or monotonic() - last >= 5:
            current = snapshot(RUN)
            size = sum(p.stat().st_size for p in RUN.rglob("*") if p.is_file())
            guard(first, current, monotonic() - start, size)
            samples.append(current)
            last = monotonic()

    config, batch = original.verify_previous()
    previous = _exclusions(config, batch, monitor)
    if check:
        root = read(RUN / "root.json")
    else:
        root = secrets.randbelow(SEED_LIMIT)
        original.save(RUN / "root.json", root)
    rows = generate(config, root, previous, monitor)
    result = commitment(rows)
    monitor(True)
    if check:
        if rows != [dict(row) for row in load_panel().values()]:
            raise ValueError("D layout mismatch")
    else:
        original.save(RUN / "D.json", rows)
        original.save(RUN / "commitment.json", result)
        original.save(
            RUN / "run.json",
            dict(
                started=started,
                ended=datetime.now(UTC).isoformat(),
                elapsed_seconds=monotonic() - start,
                samples=samples,
                input_sha256=original.checksum(original.ROOT / "scripts/llm_carry_split.py"),
                **original.provenance(),
            ),
        )
    print("LLM-06.1", "verified" if check else "created", "D panel", COUNT)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    main(parser.parse_args().check)

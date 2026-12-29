"""LLM-06.5: generate a development panel independent of prior layouts."""

import argparse
import secrets
from collections import Counter
from datetime import UTC, datetime
from time import monotonic
from types import MappingProxyType

import llm_causal_split as causal
import llm_splits as original
from llm_carry_split import read
from llm_resources import guard, snapshot

from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.core.rng import SEED_LIMIT, derive_seed
from mas_sandbox.runner.cooperation_study import TERRAINS, layout_hash
from mas_sandbox.scenarios.cooperation_maps import generate_world

COUNT = causal.COUNT
RUN = original.BASE / "llm065-split-v1"
PUBLIC = original.ROOT / "configs/experiments/llm065.json"
GENERATOR = original.ROOT / "scripts/llm_timing_split.py"


def exclusions(config, batch, monitor):
    """Combine earlier exclusions with the approved F identities."""
    development = causal.load_panel()
    previous = causal.exclusions(config, batch, monitor)
    return tuple(
        excluded | {row[field] for row in development.values()}
        for field, excluded in zip(causal.IDENTITIES, previous, strict=True)
    )


def generate(config, root, previous, monitor=lambda: None):
    seeds, hashes, ids = map(set, previous)
    rows = []
    for i in range(COUNT):
        monitor()
        episode_id = f"L6-G{i + 1:03}"
        if episode_id in ids:
            raise ValueError("episode ID collision")
        terrain = TERRAINS[i % len(TERRAINS)]
        seat = "ABC"[(i // len(TERRAINS)) % 3]
        for attempt in range(100):
            seed = derive_seed(root, episode_id, attempt) | (1 << 60)
            if seed in seeds:
                continue
            digest = layout_hash(*generate_world(config, seed, terrain))
            if digest not in hashes:
                break
        else:
            raise ValueError("exhausted layout candidates")
        seeds.add(seed)
        hashes.add(digest)
        ids.add(episode_id)
        rows.append(
            dict(
                episode_id=episode_id,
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
        or any(len({row[field] for row in rows}) != COUNT for field in causal.IDENTITIES)
        or any(
            row["episode_id"] != f"L6-G{i:03}" or row["departure"] is not None
            for i, row in enumerate(rows, 1)
        )
        or Counter((row["terrain"], row["seat"]) for row in rows)
        != Counter({(terrain, seat): 2 for terrain in TERRAINS for seat in "ABC"})
    ):
        raise ValueError("invalid G panel")
    # The approved F commitment also binds the upstream public commitments.
    return dict(
        schema="llm065.split.v1",
        llm064_sha256=original.checksum(causal.PUBLIC),
        panels={"G": dict(count=COUNT, sha256=sha256_hex(canonical_json(rows)))},
    )


def load_panel():
    """Read approved G rows without loading any other private panel or root."""
    run = read(RUN / "run.json")
    if run["input_sha256"] != original.checksum(GENERATOR):
        raise ValueError("changed G generator")
    rows = read(RUN / "G.json")
    expected = commitment(rows)
    if expected != read(PUBLIC) or expected != read(RUN / "commitment.json"):
        raise ValueError("unapproved G panel")
    return MappingProxyType({row["episode_id"]: MappingProxyType(row) for row in rows})


def main(check=False):
    if RUN.resolve() != RUN.absolute():
        raise ValueError("unexpected output link")
    if not check:
        if RUN.exists():
            raise FileExistsError(RUN)
        if PUBLIC.exists() or PUBLIC.is_symlink():
            raise FileExistsError(PUBLIC)
    started = datetime.now(UTC).isoformat()
    start = last = monotonic()
    first = snapshot(RUN.parent)
    samples = [first]
    guard(first, first, 0, 0)

    def monitor(force=False):
        nonlocal last
        if force or monotonic() - last >= 5:
            current = snapshot(RUN.parent)
            size = sum(path.stat().st_size for path in RUN.rglob("*") if path.is_file())
            guard(first, current, monotonic() - start, size)
            samples.append(current)
            last = monotonic()

    config, batch = original.verify_previous()
    previous = exclusions(config, batch, monitor)
    root = read(RUN / "root.json") if check else secrets.randbelow(SEED_LIMIT)
    rows = generate(config, root, previous, monitor)
    result = commitment(rows)
    monitor(True)
    if check:
        if rows != [dict(row) for row in load_panel().values()]:
            raise ValueError("G layout mismatch")
    else:
        RUN.mkdir(mode=0o700, parents=True, exist_ok=False)
        original.save(RUN / "root.json", root)
        original.save(RUN / "G.json", rows)
        original.save(RUN / "commitment.json", result)
        original.save(
            RUN / "run.json",
            dict(
                started=started,
                ended=datetime.now(UTC).isoformat(),
                elapsed_seconds=monotonic() - start,
                samples=samples,
                input_sha256=original.checksum(GENERATOR),
                **original.provenance(),
            ),
        )
    print("LLM-06.5", "verified" if check else "created", "G panel", COUNT)
    if not check:
        print(f"Approve by copying {RUN / 'commitment.json'} to {PUBLIC}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Regenerate G and verify the approved commitment"
    )
    main(parser.parse_args().check)

"""LLM-06.7: reserve a fresh development panel for reward validation."""

import argparse
import secrets
from collections import Counter
from datetime import UTC, datetime
from time import monotonic
from types import MappingProxyType

import llm_sequence_split as sequence
import llm_splits as original
from llm_carry_split import read
from llm_causal_split import IDENTITIES
from llm_resources import guard, snapshot

from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.core.rng import SEED_LIMIT, derive_seed
from mas_sandbox.runner.cooperation_study import TERRAINS, layout_hash
from mas_sandbox.scenarios.cooperation_maps import generate_world

RUN = original.BASE / "llm067-split-v1"
PUBLIC = original.ROOT / "configs/experiments/llm067.json"
GENERATOR = original.ROOT / "scripts/llm_reward_split.py"
STRATUM_COUNT = 8
COUNT = len(TERRAINS) * len("ABC") * STRATUM_COUNT


def exclusions(config, batch, monitor):
    """Extend earlier exclusions with all approved H identities."""
    h_rows = sequence.load_panel().values()
    return tuple(
        earlier | {row[field] for row in h_rows}
        for field, earlier in zip(
            IDENTITIES, sequence.exclusions(config, batch, monitor), strict=True
        )
    )


def generate(config, root, previous, monitor=lambda: None):
    """Generate 96 I layouts in fixed strata, retrying identity collisions only."""
    seeds, hashes, ids = map(set, previous)
    rows = []
    for i in range(COUNT):
        monitor()
        episode_id = f"L6-I{i + 1:03}"
        if episode_id in ids:
            raise ValueError("episode ID collision")
        terrain = TERRAINS[i % len(TERRAINS)]
        seat = "ABC"[(i // len(TERRAINS)) % len("ABC")]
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
        or any(len({row[field] for row in rows}) != COUNT for field in IDENTITIES)
        or any(
            row["episode_id"] != f"L6-I{i:03}" or row["departure"] is not None
            for i, row in enumerate(rows, 1)
        )
        or Counter((row["terrain"], row["seat"]) for row in rows)
        != Counter({(terrain, seat): STRATUM_COUNT for terrain in TERRAINS for seat in "ABC"})
    ):
        raise ValueError("invalid I panel")
    return dict(
        schema="llm067.split.v1",
        llm066_sha256=original.checksum(sequence.PUBLIC),
        panels={"I": dict(count=COUNT, sha256=sha256_hex(canonical_json(rows)))},
    )


def load_panel():
    """Read only approved I rows and public commitments for evaluation."""
    run = read(RUN / "run.json")
    if run["input_sha256"] != original.checksum(GENERATOR):
        raise ValueError("changed I generator")
    rows = read(RUN / "I.json")
    if not (commitment(rows) == read(PUBLIC) == read(RUN / "commitment.json")):
        raise ValueError("unapproved I panel")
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
        now = monotonic()
        if force or now - last >= 5:
            current = snapshot(RUN.parent)
            size = sum(path.stat().st_size for path in RUN.rglob("*") if path.is_file())
            guard(first, current, now - start, size)
            samples.append(current)
            last = now

    config, batch = original.verify_previous()
    previous = exclusions(config, batch, monitor)
    root = read(RUN / "root.json") if check else secrets.randbelow(SEED_LIMIT)
    rows = generate(config, root, previous, monitor)
    monitor(True)
    if check:
        if rows != [dict(row) for row in load_panel().values()]:
            raise ValueError("I layout mismatch")
    else:
        RUN.mkdir(mode=0o700, parents=True, exist_ok=False)
        original.save(RUN / "root.json", root)
        original.save(RUN / "I.json", rows)
        original.save(RUN / "commitment.json", commitment(rows))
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
    print("LLM-06.7", "verified" if check else "created", "I panel", COUNT)
    if not check:
        print(f"Approve by copying {RUN / 'commitment.json'} to {PUBLIC}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Regenerate I and verify the approved commitment"
    )
    main(parser.parse_args().check)

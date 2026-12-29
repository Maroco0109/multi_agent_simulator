"""LLM-06.4: reserve and verify the development panel for carry interventions."""

import argparse
import secrets
from collections import Counter
from datetime import UTC, datetime
from time import monotonic
from types import MappingProxyType

import llm_debias_split as debias
import llm_splits as original
from llm_carry_split import read
from llm_resources import guard, snapshot

from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.core.rng import SEED_LIMIT, derive_seed
from mas_sandbox.runner.cooperation_study import TERRAINS, layout_hash
from mas_sandbox.scenarios.cooperation_maps import generate_world

COUNT = 24
RUN = original.BASE / "llm064-split-v1"
PUBLIC = original.ROOT / "configs/experiments/llm064.json"
IDENTITIES = ("seed", "layout_hash", "episode_id")


def exclusions(config, batch, monitor):
    """Extend the prior generation-only exclusion set with all committed E identities."""
    development = debias.load_panel()
    previous = debias.exclusions(config, batch, monitor)
    return tuple(
        excluded | {row[field] for row in development.values()}
        for field, excluded in zip(IDENTITIES, previous, strict=True)
    )


def generate(config, root, previous, monitor=lambda: None):
    seeds, hashes, ids = map(set, previous)
    rows = []
    for i in range(COUNT):
        monitor()
        episode_id = f"L6-F{i + 1:03}"
        if episode_id in ids:
            raise ValueError("episode ID collision")
        terrain = TERRAINS[i % 4]
        seat = "ABC"[(i // 4) % 3]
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
            row["episode_id"] != f"L6-F{i:03}" or row["departure"] is not None
            for i, row in enumerate(rows, 1)
        )
        or Counter((row["terrain"], row["seat"]) for row in rows)
        != Counter({(terrain, seat): 2 for terrain in TERRAINS for seat in "ABC"})
    ):
        raise ValueError("invalid F panel")
    return dict(
        schema="llm064.split.v1",
        llm01_sha256=original.checksum(original.PUBLIC),
        llm061_sha256=original.checksum(debias.carry.PUBLIC),
        llm063_sha256=original.checksum(debias.PUBLIC),
        freeze_sha256=original.checksum(original.FREEZE),
        handoff_sha256=original.checksum(original.handoff.PUBLIC),
        panels={"F": dict(count=COUNT, sha256=sha256_hex(canonical_json(rows)))},
    )


def load_panel():
    """Read the committed F allowlist without loading other panel rows or private roots."""
    run = read(RUN / "run.json")
    if run["input_sha256"] != original.checksum(original.ROOT / "scripts/llm_causal_split.py"):
        raise ValueError("changed F generator")
    rows = read(RUN / "F.json")
    expected = commitment(rows)
    if expected != read(PUBLIC) or expected != read(RUN / "commitment.json"):
        raise ValueError("unapproved F panel")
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
            raise ValueError("F layout mismatch")
    else:
        RUN.mkdir(mode=0o700, parents=True, exist_ok=False)
        original.save(RUN / "root.json", root)
        original.save(RUN / "F.json", rows)
        original.save(RUN / "commitment.json", result)
        original.save(
            RUN / "run.json",
            dict(
                started=started,
                ended=datetime.now(UTC).isoformat(),
                elapsed_seconds=monotonic() - start,
                samples=samples,
                input_sha256=original.checksum(original.ROOT / "scripts/llm_causal_split.py"),
                **original.provenance(),
            ),
        )
    print("LLM-06.4", "verified" if check else "created", "F panel", COUNT)
    if not check:
        print(f"Approve by copying {RUN / 'commitment.json'} to {PUBLIC}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Regenerate F and verify the approved commitment"
    )
    main(parser.parse_args().check)

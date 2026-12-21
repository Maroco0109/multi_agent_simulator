"""Fixed development, promotion, pilot and held-out cases for SI-01."""

from dataclasses import replace

from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.core.models import WorldSpec, WorldState
from mas_sandbox.rl.evolution import config
from mas_sandbox.scenarios.resource_race import generate_world

type Cases = tuple[tuple[str, int], ...]

SEEDS = (11, 22, 33)
DEVELOPMENT = ("", "_open", "_maze")
PILOT: Cases = tuple((DEVELOPMENT[i % 3], 700000 + i) for i in range(50))
GATE: Cases = tuple(
    (("", "_open", "_maze", "_bottleneck", "_rooms")[i % 5], 720000 + i) for i in range(30)
)
FINAL: Cases = tuple(
    (suffix, 730000 + 100 * i + j)
    for i, suffix in enumerate(("", "_rooms", "_loop", "_fork"))
    for j in range(15)
)


def training(seed: int) -> Cases:
    if type(seed) is not int or seed not in SEEDS:
        raise ValueError("Unknown SI training seed")
    start = 710000 + 100 * SEEDS.index(seed)
    return tuple((DEVELOPMENT[i % 3], start + i) for i in range(50))


def layout_digest(spec: WorldSpec, state: WorldState) -> str:
    """Identify the actual initial map and placement independently of random seeds."""
    return state_checksum(static_hash(replace(spec, collision_seed=0)), state)


def manifest() -> list[dict[str, str | int]]:
    groups = [
        ("pilot", PILOT),
        *((f"train-{seed}", training(seed)) for seed in SEEDS),
        ("gate", GATE),
        ("final", FINAL),
    ]
    rows: list[dict[str, str | int]] = []
    seeds: set[int] = set()
    layouts: set[str] = set()
    for group, cases in groups:
        for suffix, seed in cases:
            cfg = config(suffix)
            spec, state = generate_world(cfg, seed)
            digest = layout_digest(spec, state)
            if seed in seeds or digest in layouts:
                raise ValueError(f"Overlapping SI case: {group}, {suffix}, {seed}")
            seeds.add(seed)
            layouts.add(digest)
            rows.append(
                dict(
                    group=group, suffix=suffix, seed=seed, digest=digest, map_sha256=cfg.map_sha256
                )
            )
    return rows

"""CO-06 개발·평가 배치 고정 및 짝지은 실험의 완전성 검사."""

from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from typing import Any

from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.core.transport import TransportSpec, TransportState
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import generate_world

TERRAINS = ("default", "open", "bottleneck", "rooms")
GROUPS = "ABCDEF"
DEPARTURE_TICK = 40
DEV_SEEDS = (*range(15), 42)


@dataclass(frozen=True)
class Layout:
    terrain: str
    seed: int
    seat: str
    layout_hash: str
    rejected: tuple[str, ...]


@dataclass(frozen=True)
class Case:
    layout: Layout
    group: str
    dropout: bool

    @property
    def key(self) -> str:
        condition = "dropout" if self.dropout else "normal"
        return f"{self.layout.terrain}-{self.layout.seed}-{self.group}-{condition}"

    @property
    def departure(self) -> tuple[int, str] | None:
        return (DEPARTURE_TICK, self.layout.seat) if self.dropout else None


def layout_hash(spec: TransportSpec, initial: TransportState) -> str:
    """시드와 보급품의 나열 순서를 제거하고 좌석별 시작 위치를 보존한다."""
    state = asdict(initial)
    state["supplies"] = sorted(initial.supplies)
    return sha256_hex(canonical_json([asdict(spec.grid), state]))


def layouts(config: CooperationConfig, *, final: bool = False) -> tuple[Layout, ...]:
    """CO-07은 정책을 부르지 않고 초기 배치만 생성한다."""
    used = set()
    if final:
        for terrain in TERRAINS:
            for seed in DEV_SEEDS:
                used.add(layout_hash(*generate_world(config, seed, terrain)))
    result = []
    for i, terrain in enumerate(TERRAINS):
        for j in range(15 if final else 1):
            seed = 605000 + i * 15 + j if final else 42
            rejected: list[str] = []
            spec, initial = generate_world(config, seed, terrain, rejected_reasons=rejected)
            key = layout_hash(spec, initial)
            if key in used:
                raise ValueError(f"중복 배치: {terrain} {seed}")
            used.add(key)
            result.append(Layout(terrain, seed, "ABC"[(i + j) % 3], key, tuple(rejected)))
    return tuple(result)


def cases(batch: Iterable[Layout]) -> Iterator[Case]:
    for layout in batch:
        for dropout in (False, True):
            for group in GROUPS:
                yield Case(layout, group, dropout)


def validate_results(batch: tuple[Layout, ...], rows: list[dict[str, Any]]) -> None:
    expected = {case.key: case for case in cases(batch)}
    if len(rows) != len(expected) or {r["episode"] for r in rows} != expected.keys():
        raise ValueError("누락·중복 또는 예상하지 않은 에피소드")
    for row in rows:
        case = expected[row["episode"]]
        if (
            row["layout_hash"],
            row["group"],
            row["scheduled_seat"],
            row["terrain"],
            row["seed"],
        ) != (
            case.layout.layout_hash,
            case.group,
            case.layout.seat if case.dropout else "",
            case.layout.terrain,
            case.layout.seed,
        ):
            raise ValueError(f"배치 불일치: {case.key}")


def primary_comparison(
    batch: tuple[Layout, ...], rows: list[dict[str, Any]]
) -> dict[str, int | float | bool]:
    """본 평가 전용 지형별 짝 부트스트랩. 파일럿으로 신뢰구간을 만들지 않는다."""
    validate_results(batch, rows)
    if len(batch) != 60 or len({x.layout_hash for x in batch}) != 60:
        raise ValueError("본 평가에는 독립 배치 60개가 필요하다")
    scores = {r["episode"]: int(r["success"]) for r in rows}
    if not set(scores.values()) <= {0, 1}:
        raise ValueError("배송 성공은 0 또는 1이다")
    strata = []
    for terrain in TERRAINS:
        differences = [
            scores[Case(x, "B", False).key] - scores[Case(x, "A", False).key]
            for x in batch
            if x.terrain == terrain
        ]
        if len(differences) != 15:
            raise ValueError("지형별 배치가 15개여야 한다")
        strata.append(differences)
    rng = DeterministicRng(42)
    samples = sorted(
        sum(rng.choice(group) for group in strata for _ in group) * 100 / 60 for _ in range(5000)
    )
    lower, upper = samples[124], samples[4874]
    pairs = [d for group in strata for d in group]
    gain = sum(pairs) * 100 / 60
    return {
        "gain_pp": gain,
        "lower_pp": lower,
        "upper_pp": upper,
        "wins": pairs.count(1),
        "ties": pairs.count(0),
        "losses": pairs.count(-1),
        "met": gain >= 5 and lower > 0,
    }

"""F01 결정론 난수 인수 테스트 (T-F01-03, T-F01-04)."""

from collections import Counter

import pytest

from mas_sandbox.core.rng import SEED_LIMIT, DeterministicRng, derive_seed

# T-F01-03 ---------------------------------------------------------------------


def test_derive_seed_is_deterministic() -> None:
    assert derive_seed(42, "world", "exit") == derive_seed(42, "world", "exit")
    assert derive_seed(42, 7, "agent_01") == derive_seed(42, 7, "agent_01")


def test_derive_seed_separates_labels() -> None:
    """T-F01-03: 용도·경계·타입이 다르면 다른 시드."""
    assert derive_seed(42, "world", "exit") != derive_seed(42, "world", "resources")
    assert derive_seed(42, "a", "bc") != derive_seed(42, "ab", "c")
    assert derive_seed(42, 1) != derive_seed(42, "1")
    assert derive_seed(42) != derive_seed(43)
    assert derive_seed(42, "world") != derive_seed(42, "world", "")


def test_derive_seed_range() -> None:
    """T-F01-03: 결과 범위 0 ≤ v < 2^63."""
    values = [
        derive_seed(root, label, i)
        for root in (0, 1, SEED_LIMIT - 1)
        for label in ("a", "b")
        for i in range(200)
    ]

    assert all(0 <= v < SEED_LIMIT for v in values)
    assert len(set(values)) == len(values)


def test_derive_seed_golden_values() -> None:
    """T-F01-03: 인코딩이 바뀌면 이전 기록이 재현되지 않으므로 처음 계산한 값을 고정한다."""
    assert derive_seed(0, "world", "exit") == 5916276571470847019
    assert derive_seed(42, "world", "resources") == 653985680046632554
    assert derive_seed(123456789, 7, "agent_01") == 3735988872326954990


@pytest.mark.parametrize("root", [-1, SEED_LIMIT])
def test_derive_seed_rejects_out_of_range_root(root: int) -> None:
    with pytest.raises(ValueError):
        derive_seed(root, "world")


def test_derive_seed_rejects_ambiguous_label_types() -> None:
    with pytest.raises(TypeError):
        derive_seed(42, True)
    with pytest.raises(TypeError):
        derive_seed(42, 1.0)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        derive_seed(True, "world")


# T-F01-04 ---------------------------------------------------------------------


def test_same_seed_same_sequence() -> None:
    a, b = DeterministicRng(123), DeterministicRng(123)

    assert [a.randbelow(1000) for _ in range(100)] == [b.randbelow(1000) for _ in range(100)]
    assert [DeterministicRng(124).randbelow(1000) for _ in range(5)] != [
        DeterministicRng(123).randbelow(1000) for _ in range(5)
    ]


def test_rng_golden_sequence() -> None:
    """난수 인코딩이 바뀌면 시나리오·정책 결과가 모두 바뀌므로 처음 수열을 고정한다."""
    rng = DeterministicRng(7)

    assert [rng.randbelow(1000) for _ in range(5)] == [777, 154, 51, 55, 324]


def test_randbelow_range() -> None:
    """T-F01-04: n=1..50에서 결과는 [0, n)."""
    rng = DeterministicRng(2026)
    for n in range(1, 51):
        values = [rng.randbelow(n) for _ in range(200)]
        assert all(0 <= v < n for v in values)
        if n <= 10:
            assert set(values) == set(range(n))


def test_randbelow_rejects_invalid_bound() -> None:
    """T-F01-04: randbelow(0)은 ValueError."""
    rng = DeterministicRng(1)
    with pytest.raises(ValueError):
        rng.randbelow(0)
    with pytest.raises(ValueError):
        rng.randbelow(-3)
    with pytest.raises(TypeError):
        rng.randbelow(True)


def test_randbelow_is_uniform() -> None:
    """T-F01-04: 시드 7로 randbelow(3) 30,000회 시 각 값 비율이 1/3 ± 0.02."""
    rng = DeterministicRng(7)
    counts = Counter(rng.randbelow(3) for _ in range(30_000))

    assert set(counts) == {0, 1, 2}
    for value in range(3):
        assert abs(counts[value] / 30_000 - 1 / 3) <= 0.02


def test_randbelow_rejection_branch() -> None:
    """n이 2^63+1이면 64비트 값의 약 절반을 버린다. 거절 샘플링 경로를 실제로 거치게 한다.

    처음 3개를 뽑는 동안 1번 거절된다(구현 시 확인). 거절 없이 `value % n`을 쓰면 수열이 달라진다.
    """
    n = (1 << 63) + 1
    rng = DeterministicRng(11)

    assert [rng.randbelow(n) for _ in range(3)] == [
        7304858907803157091,
        5995389247456065269,
        8974715713454581212,
    ]
    assert all(0 <= rng.randbelow(n) < n for _ in range(1000))


def test_shuffle_returns_permutation_without_mutating_input() -> None:
    """T-F01-04: shuffle 결과는 입력의 순열이고 입력은 그대로다."""
    rng = DeterministicRng(99)
    original = list(range(20))
    data = list(original)
    data_tuple = tuple(original)

    shuffled = rng.shuffle(data)
    shuffled_tuple = rng.shuffle(data_tuple)

    assert data == original
    assert sorted(shuffled) == original
    assert sorted(shuffled_tuple) == original
    assert shuffled != original  # 20개가 그대로일 확률은 무시할 만하다
    assert shuffled is not data
    assert rng.shuffle([]) == []


def test_choice_picks_from_sequence() -> None:
    rng = DeterministicRng(5)
    options = ("N", "E", "S", "W")

    picks = [rng.choice(options) for _ in range(200)]

    assert set(picks) == set(options)
    with pytest.raises(IndexError):
        rng.choice([])


@pytest.mark.parametrize("seed", [-1, SEED_LIMIT])
def test_rng_rejects_out_of_range_seed(seed: int) -> None:
    with pytest.raises(ValueError):
        DeterministicRng(seed)

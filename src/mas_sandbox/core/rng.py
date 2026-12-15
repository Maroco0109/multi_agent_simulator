"""시드 파생과 결정론 난수(F01, DD-11·DD-12).

표준 `random`은 `random()` 출력만 Python 버전 간 재현을 보장하므로, 엔진·시나리오·정책은
이 모듈만 쓴다. 해시 파생은 용도별 난수 흐름을 나누는 장치이지 보안 장치가 아니다(DD-12).

바이트 인코딩은 기록 재현의 일부다. 바꾸면 이전 기록이 모두 재현되지 않으므로, 바꿔야 할
때는 접두어의 `v1`을 올리고 실행 기록의 `schema_version`도 올린다(F01 위험 항목).

- 값 인코딩: 정수 `v`는 `b"i"` + 4바이트 길이 + `v.to_bytes(v.bit_length() // 8 + 1, "big",
  signed=True)`, 문자열은 `b"s"` + 4바이트 길이 + UTF-8 바이트. 길이는 big-endian이다.
  타입·길이를 붙여 `("a", "bc")`와 `("ab", "c")`, 정수 `1`과 문자열 `"1"`이 서로 다른 바이트가
  된다.
- `derive_seed`: `SEED_PREFIX` + root + labels를 이어 붙여 blake2b(8바이트)로 해시하고 상위
  63비트를 쓴다.
- `DeterministicRng`: `RNG_PREFIX` + seed 다음에 8바이트 big-endian 카운터(0부터)를 붙여
  blake2b(8바이트)로 해시한 64비트 정수를 차례로 쓴다.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

SEED_PREFIX = b"mas-sandbox/seed/v1"
RNG_PREFIX = b"mas-sandbox/rng/v1"
SEED_LIMIT = 1 << 63
"""시드 범위는 0 이상 2^63 미만이다. `derive_seed`의 출력도 이 범위다."""

_U64_LIMIT = 1 << 64


def _encode(value: str | int) -> bytes:
    # bool은 int의 하위 클래스라서 True가 1과 같은 인코딩이 되지 않게 먼저 막는다.
    if isinstance(value, bool):
        raise TypeError(f"시드 재료에 bool은 쓸 수 없다: {value!r}")
    if isinstance(value, int):
        payload = value.to_bytes(value.bit_length() // 8 + 1, "big", signed=True)
        tag = b"i"
    elif isinstance(value, str):
        payload = value.encode("utf-8")
        tag = b"s"
    else:
        raise TypeError(f"시드 재료는 str 또는 int여야 한다: {type(value).__name__}")
    return tag + len(payload).to_bytes(4, "big") + payload


def _check_seed(name: str, seed: int) -> None:
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError(f"{name}는 int여야 한다: {seed!r}")
    if not 0 <= seed < SEED_LIMIT:
        raise ValueError(f"{name}는 0 이상 2^63 미만이어야 한다: {seed}")


def derive_seed(root: int, *labels: str | int) -> int:
    """`root`와 용도 라벨에서 하위 시드를 만든다. 결과는 0 이상 2^63 미만.

    예: `derive_seed(root, "world", "exit")`, `derive_seed(collision_seed, tick, agent_id)`.
    """
    _check_seed("root", root)
    data = SEED_PREFIX + _encode(root) + b"".join(_encode(label) for label in labels)
    digest = hashlib.blake2b(data, digest_size=8).digest()
    return int.from_bytes(digest, "big") >> 1


class DeterministicRng:
    """blake2b 카운터 방식 난수 생성기. 같은 시드면 Python 버전·프로세스와 무관하게 같은 수열."""

    def __init__(self, seed: int) -> None:
        _check_seed("seed", seed)
        self._seed = seed
        self._base = hashlib.blake2b(RNG_PREFIX + _encode(seed), digest_size=8)
        self._counter = 0

    @property
    def seed(self) -> int:
        return self._seed

    def _next_u64(self) -> int:
        hasher = self._base.copy()
        hasher.update(self._counter.to_bytes(8, "big"))
        self._counter += 1
        return int.from_bytes(hasher.digest(), "big")

    def randbelow(self, n: int) -> int:
        """0 이상 `n` 미만의 균등한 정수. 거절 샘플링으로 나머지 편향을 없앤다."""
        if isinstance(n, bool) or not isinstance(n, int):
            raise TypeError(f"n은 int여야 한다: {n!r}")
        if n < 1:
            raise ValueError(f"n은 1 이상이어야 한다: {n}")
        if n > _U64_LIMIT:
            raise ValueError(f"n은 2^64 이하여야 한다: {n}")
        limit = _U64_LIMIT - _U64_LIMIT % n
        while True:
            value = self._next_u64()
            if value < limit:
                return value % n

    def choice[T](self, seq: Sequence[T]) -> T:
        """`seq`에서 하나를 고른다. 빈 시퀀스면 `IndexError`."""
        if not seq:
            raise IndexError("빈 시퀀스에서는 고를 수 없다")
        return seq[self.randbelow(len(seq))]

    def shuffle[T](self, seq: Sequence[T]) -> list[T]:
        """`seq`를 섞은 새 list(Fisher-Yates). 입력은 바꾸지 않는다."""
        items = list(seq)
        for i in range(len(items) - 1, 0, -1):
            j = self.randbelow(i + 1)
            items[i], items[j] = items[j], items[i]
        return items

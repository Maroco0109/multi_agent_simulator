"""정규화 JSON과 체크섬(F01, DD-13).

같은 상태는 Python 버전·프로세스·dict 삽입 순서와 무관하게 같은 문자열과 같은 해시가 된다.

- Enum은 `.name` 문자열로 쓴다(`str(Enum)` 출력은 Python 버전마다 다르다).
- tuple(좌표 포함)은 list로 쓴다. JSON 왕복 뒤 list가 되므로 처음부터 list로 맞춰 둔다.
- float은 받지 않는다. 상태에 float을 두지 않는다는 규칙을 여기서 강제한다.
- dict 키는 str만 받는다. 정수 키 `1`과 문자열 키 `"1"`이 JSON에서 같아지는 것을 막는다.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import fields
from enum import Enum

from mas_sandbox.core.models import WorldSpec, WorldState, yx_key

type JsonValue = None | bool | int | str | list[JsonValue] | dict[str, JsonValue]


def _normalize(obj: object) -> JsonValue:
    # Enum을 먼저 본다. IntEnum·StrEnum은 int·str의 하위 클래스라 순서가 바뀌면 값이 새어 나간다.
    if isinstance(obj, Enum):
        return obj.name
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        raise TypeError(f"정규화 JSON에는 float을 쓸 수 없다: {obj!r}")
    if isinstance(obj, (tuple, list)):
        return [_normalize(item) for item in obj]
    if isinstance(obj, Mapping):
        normalized: dict[str, JsonValue] = {}
        for key, value in obj.items():
            if not isinstance(key, str):
                raise TypeError(f"정규화 JSON의 키는 str이어야 한다: {key!r}")
            normalized[key] = _normalize(value)
        return normalized
    raise TypeError(f"정규화 JSON으로 쓸 수 없는 타입이다: {type(obj).__name__}")


def canonical_json(obj: object) -> str:
    """키 정렬, 공백 없음, ASCII 전용 JSON 문자열."""
    return json.dumps(
        _normalize(obj),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _spec_to_canonical(spec: WorldSpec) -> dict[str, JsonValue]:
    """`static_hash`의 입력: 격자·규칙·collision_seed(DD-13)."""
    rules: dict[str, JsonValue] = {
        f.name: _normalize(getattr(spec.rules, f.name)) for f in fields(spec.rules)
    }
    return {
        "grid": {
            "width": spec.grid.width,
            "height": spec.grid.height,
            "tiles": [[tile.name for tile in row] for row in spec.grid.tiles],
        },
        "rules": rules,
        "collision_seed": spec.collision_seed,
    }


def static_hash(spec: WorldSpec) -> str:
    """에피소드 동안 변하지 않는 부분의 SHA-256 hex. 초기 상태에 한 번 기록한다."""
    return sha256_hex(canonical_json(_spec_to_canonical(spec)))


def state_to_canonical(spec_hash: str, state: WorldState) -> dict[str, JsonValue]:
    """Tick 체크섬의 입력(DD-13). 값은 이미 JSON 형태라 JSON 왕복 뒤에도 같다.

    `agents`: `[id, x, y, energy, inventory, status]`를 agent_id 순으로.
    `resources`: `[x, y, type, amount]`를 `(y, x)` 순으로. 수량 0인 자원은 상태에 없다.
    """
    agents: list[JsonValue] = [
        [a.agent_id, a.position.x, a.position.y, a.energy, a.inventory, a.status.name]
        for a in sorted(state.agents, key=lambda a: a.agent_id)
    ]
    resources: list[JsonValue] = [
        [p.x, p.y, r.type.name, r.amount]
        for p, r in sorted(state.resources.items(), key=lambda item: yx_key(item[0]))
    ]
    return {"static": spec_hash, "tick": state.tick, "agents": agents, "resources": resources}


def state_checksum(spec_hash: str, state: WorldState) -> str:
    """Tick 이후 상태의 SHA-256 hex. run_id·시각·latency·관측은 들어가지 않는다."""
    return sha256_hex(canonical_json(state_to_canonical(spec_hash, state)))

"""CO-01 협력 시나리오 공통 설정. 기존 resource_race 로더와 독립적이다."""

import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

from mas_sandbox.core.communication import RadioLimits
from mas_sandbox.scenarios.config import ConfigError


@dataclass(frozen=True)
class CooperationConfig:
    width: int = 20
    height: int = 20
    agents: int = 3
    max_ticks: int = 200
    initial_energy: int = 100
    max_energy: int = 100
    energy_per_tick: int = 1
    supply_gain: int = 20
    supply_cells: int = 8
    vision_radius: int = 3
    messages_per_tick: int = 1
    messages_per_episode: int = 20
    message_bytes: int = 256
    message_ttl: int = 10
    bid_ticks: int = 3
    lease_ticks: int = 10

    def radio_limits(self, *, enabled: bool = True, unlimited: bool = False) -> RadioLimits:
        """A군은 송신 금지, F군은 판당 제한만 해제한다."""
        return RadioLimits(
            enabled=enabled,
            per_tick=self.messages_per_tick,
            per_episode=None if unlimited else self.messages_per_episode,
            max_bytes=self.message_bytes,
            ttl=self.message_ttl,
        )

    def __post_init__(self) -> None:
        for item in fields(self):
            value = getattr(self, item.name)
            minimum = 0 if item.name == "supply_cells" else 1
            if type(value) is not int or value < minimum:
                raise ConfigError(f"{item.name}은 {minimum} 이상의 정수여야 한다", key=item.name)
        if self.agents != 3:
            raise ConfigError("협력 실험은 3인 전용이다", key="agents")
        if self.initial_energy > self.max_energy:
            raise ConfigError("초기 에너지가 최대 에너지를 넘었다", key="initial_energy")
        # 서로 다른 시작점 3개, 화물 1개, 출구 1개. 실제 도달성은 생성기가 확인한다.
        if self.supply_cells + self.agents + 2 > self.width * self.height:
            raise ConfigError("필수 배치에 필요한 칸이 부족하다", key="supply_cells")


def load_cooperation_config(path: Path) -> CooperationConfig:
    try:
        with path.open("rb") as stream:
            data = tomllib.load(stream)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"협력 설정을 읽을 수 없다: {path}: {exc}") from exc
    if set(data) != {"cooperation"} or not isinstance(data["cooperation"], dict):
        raise ConfigError("[cooperation] 표 하나만 허용한다", key="cooperation")
    settings = data["cooperation"]
    unknown = settings.keys() - {item.name for item in fields(CooperationConfig)}
    if unknown:
        key = min(unknown)
        raise ConfigError(f"알 수 없는 협력 설정: {key}", key=key)
    return CooperationConfig(**settings)

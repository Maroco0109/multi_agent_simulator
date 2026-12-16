"""관찰 Viewer의 컨트롤러와 프레임 소스(F11, PLAN §12.1, DD-28). Pygame을 import하지 않는다.

- `FrameSource`는 Viewer가 보여 줄 프레임(Tick을 처리한 뒤의 상태)을 차례로 내놓는다.
  - `LiveSource`: `EpisodeRunner.step()`을 부른다. reset은 같은 설정·시드로 Runner를 새로 만든다.
  - `ReplaySource`: `load_run()`이 읽은 기록을 `iter_frames()`의 스냅샷 그대로 재생한다(DD-21
    "보기"). 엔진과 정책을 부르지 않고 기록 파일을 다시 열지 않는다.
- `ViewerController`는 재생·정지·한 Tick·속도·리셋·Agent 선택·관측 모드를 맡는다. Tick 진행은
  경과 시간 누적기로 하고 속도는 진행 빈도만 바꾼다. 어느 속도로 진행해도 프레임 열은 같다.

Viewer는 규칙을 구현하지 않는다. 상태는 Runner·기록이 준 것을 그대로 쓰고, 관측은 F04
`build_observation()`의 결과(기록된 관측이 있으면 그 기록)를 쓴다.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.core.models import (
    GridMap,
    Position,
    Resource,
    ResourceType,
    WorldSpec,
    WorldState,
)
from mas_sandbox.core.observation import Observation, build_all, build_observation
from mas_sandbox.runner import EpisodeRunner
from mas_sandbox.scenarios.config import ScenarioConfig
from mas_sandbox.telemetry.replay import RecordedRun, iter_frames, observation_at
from mas_sandbox.telemetry.schema import agent_to_dict

SPEEDS: tuple[int, ...] = (1, 2, 5, 10, 30)
"""고를 수 있는 재생 속도(초당 Tick 수). `+`/`-`가 이 순서로 오르내린다."""

DEFAULT_SPEED = 5

LOG_LIMIT = 200
"""컨트롤러가 들고 있는 최근 이벤트 줄 수. 화면은 그중 마지막 몇 줄만 보여 준다."""


@dataclass(frozen=True)
class Vision:
    """Agent 하나가 Tick `tick`에 결정하며 받은 관측 중 화면에 필요한 것(F04 `Observation` 요약).

    `cells`는 보이는 칸, `resources`·`agents`는 그 안의 자원과 다른 ACTIVE Agent의 위치다.
    `position`·`energy`·`inventory`는 관측의 자기 상태(Tick 시작 값)다. `recorded`는 기록된 관측을
    읽었으면 참, 상태로 다시 계산했으면 거짓이다.
    """

    agent_id: str
    tick: int
    position: Position
    energy: int
    inventory: int
    cells: frozenset[Position]
    resources: Mapping[Position, Resource]
    agents: Mapping[str, Position]
    recorded: bool


def vision_from_observation(observation: Observation, *, recorded: bool = False) -> Vision:
    me = observation.self_state
    return Vision(
        agent_id=me.agent_id,
        tick=observation.tick,
        position=me.position,
        energy=me.energy,
        inventory=me.inventory,
        cells=frozenset(view.position for view in observation.visible_tiles),
        resources={r.position: Resource(r.type, r.amount) for r in observation.visible_resources},
        agents={a.agent_id: a.position for a in observation.visible_agents},
        recorded=recorded,
    )


def _field(doc: object, key: str) -> object:
    if not isinstance(doc, Mapping) or key not in doc:
        raise ValueError(f"관측 기록에 {key!r}가 없다")
    return doc[key]


def _int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"정수가 아니다: {value!r}")
    return value


def _items(value: object) -> list[object]:
    if not isinstance(value, list):
        raise ValueError(f"목록이 아니다: {type(value).__name__}")
    return value


def _position(value: object, grid: GridMap) -> Position:
    """격자 안 좌표 `[x, y]`. 격자 밖이면 화면 밖(패널 위)에 그려지거나 Pygame이 받지 않는 큰
    정수가 되므로 형식 오류로 본다."""
    items = _items(value)
    if len(items) != 2:
        raise ValueError(f"좌표는 [x, y]여야 한다: {value!r}")
    position = Position(_int(items[0]), _int(items[1]))
    if not grid.in_bounds(position):
        raise ValueError(f"격자 {grid.width}x{grid.height} 밖의 좌표: {value!r}")
    return position


def vision_from_dict(agent_id: str, doc: object, *, grid: GridMap, tick: int) -> Vision:
    """Tick `tick`에 기록된 `agent_id`의 관측(`Observation.to_dict()` 형식, F08)을 읽는다.

    `load_run()`은 관측이 객체인지까지만 보므로 안쪽은 여기서 확인한다. 형식이 틀리거나, 좌표가
    `grid` 밖이거나, 관측의 tick·agent_id가 기대와 다르면 `ValueError`이고 부르는 쪽은 상태로 다시
    계산한다. 값이 엔진의 관측과 같은지는 보지 않는다(그것은 `verify_run()`의 일이다).
    """
    if _int(_field(doc, "tick")) != tick:
        raise ValueError(f"관측의 tick이 {tick}이 아니다")
    me = _field(doc, "self_state")
    if _field(me, "agent_id") != agent_id:
        raise ValueError(f"관측의 self_state.agent_id가 {agent_id}가 아니다")
    resources: dict[Position, Resource] = {}
    for item in _items(_field(doc, "visible_resources")):
        kind = _field(item, "type")
        if not isinstance(kind, str) or kind not in ResourceType.__members__:
            raise ValueError(f"알 수 없는 자원 종류: {kind!r}")
        resources[_position(_field(item, "position"), grid)] = Resource(
            ResourceType[kind], _int(_field(item, "amount"))
        )
    agents: dict[str, Position] = {}
    for item in _items(_field(doc, "visible_agents")):
        other = _field(item, "agent_id")
        if not isinstance(other, str):
            raise ValueError(f"agent_id가 문자열이 아니다: {other!r}")
        agents[other] = _position(_field(item, "position"), grid)
    return Vision(
        agent_id=agent_id,
        tick=tick,
        position=_position(_field(me, "position"), grid),
        energy=_int(_field(me, "energy")),
        inventory=_int(_field(me, "inventory")),
        cells=frozenset(
            _position(_field(item, "position"), grid)
            for item in _items(_field(doc, "visible_tiles"))
        ),
        resources=resources,
        agents=agents,
        recorded=True,
    )


@dataclass(frozen=True)
class ViewFrame:
    """Viewer가 그리는 프레임 하나. `state`는 Tick `tick`을 처리한 뒤의 상태다(0이면 초기 상태).

    - `records`: 그 Tick의 Agent 기록. events 줄의 `agents`와 같은 형식(F08 `agent_to_dict`)이고
      Tick 0이면 빈 tuple이다. Replay에서는 파일에서 읽은 그대로라 값의 타입을 믿지 않는다.
    - `checksum`: `state`의 체크섬(Replay는 기록된 값).
    - `done`: 에피소드가 이 Tick에서 끝났다. 중단된 기록의 마지막 프레임은 `done`이 아니다.
    - `visions`: Agent별로 관측 모드에서 보여 줄 관측. Tick `tick`에 결정하며 받은 관측(프레임
      `tick - 1`의 상태로 만든 것, DD-02)이고, 이 Tick을 ACTIVE로 시작하지 않은 Agent는 마지막으로
      받은 관측이다. 프레임 0은 Tick 1의 관측(초기 상태로 만든 것)이다. 만들 수 없으면 빠진다.
    - `next_visions`: 이 프레임의 `state`로 만든 Tick `tick + 1`의 관측. `state`에서 ACTIVE인
      Agent만 있다. 전체 보기의 시야 마름모는 이것으로 그려 Agent가 그려진 위치를 중심으로 한다
      (`visions`는 Tick 시작 위치가 중심이라 이동한 Agent와 한 칸 어긋난다). 끝난 에피소드의
      마지막 프레임에는 ACTIVE Agent가 없어(엔진이 `max_ticks`에서 TIMED_OUT으로 바꾼다) 비어
      있다. 만들 수 없으면 빠진다.
    """

    tick: int
    spec: WorldSpec
    state: WorldState
    records: tuple[Mapping[str, object], ...]
    checksum: str
    done: bool
    termination_reason: str | None
    visions: Mapping[str, Vision]
    next_visions: Mapping[str, Vision]


@dataclass(frozen=True)
class SourceInfo:
    """프레임 소스의 고정 정보. `name`은 시나리오 이름(live) 또는 run_id(replay)다."""

    mode: Literal["live", "replay"]
    name: str
    seed: int | None
    policies: Mapping[str, str]
    """agent_id → policy_id. 기록에서 알 수 없으면 `"?"`."""


class FrameSource(Protocol):
    @property
    def info(self) -> SourceInfo: ...

    def current(self) -> ViewFrame: ...

    def advance(self) -> ViewFrame | None:
        """다음 프레임. 끝이면 `None`이고 현재 프레임은 그대로다."""
        ...

    def reset(self) -> ViewFrame:
        """Tick 0으로 돌아간다."""
        ...


class LiveSource:
    """`EpisodeRunner`로 에피소드를 진행하며 프레임을 만든다.

    인자는 `EpisodeRunner`와 같고 리스너는 받지 않는다(Viewer는 기록하지 않는다, DD-28). reset은
    같은 인자로 Runner를 새로 만들므로 같은 프레임 열이 다시 나온다. Runner 생성 오류
    (`ValueError` 등)는 생성자에서 그대로 낸다.
    """

    def __init__(
        self,
        scenario: ScenarioConfig,
        seed: int,
        lineup: Sequence[str],
        *,
        policy_params: Mapping[str, Mapping[str, object]] | None = None,
        policy_seed: int | None = None,
    ) -> None:
        self._runner = EpisodeRunner(
            scenario, seed, lineup, policy_params=policy_params, policy_seed=policy_seed
        )
        self._spec_hash = static_hash(self._runner.spec)
        self._info = SourceInfo(
            mode="live", name=scenario.name, seed=seed, policies=dict(self._runner.assignments)
        )
        self._frame = self._initial_frame()

    @property
    def info(self) -> SourceInfo:
        return self._info

    @property
    def runner(self) -> EpisodeRunner:
        """지금 진행 중인 Runner. reset하면 바뀐다."""
        return self._runner

    def _upcoming(self, state: WorldState) -> dict[str, Vision]:
        """`state`에서 ACTIVE인 Agent들이 다음 Tick에 받을 관측. Runner가 다음 step에서 같은
        상태로 만드는 관측과 같다."""
        runner = self._runner
        observations = build_all(runner.spec, state, runner.public_rules)
        return {aid: vision_from_observation(o) for aid, o in observations.items()}

    def _initial_frame(self) -> ViewFrame:
        runner = self._runner
        upcoming = self._upcoming(runner.state)
        return ViewFrame(
            tick=0,
            spec=runner.spec,
            state=runner.state,
            records=(),
            checksum=state_checksum(self._spec_hash, runner.state),
            done=False,
            termination_reason=None,
            visions=upcoming,
            next_visions=upcoming,
        )

    def current(self) -> ViewFrame:
        return self._frame

    def advance(self) -> ViewFrame | None:
        if self._runner.done:
            return None
        tick = self._runner.step()
        result = tick.result
        visions = dict(self._frame.visions)
        visions.update((aid, vision_from_observation(o)) for aid, o in tick.observations.items())
        self._frame = ViewFrame(
            tick=result.tick,
            spec=self._runner.spec,
            state=result.state,
            records=tuple(
                agent_to_dict(record, decision)
                for record, decision in zip(result.records, tick.decisions, strict=True)
            ),
            checksum=result.checksum,
            done=result.terminated,
            termination_reason=result.termination_reason,
            visions=visions,
            next_visions=self._upcoming(result.state),
        )
        return self._frame

    def reset(self) -> ViewFrame:
        # 첫 Runner가 정리해 둔 값(lineup 사본, 파라미터 사본, policy_seed)으로 다시 만든다.
        # 부른 쪽이 넘긴 list·dict를 그 뒤에 바꿔도 reset 결과는 그대로다.
        old = self._runner
        self._runner = EpisodeRunner(
            old.scenario,
            old.seed,
            tuple(old.assignments[agent_id] for agent_id in old.spec.agent_ids),
            policy_params=old.policy_params,
            policy_seed=old.policy_seed,
        )
        self._frame = self._initial_frame()
        return self._frame


def _replay_policies(run: RecordedRun) -> dict[str, str]:
    """manifest `lineup`의 agent_id → policy_id. `load_run()`이 lineup을 검사하지 않으므로 형식이
    맞는 항목만 쓴다."""
    found: dict[str, str] = {}
    lineup = run.manifest.get("lineup")
    for item in lineup if isinstance(lineup, list) else ():
        if isinstance(item, Mapping):
            agent_id, policy_id = item.get("agent_id"), item.get("policy_id")
            if isinstance(agent_id, str) and isinstance(policy_id, str):
                found[agent_id] = policy_id
    return {agent_id: found.get(agent_id, "?") for agent_id in run.spec.agent_ids}


class ReplaySource:
    """기록된 실행을 재생한다. 프레임은 생성할 때 모두 만들어 두고, 이후 파일·엔진·정책을 다시
    부르지 않는다.

    관측은 기록된 관측을 먼저 쓰고, 기록되지 않았거나 형식이 틀리면 직전 프레임 상태와
    `public_rules`로 다시 계산한다(F10 `observation_at()`). 다시 계산할 수 없으면(규칙이 바뀐 옛
    기록 등) 그 Agent의 관측을 비운다.
    """

    def __init__(self, run: RecordedRun) -> None:
        self.run = run
        seed = run.manifest.get("seed")
        run_id = run.manifest.get("run_id")
        self._info = SourceInfo(
            mode="replay",
            # `replay . --view`면 `Path(".").name`이 빈 문자열이다.
            name=run_id if isinstance(run_id, str) and run_id else run.run_dir.resolve().name,
            seed=seed if isinstance(seed, int) and not isinstance(seed, bool) else None,
            policies=_replay_policies(run),
        )
        self._frames = self._build_frames()
        self._index = 0

    @property
    def info(self) -> SourceInfo:
        return self._info

    def _visions(self, tick: int, before: WorldState) -> dict[str, Vision]:
        """Tick `tick`(1부터)을 ACTIVE로 시작한 Agent들의 관측. `before`는 그 Tick 시작 상태다.
        `tick`이 기록된 마지막 Tick 다음이면(마지막 프레임의 다음 관측) 상태로 만든다."""
        run = self.run
        recorded = run.ticks[tick - 1].get("observations") if tick <= len(run.ticks) else None
        visions: dict[str, Vision] = {}
        for agent_id in before.active_ids():
            if isinstance(recorded, Mapping) and agent_id in recorded:
                try:
                    vision = vision_from_dict(
                        agent_id, recorded[agent_id], grid=run.spec.grid, tick=tick
                    )
                except ValueError:
                    pass  # 형식이 틀린 기록은 다시 계산한다.
                else:
                    # 자기 위치가 Tick 시작 상태와 다른 기록도 다시 계산한다. 시야 마름모가
                    # 그려진 Agent를 중심으로 하는 것은 이 위치에 기댄다.
                    if vision.position == before.agent(agent_id).position:
                        visions[agent_id] = vision
                        continue
            try:
                if tick <= len(run.ticks):
                    observation = observation_at(run, tick, agent_id)
                else:  # 기록되지 않은 Tick: 마지막 프레임 상태로 만든 다음 관측
                    observation = build_observation(run.spec, before, agent_id, run.public_rules)
            except (ValueError, KeyError):
                continue
            visions[agent_id] = vision_from_observation(observation)
        return visions

    def _build_frames(self) -> tuple[ViewFrame, ...]:
        run = self.run
        frames: list[ViewFrame] = []
        visions: dict[str, Vision] = {}
        upcoming: dict[str, Vision] = {}
        for replay in iter_frames(run):
            # 프레임 k의 `visions`는 직전 프레임에서 만든 Tick k의 관측으로 갱신하고, 이 프레임
            # 상태로 Tick k+1의 관측을 만든다. 관측마다 한 번만 만든다. 기록된 다음 Tick이 없는
            # 프레임(중단된 기록의 마지막, Tick 없는 기록의 프레임 0)만 상태로 다시 계산한다.
            nxt = self._visions(replay.tick + 1, replay.state)
            if replay.tick == 0:
                visions = nxt
                checksum, done, reason = str(run.initial["checksum"]), False, None
            else:
                visions = {**visions, **upcoming}
                line = run.ticks[replay.tick - 1]
                # load_run이 타입을 확인했다(checksum str, terminated bool, 이유 str|None).
                checksum = str(line["checksum"])
                done = line["terminated"] is True
                raw_reason = line["termination_reason"]
                reason = raw_reason if isinstance(raw_reason, str) else None
            frames.append(
                ViewFrame(
                    tick=replay.tick,
                    spec=run.spec,
                    state=replay.state,
                    records=replay.records,
                    checksum=checksum,
                    done=done,
                    termination_reason=reason,
                    visions=visions,
                    next_visions=nxt,
                )
            )
            upcoming = nxt
        return tuple(frames)

    @property
    def frames(self) -> tuple[ViewFrame, ...]:
        return self._frames

    def current(self) -> ViewFrame:
        return self._frames[self._index]

    def advance(self) -> ViewFrame | None:
        if self._index + 1 >= len(self._frames):
            return None
        self._index += 1
        return self._frames[self._index]

    def reset(self) -> ViewFrame:
        self._index = 0
        return self._frames[0]


def _text(value: object, limit: int = 40) -> str:
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "~"


def action_text(action: object) -> str:
    """기록된 행동 dict(`{"type": "MOVE", "direction": "E"}`)를 `MOVE E`처럼. 형식이 틀리면 repr."""
    if isinstance(action, Mapping) and "type" in action:
        direction = action.get("direction")
        return _text(action["type"]) + ("" if direction is None else f" {_text(direction)}")
    return "-" if action is None else _text(repr(action))


def describe_events(frame: ViewFrame) -> list[str]:
    """프레임의 눈에 띄는 일(fallback, 실패한 행동, 수집, 상태 변화, 종료)을 한 줄씩.

    성공한 MOVE·WAIT은 넣지 않는다. 기록의 값은 문자열로만 다룬다(Replay 기록은 형식을 믿지
    않는다).
    """
    t = frame.tick
    lines: list[str] = []
    for record in frame.records:
        agent_id = _text(record.get("agent_id"))
        fallback = record.get("fallback")
        if isinstance(fallback, Mapping):
            lines.append(f"t{t} {agent_id} fallback {_text(fallback.get('reason'))}")
        outcome = record.get("outcome")
        if outcome != "SUCCESS":
            action = action_text(record.get("submitted_action"))
            lines.append(f"t{t} {agent_id} {action} failed: {_text(outcome)}")
        elif (collected := record.get("collected")) is not None:
            lines.append(f"t{t} {agent_id} collected {_text(collected)}")
        status = record.get("status_after")
        if status != "ACTIVE":
            lines.append(f"t{t} {agent_id} -> {_text(status)}")
    if frame.done:
        lines.append(f"t{t} episode end: {_text(frame.termination_reason)}")
    return lines


class ViewerController:
    """Viewer 조작. 화면을 모르며 `update()`를 부르는 쪽(렌더러 루프, 테스트)이 시간을 진행시킨다.

    - `update()`는 생성자에서 받은 `clock`으로 경과 시간을 재고, 재생 중이면 누적 시간이
      `1/speed`초를 넘을 때마다 다음 프레임을 가져온다. 한 번에 따라잡는 Tick은 1초 분량
      (`speed`개)까지이고 남은 시간은 버린다(창을 끌어 루프가 멈췄다가 돌아와도 한꺼번에 수백
      Tick이 넘어가지 않게).
    - `step()`은 재생을 멈추고 한 Tick 나아간다. 끝에 닿으면 `ended`가 참이 되고 재생이 멈춘다.
    - `reset()`은 Tick 0으로 돌아가 멈춘다. 선택 Agent·관측 모드·속도는 그대로다.
    """

    def __init__(
        self,
        source: FrameSource,
        clock: Callable[[], float] = time.monotonic,
        *,
        speed: int = DEFAULT_SPEED,
    ) -> None:
        if speed not in SPEEDS:
            raise ValueError(f"speed는 {SPEEDS} 중 하나여야 한다: {speed!r}")
        self.source = source
        self._clock = clock
        self.frame = source.current()
        self.agent_ids: tuple[str, ...] = self.frame.spec.agent_ids
        self.selected = self.agent_ids[0]
        self.speed = speed
        self.playing = False
        self.observation_view = False
        self.ended = self.frame.done
        self.log: deque[str] = deque(maxlen=LOG_LIMIT)
        self.last_records: dict[str, tuple[int, Mapping[str, object]]] = {}
        """agent_id → (Tick, 그 Agent의 마지막 기록). 비활성 Agent의 마지막 행동도 보여 준다."""
        self._last = clock()
        self._carry = 0.0

    # 재생 -------------------------------------------------------------------

    def play(self) -> None:
        if self.ended or self.playing:
            return
        self.playing = True
        self._last = self._clock()
        self._carry = 0.0

    def pause(self) -> None:
        self.playing = False
        self._carry = 0.0

    def toggle_play(self) -> None:
        if self.playing:
            self.pause()
        else:
            self.play()

    def step(self) -> None:
        self.pause()
        self._advance()

    def set_speed(self, ticks_per_sec: int) -> None:
        if ticks_per_sec not in SPEEDS:
            raise ValueError(f"속도는 {SPEEDS} 중 하나여야 한다: {ticks_per_sec!r}")
        self.speed = ticks_per_sec
        self._carry = 0.0

    def faster(self) -> None:
        self.set_speed(SPEEDS[min(SPEEDS.index(self.speed) + 1, len(SPEEDS) - 1)])

    def slower(self) -> None:
        self.set_speed(SPEEDS[max(SPEEDS.index(self.speed) - 1, 0)])

    def reset(self) -> None:
        self.pause()
        self.frame = self.source.reset()
        self.ended = self.frame.done
        self.log.clear()
        self.last_records.clear()

    def update(self) -> int:
        """시간을 진행시킨다. 이번에 나아간 Tick 수를 돌려준다."""
        now = self._clock()
        elapsed, self._last = now - self._last, now
        if not self.playing:
            return 0
        self._carry += max(0.0, elapsed)
        due = int(self._carry * self.speed)
        if due > self.speed:
            due, self._carry = self.speed, 0.0
        else:
            self._carry -= due / self.speed
        advanced = 0
        while advanced < due and self._advance():
            advanced += 1
        return advanced

    def _advance(self) -> bool:
        if self.ended:
            self.pause()
            return False
        frame = self.source.advance()
        if frame is None:
            self.ended = True
            self.pause()
            return False
        self.frame = frame
        for record in frame.records:
            agent_id = record.get("agent_id")
            if isinstance(agent_id, str):
                self.last_records[agent_id] = (frame.tick, record)
        self.log.extend(describe_events(frame))
        if frame.done:
            self.ended = True
            self.pause()
        return True

    # 선택과 보기 -------------------------------------------------------------

    def select_agent(self, agent_id: str) -> None:
        if agent_id not in self.agent_ids:
            raise KeyError(agent_id)
        self.selected = agent_id

    def select_index(self, index: int) -> bool:
        """`index`(0부터)번째 Agent를 고른다. 없는 번호면 무시하고 거짓."""
        if not 0 <= index < len(self.agent_ids):
            return False
        self.selected = self.agent_ids[index]
        return True

    def select_next(self) -> None:
        self.selected = self.agent_ids[
            (self.agent_ids.index(self.selected) + 1) % len(self.agent_ids)
        ]

    def toggle_view(self) -> None:
        """전체 월드와 선택 Agent 관측 보기를 오간다."""
        self.observation_view = not self.observation_view

    def vision(self) -> Vision | None:
        """선택 Agent가 이 프레임의 Tick에 결정하며 받은 관측(관측 모드). 그 Tick을 ACTIVE로
        시작하지 않았으면 마지막으로 받은 관측, 없으면 `None`."""
        return self.frame.visions.get(self.selected)

    def next_vision(self) -> Vision | None:
        """선택 Agent가 이 프레임 상태에서 다음 Tick에 받을 관측(전체 보기의 시야). 그 Agent가
        ACTIVE가 아니거나 만들 수 없었으면 `None`."""
        return self.frame.next_visions.get(self.selected)

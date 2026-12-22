"""F07 Runner 인수 테스트 T-F07-01~03과 리스너·생성자 계약.

작은 맵(7×5, Agent 3명이 서로 보이는 거리)을 `tmp_path`에 만들어 쓴다. 가짜 정책은 Runner 모듈의
`make_policy`를 바꿔 끼워 넣는다(정책 등록표는 읽기 전용이다).
"""

import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import cast

import pytest

import mas_sandbox.core.engine as engine_module
import mas_sandbox.core.observation as observation_module
import mas_sandbox.runner.episode as episode_module
from mas_sandbox.core.actions import Action, ActionType, Outcome
from mas_sandbox.core.engine import TickResult
from mas_sandbox.core.models import (
    AgentStatus,
    Direction,
    Position,
    TileType,
    WorldSpec,
    WorldState,
)
from mas_sandbox.core.observation import Observation, PublicRules
from mas_sandbox.core.rng import DeterministicRng, derive_seed
from mas_sandbox.policies import AgentPolicy, MetadataValue, PolicyConfigError, PolicyDecision
from mas_sandbox.runner import (
    TEXT_LIMIT,
    EpisodeResult,
    EpisodeRunner,
    Fallback,
    TickFrame,
)
from mas_sandbox.scenarios.config import ScenarioConfig, load_scenario_config

# 좌석 1 (1,1)의 북쪽은 벽. 시야 반경 5라 세 Agent가 처음부터 서로 보인다.
TINY_MAP = """\
#######
#1.2.E#
#.....#
#..3..#
#######
"""
TINY_TOML = """\
[scenario]
name = "resource_race"
map = "tiny.txt"
agents = 3
max_ticks = 20

[vision]
radius = 5

[resources]
supply_cells = 1
loot_cells = 2
"""

Behavior = Callable[[Observation], object]
RRR = ["random"] * 3
RGG = ["random", "greedy", "greedy"]


@pytest.fixture
def tiny(tmp_path: Path) -> ScenarioConfig:
    (tmp_path / "tiny.txt").write_text(TINY_MAP, encoding="utf-8")
    path = tmp_path / "tiny.toml"
    path.write_text(TINY_TOML, encoding="utf-8")
    return load_scenario_config(path)


class ScriptedPolicy:
    """`behave(observation)`의 반환값을 그대로 돌려주는 가짜 정책. 잘못된 반환도 그대로 낸다."""

    version = "test"

    def __init__(self, policy_id: str, behave: Behavior) -> None:
        self.policy_id = policy_id
        self._behave = behave
        self.agent_id: str | None = None
        self.seed: int | None = None

    @property
    def params(self) -> Mapping[str, MetadataValue]:
        return {}

    def reset(self, *, agent_id: str, seed: int) -> None:
        self.agent_id = agent_id
        self.seed = seed

    def decide(self, observation: Observation) -> PolicyDecision:
        return cast(PolicyDecision, self._behave(observation))


def use_scripted(monkeypatch: pytest.MonkeyPatch, behaviors: Mapping[str, Behavior]) -> None:
    """Runner가 정책 id `behaviors`의 키로 `ScriptedPolicy`를 만들게 한다."""

    def factory(policy_id: str, params: Mapping[str, object] | None = None) -> AgentPolicy:
        return ScriptedPolicy(policy_id, behaviors[policy_id])

    monkeypatch.setattr(episode_module, "make_policy", factory)


def wait(observation: Observation) -> PolicyDecision:
    return PolicyDecision(Action.wait())


class RecordingListener:
    def __init__(self) -> None:
        self.events: list[tuple[object, ...]] = []
        self.frames: list[TickFrame] = []
        self.runner: EpisodeRunner | None = None

    def on_start(self, runner: EpisodeRunner) -> None:
        self.runner = runner
        self.events.append(("start", runner.state.tick))

    def on_tick(self, frame: TickFrame) -> None:
        assert self.runner is not None
        # 상태 갱신 전에 불린다: runner.state는 아직 Tick 시작 상태다.
        self.events.append(("tick", frame.result.tick, self.runner.state.tick))
        self.frames.append(frame)

    def on_end(self, result: EpisodeResult) -> None:
        self.events.append(("end", result.ticks_run))

    def on_error(self, error: BaseException, last_tick: int) -> None:
        self.events.append(("error", type(error).__name__, last_tick))


def decisions_of(
    frames: list[TickFrame], agent_id: str
) -> list[episode_module.AgentDecisionRecord]:
    return [d for f in frames for d in f.decisions if d.agent_id == agent_id]


def records_of(frames: list[TickFrame], agent_id: str) -> list[engine_module.AgentTickRecord]:
    return [r for f in frames for r in f.result.records if r.agent_id == agent_id]


# 1단계: 준비 ------------------------------------------------------------------


def test_setup_assigns_policies_by_seat_and_derives_policy_seeds(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_scripted(monkeypatch, {"a": wait, "b": wait})
    runner = EpisodeRunner(tiny, 7, ["a", "b", "b"], policy_seed=99)

    assert runner.state.tick == 0
    assert runner.assignments == {"agent_01": "a", "agent_02": "b", "agent_03": "b"}
    assert runner.seed == 7 and runner.policy_seed == 99
    for agent_id, policy in runner.policies.items():
        assert isinstance(policy, ScriptedPolicy)
        assert policy.agent_id == agent_id
        assert policy.seed == derive_seed(99, "policy", agent_id)
    # 좌석마다 새 인스턴스다(DD-30).
    assert runner.policies["agent_02"] is not runner.policies["agent_03"]
    assert not runner.done and runner.result is None


def test_policy_seed_defaults_to_seed_and_only_changes_policies(tiny: ScenarioConfig) -> None:
    default = EpisodeRunner(tiny, 5, RRR)
    same = EpisodeRunner(tiny, 5, RRR, policy_seed=5)
    other = EpisodeRunner(tiny, 5, RRR, policy_seed=6)

    assert default.policy_seed == 5
    assert default.state == other.state  # 월드는 --seed만 본다
    same_result = same.run()
    assert default.run().checksums == same_result.checksums
    assert other.run().checksums != same_result.checksums


def test_policy_params_apply_to_every_seat_of_that_policy(tiny: ScenarioConfig) -> None:
    params = {"greedy": {"low_energy": 25}, "random": {}}
    runner = EpisodeRunner(tiny, 1, ["random", "greedy", "greedy"], policy_params=params)

    assert runner.policies["agent_02"].params["low_energy"] == 25
    assert runner.policies["agent_03"].params["low_energy"] == 25
    assert runner.policy_params == params


@pytest.mark.parametrize(
    ("lineup", "kwargs", "error", "match"),
    [
        (RRR[:2], {}, ValueError, r"정책 2개\(random, random\)가 scenario.agents\(3\)"),
        (["random", "foo", "random"], {}, PolicyConfigError, "알 수 없는 정책: 'foo'"),
        (RRR, {"policy_params": {"gredy": {}}}, PolicyConfigError, "알 수 없는 정책: 'gredy'"),
        (RGG, {"policy_params": {"greedy": {"nope": 1}}}, PolicyConfigError, "'nope'"),
        (RGG, {"policy_params": {"greedy": {"low_energy": -1}}}, PolicyConfigError, "low_energy"),
        (RRR, {"policy_seed": -1}, ValueError, "0 이상 2"),
    ],
    ids=["count", "unknown-policy", "unknown-param-policy", "unknown-param", "bad-value", "seed"],
)
def test_invalid_setup_is_rejected(
    tiny: ScenarioConfig,
    lineup: list[str],
    kwargs: dict[str, object],
    error: type[Exception],
    match: str,
) -> None:
    with pytest.raises(error, match=match):
        EpisodeRunner(tiny, 1, lineup, **kwargs)  # type: ignore[arg-type]


def test_params_of_registered_policy_outside_lineup_are_not_checked(tiny: ScenarioConfig) -> None:
    """실험의 lineup들이 같은 policy_params를 나눠 쓴다. lineup에 없는 정책은 만들지 않는다."""
    runner = EpisodeRunner(tiny, 1, RRR, policy_params={"greedy": {"nope": 1}})

    assert set(runner.assignments.values()) == {"random"}


def test_seed_out_of_range_and_string_lineup_are_rejected(tiny: ScenarioConfig) -> None:
    with pytest.raises(ValueError, match="0 이상 2"):
        EpisodeRunner(tiny, -1, RRR)
    with pytest.raises(ValueError, match="0 이상 2"):
        EpisodeRunner(tiny, 1 << 63, RRR)
    with pytest.raises(TypeError, match="목록"):
        EpisodeRunner(tiny, 1, "rrr")


# T-F07-01 동일 스냅샷 ----------------------------------------------------------


def test_all_observations_are_built_from_tick_start_before_any_decide(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-F07-01: 첫 decide() 전에 그 Tick의 관측 3개가 모두 만들어져 있고, 관측 속 다른 Agent의
    위치는 모두 Tick 시작 상태와 같다.

    decide() 안에서 assert하면 AssertionError가 Runner의 POLICY_ERROR fallback에 삼켜진다. 그래서
    어긋남은 목록에 모으고 run()이 끝난 뒤 단언하며, fallback이 하나도 없었는지도 본다.
    """
    log: list[tuple[str, str, int]] = []
    holder: dict[str, EpisodeRunner] = {}
    mismatches: list[tuple[int, str, str]] = []
    compared = 0

    original_build = observation_module.build_observation

    def spy_build(
        spec: WorldSpec, state: WorldState, agent_id: str, public_rules: PublicRules
    ) -> Observation:
        log.append(("build", agent_id, state.tick + 1))
        return original_build(spec, state, agent_id, public_rules)

    monkeypatch.setattr(observation_module, "build_observation", spy_build)

    def recording(observation: Observation) -> PolicyDecision:
        nonlocal compared
        runner = holder["runner"]
        me = observation.self_state.agent_id
        log.append(("decide", me, observation.tick))
        if observation.tick != runner.state.tick + 1:
            mismatches.append((observation.tick, me, "tick"))
        for view in observation.visible_agents:
            if view.position != runner.state.agent(view.agent_id).position:
                mismatches.append((observation.tick, me, view.agent_id))
            compared += 1
        # 움직여서 Tick마다 위치가 바뀌게 한다. 이동 가능한 방향을 Tick마다 돌아가며 고른다.
        moves = [a for a in observation.legal_actions if a.direction is not None]
        return PolicyDecision(moves[observation.tick % len(moves)] if moves else Action.wait())

    use_scripted(monkeypatch, {"rec": recording})
    listener = RecordingListener()
    runner = EpisodeRunner(tiny, 3, ["rec"] * 3, listeners=[listener])
    holder["runner"] = runner
    positions = {a.position for a in runner.state.agents}
    runner.run()

    assert mismatches == []
    assert all(d.fallback is None for f in listener.frames for d in f.decisions)

    by_tick: dict[int, list[tuple[str, str]]] = {}
    for kind, agent_id, tick in log:
        by_tick.setdefault(tick, []).append((kind, agent_id))
    assert sorted(by_tick) == list(range(1, 21))
    for tick, events in by_tick.items():
        kinds = [kind for kind, _ in events]
        n = kinds.count("build")
        assert n == kinds.count("decide") == 3, (tick, events)
        assert kinds == ["build"] * n + ["decide"] * n, (tick, events)  # 관측을 먼저 전부 만든다
        assert [a for k, a in events if k == "decide"] == sorted(runner.spec.agent_ids)
    # 빈 통과가 아니도록: 다른 Agent를 실제로 많이 봤고, Agent들이 실제로 움직였다.
    assert compared >= 20 * 3
    assert {a.position for a in runner.state.agents} != positions


# T-F07-02 fallback ------------------------------------------------------------


def test_policy_exception_becomes_wait_with_policy_error(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-F07-02: RuntimeError를 던지는 정책 → WAIT 제출, POLICY_ERROR, 에피소드는 계속된다."""

    def boom(observation: Observation) -> PolicyDecision:
        raise RuntimeError("boom " + "x" * 500)

    use_scripted(monkeypatch, {"boom": boom, "wait": wait})
    listener = RecordingListener()
    result = EpisodeRunner(tiny, 1, ["boom", "wait", "wait"], listeners=[listener]).run()

    assert result.ticks_run == 20  # 끝까지 진행했다(max_ticks)
    decisions = decisions_of(listener.frames, "agent_01")
    assert len(decisions) == 20
    for d in decisions:
        assert d.fallback is not None
        assert d.fallback.reason == "POLICY_ERROR"
        assert d.fallback.detail.startswith("RuntimeError: boom x")
        assert len(d.fallback.detail) == TEXT_LIMIT
        assert d.requested is None and d.reason_summary is None and d.metadata == {}
    assert {r.submitted for r in records_of(listener.frames, "agent_01")} == {Action.wait()}
    assert all(d.fallback is None for d in decisions_of(listener.frames, "agent_02"))


@pytest.mark.parametrize(
    ("returned", "detail"),
    [
        ("MOVE", "PolicyDecision이 아닌 str 반환: 'MOVE'"),
        (None, "PolicyDecision이 아닌 NoneType 반환"),
        (Action.wait(), "PolicyDecision이 아닌 Action 반환"),
        (PolicyDecision(cast(Action, "MOVE")), "action이 Action이 아닌 str: 'MOVE'"),
        (PolicyDecision(Action.wait(), cast(str, 123)), "reason_summary가 str이 아닌 int"),
    ],
    ids=["string", "none", "bare-action", "decision-with-string-action", "int-reason"],
)
def test_bad_return_becomes_wait(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch, returned: object, detail: str
) -> None:
    """T-F07-02: 문자열 "MOVE" 등 잘못된 반환 → BAD_RETURN, WAIT 제출."""
    use_scripted(monkeypatch, {"bad": lambda observation: returned, "wait": wait})
    runner = EpisodeRunner(tiny, 1, ["bad", "wait", "wait"])
    frame = runner.step()

    decision = frame.decisions[0]
    assert decision.agent_id == "agent_01"
    assert decision.fallback is not None
    assert decision.fallback.reason == "BAD_RETURN"
    assert decision.fallback.detail.startswith(detail)
    assert decision.requested is None
    assert frame.result.records[0].submitted == Action.wait()
    runner.run()  # 에피소드는 계속된다
    assert runner.done


def test_illegal_but_well_formed_action_is_not_a_fallback(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-F07-02: 벽으로 가는 정상 PolicyDecision → fallback 없음, outcome BLOCKED_WALL."""
    north = PolicyDecision(Action.move(Direction.N), "벽으로")
    use_scripted(monkeypatch, {"north": lambda observation: north, "wait": wait})
    runner = EpisodeRunner(tiny, 1, ["north", "wait", "wait"])
    assert runner.state.agent("agent_01").position == Position(1, 1)

    frame = runner.step()

    decision = frame.decisions[0]
    assert decision.fallback is None
    assert decision.requested == {"type": "MOVE", "direction": "N"}
    record = frame.result.records[0]
    assert record.submitted == Action.move(Direction.N)
    assert record.outcome is Outcome.BLOCKED_WALL
    assert record.position_after == Position(1, 1)


def test_fallback_survives_hostile_exception_and_repr(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """메시지를 만들다 예외가 나는 예외, repr이 예외를 내는 반환값도 에피소드를 멈추지 않는다."""

    class BadMessage(Exception):
        def __str__(self) -> str:
            raise ValueError("no message")

    class BadRepr:
        def __repr__(self) -> str:
            raise ValueError("no repr")

    def raise_bad(observation: Observation) -> PolicyDecision:
        raise BadMessage

    use_scripted(monkeypatch, {"e": raise_bad, "r": lambda observation: BadRepr(), "wait": wait})
    frame = EpisodeRunner(tiny, 1, ["e", "r", "wait"]).step()

    first, second, _ = frame.decisions
    assert first.fallback == Fallback("POLICY_ERROR", "BadMessage: <메시지를 읽을 수 없음>")
    assert second.fallback is not None and second.fallback.reason == "BAD_RETURN"
    assert "BadRepr" in second.fallback.detail


def test_keyboard_interrupt_is_not_swallowed(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DD-24: KeyboardInterrupt 같은 BaseException은 fallback으로 삼키지 않고, 리스너에 알린다."""

    def interrupt(observation: Observation) -> PolicyDecision:
        raise KeyboardInterrupt

    use_scripted(monkeypatch, {"i": interrupt, "wait": wait})
    listener = RecordingListener()
    runner = EpisodeRunner(tiny, 1, ["wait", "i", "wait"], listeners=[listener])

    with pytest.raises(KeyboardInterrupt):
        runner.step()
    assert listener.events == [("start", 0), ("error", "KeyboardInterrupt", 0)]


@pytest.mark.parametrize(
    ("mutate", "detail"),
    [
        (lambda m: m.update(ratio=0.5), "metadata['ratio']는 str·int·bool"),
        (lambda m: m.update(big=10**5000), "metadata['big']는 -2^63 이상"),
        (lambda m: m.update({1: "a"}), "metadata 키는 str"),
    ],
    ids=["float", "huge-int", "int-key"],
)
def test_metadata_changed_after_construction_is_bad_return(
    tiny: ScenarioConfig,
    monkeypatch: pytest.MonkeyPatch,
    mutate: Callable[[dict[object, object]], None],
    detail: str,
) -> None:
    """PolicyDecision은 만들 때 metadata를 검사하지만, 정책이 그 뒤에 dict를 고칠 수 있다. Runner가
    기록할 때 다시 검사해 F08 기록 단계(float·큰 int를 거절)에서 에피소드가 멈추지 않게 한다."""

    def sneaky(observation: Observation) -> PolicyDecision:
        decision = PolicyDecision(Action.wait(), "ok", {"rule": 1})
        mutate(cast(dict[object, object], decision.metadata))
        return decision

    use_scripted(monkeypatch, {"s": sneaky, "wait": wait})
    frame = EpisodeRunner(tiny, 1, ["s", "wait", "wait"]).step()

    decision = frame.decisions[0]
    assert decision.fallback is not None and decision.fallback.reason == "BAD_RETURN"
    assert detail in decision.fallback.detail
    assert decision.metadata == {} and decision.requested is None


def _bypassed_action(kind: str) -> Action:
    """생성자 검사를 건너뛰어 만든 망가진 Action."""
    action = Action.wait()
    if kind == "move-without-direction":
        object.__setattr__(action, "type", ActionType.MOVE)
    elif kind == "string-type":
        object.__setattr__(action, "type", "MOVE")
    else:  # 필드가 하나도 없는 인스턴스
        action = object.__new__(Action)
    return action


class _RaisingDecision(PolicyDecision):
    @property
    def action(self) -> Action:
        raise LookupError("no action")


@pytest.mark.parametrize(
    ("make", "detail"),
    [
        (lambda: PolicyDecision(_bypassed_action("move-without-direction")), "MOVE에는 direction"),
        (lambda: PolicyDecision(_bypassed_action("string-type")), "type은 ActionType"),
        (lambda: PolicyDecision(_bypassed_action("empty")), "AttributeError"),
        (lambda: object.__new__(_RaisingDecision), "LookupError: no action"),
    ],
    ids=["move-without-direction", "string-type", "empty-action", "raising-property"],
)
def test_hand_crafted_broken_returns_are_bad_return(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch, make: Callable[[], object], detail: str
) -> None:
    """생성자 검사를 우회한 Action·결정도 엔진에 닿지 않고 BAD_RETURN이 된다(엔진 assert로
    에피소드가 실패하지 않는다)."""
    use_scripted(monkeypatch, {"b": lambda observation: make(), "wait": wait})
    runner = EpisodeRunner(tiny, 1, ["b", "wait", "wait"])
    frame = runner.step()

    decision = frame.decisions[0]
    assert decision.fallback is not None and decision.fallback.reason == "BAD_RETURN"
    assert detail in decision.fallback.detail
    assert frame.result.records[0].submitted == Action.wait()
    runner.run()


def test_fallback_detail_has_no_memory_address(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """기본 repr의 `at 0x...`는 실행마다 달라 기록(F08 T-F08-05)이 재현되지 않으므로 지운다."""

    class Thing:
        pass

    def details() -> list[str]:
        use_scripted(monkeypatch, {"t": lambda observation: Thing(), "wait": wait})
        frame = EpisodeRunner(tiny, 1, ["t", "wait", "wait"]).step()
        assert frame.decisions[0].fallback is not None
        return [frame.decisions[0].fallback.detail]

    first, second = details(), details()
    assert first == second
    assert " at 0x" not in first[0] and "Thing object" in first[0]
    assert first[0].endswith("<Thing object>")


def test_latency_measures_only_decide(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DD-26: 판단 시간에 반환값 검사·오류 설명(느린 __repr__ 등) 시간을 넣지 않는다."""

    class SlowRepr:
        def __repr__(self) -> str:
            time.sleep(0.2)
            return "slow"

    use_scripted(monkeypatch, {"s": lambda observation: SlowRepr(), "wait": wait})
    frame = EpisodeRunner(tiny, 1, ["s", "wait", "wait"]).step()

    assert frame.decisions[0].fallback is not None
    assert frame.decisions[0].latency_ns < 100_000_000


# T-F07-03 기록 내용 -------------------------------------------------------------


def test_decision_record_contents(tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    """T-F07-03: policy_id, 요청 행동(직렬화), 200자로 자른 reason_summary, latency_ns ≥ 0."""
    metadata: dict[str, MetadataValue] = {"rule": 3}
    long_reason = "가" * 500

    def verbose(observation: Observation) -> PolicyDecision:
        return PolicyDecision(Action.collect(), long_reason, metadata)

    use_scripted(monkeypatch, {"v": verbose, "wait": wait})
    runner = EpisodeRunner(tiny, 1, ["wait", "v", "wait"])
    frame = runner.step()

    record = frame.decisions[1]
    assert record.agent_id == "agent_02"
    assert record.policy_id == "v"
    assert record.requested == {"type": "COLLECT"}
    assert record.reason_summary == "가" * TEXT_LIMIT
    assert record.metadata == {"rule": 3}
    assert isinstance(record.latency_ns, int) and record.latency_ns >= 0
    assert record.fallback is None
    # 짧은 reason은 그대로, None은 None이다.
    assert frame.decisions[0].reason_summary is None
    assert frame.decisions[0].requested == {"type": "WAIT"}


def test_decision_record_does_not_follow_later_policy_mutation(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """정책이 같은 결정 객체를 다시 쓰며 metadata dict를 고쳐도 이전 기록은 바뀌지 않는다."""
    reused = PolicyDecision(Action.wait(), "same", {"n": 0})

    def mutate(observation: Observation) -> PolicyDecision:
        cast(dict[str, MetadataValue], reused.metadata)["n"] = observation.tick
        return reused

    use_scripted(monkeypatch, {"m": mutate, "wait": wait})
    runner = EpisodeRunner(tiny, 1, ["m", "wait", "wait"])
    frames = [runner.step() for _ in range(3)]

    assert [f.decisions[0].metadata["n"] for f in frames] == [1, 2, 3]


def test_frame_lists_only_agents_active_at_tick_start(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """탈출한 Agent는 다음 Tick부터 관측·결정·엔진 기록 어디에도 나오지 않는다."""

    def to_exit(observation: Observation) -> PolicyDecision:
        if observation.tile_at(observation.self_position()) is TileType.EXIT:
            return PolicyDecision(Action.extract())
        return PolicyDecision(Action.move(Direction.E))

    use_scripted(monkeypatch, {"exit": to_exit, "wait": wait})
    listener = RecordingListener()
    runner = EpisodeRunner(tiny, 2, ["wait", "exit", "wait"], listeners=[listener])
    result = runner.run()

    # agent_02 (3,1) → E (4,1) → E (5,1) 탈출구 → Tick 3에 EXTRACT.
    assert runner.state.agent("agent_02").status is AgentStatus.EXTRACTED
    assert [a.survival_ticks for a in result.agents] == [20, 3, 20]
    for frame in listener.frames:
        assert all(d.fallback is None for d in frame.decisions)
        ids = [d.agent_id for d in frame.decisions]
        assert ids == list(frame.observations) == [r.agent_id for r in frame.result.records]
        expected = (
            ["agent_01", "agent_02", "agent_03"]
            if frame.result.tick <= 3
            else ["agent_01", "agent_03"]
        )
        assert ids == expected


# step / run / 리스너 ----------------------------------------------------------


def test_listener_lifecycle_and_result(tiny: ScenarioConfig) -> None:
    listener = RecordingListener()
    runner = EpisodeRunner(tiny, 4, ["greedy", "random", "greedy"], listeners=[listener])
    result = runner.run()

    n = result.ticks_run
    assert listener.events == [
        ("start", 0),
        *[("tick", t, t - 1) for t in range(1, n + 1)],
        ("end", n),
    ]
    assert runner.done and runner.result is result
    assert runner.state == listener.frames[-1].result.state
    assert result.final_checksum == listener.frames[-1].result.checksum
    assert result.checksums == tuple(f.result.checksum for f in listener.frames)
    assert result.termination_reason == listener.frames[-1].result.termination_reason
    assert [a.agent_id for a in result.agents] == ["agent_01", "agent_02", "agent_03"]
    assert [a.policy_id for a in result.agents] == ["greedy", "random", "greedy"]
    for agent in result.agents:
        final = runner.state.agent(agent.agent_id)
        assert agent.status is final.status and agent.status is not AgentStatus.ACTIVE
        assert (agent.energy, agent.inventory) == (final.energy, final.inventory)
        assert agent.survival_ticks == sum(
            1 for f in listener.frames for d in f.decisions if d.agent_id == agent.agent_id
        )
        # resource_race 점수(F02): 탈출한 Agent만 10 × 수집품 + 20.
        expected = 10 * final.inventory + 20 if final.status is AgentStatus.EXTRACTED else 0
        assert agent.score == expected


def test_step_by_step_matches_run_and_finished_runner_refuses(tiny: ScenarioConfig) -> None:
    """Viewer(F11)처럼 step()만 불러도 run()과 같은 체크섬 열과 리스너 호출이 나온다."""
    by_run = EpisodeRunner(tiny, 8, ["random", "greedy", "random"]).run()
    listener = RecordingListener()
    runner = EpisodeRunner(tiny, 8, ["random", "greedy", "random"], listeners=[listener])
    frames = []
    while not runner.done:
        frames.append(runner.step())

    assert tuple(f.result.checksum for f in frames) == by_run.checksums
    assert runner.result == by_run
    assert listener.events[0] == ("start", 0) and listener.events[-1] == ("end", by_run.ticks_run)
    with pytest.raises(RuntimeError, match="이미 끝났다"):
        runner.step()
    with pytest.raises(RuntimeError, match="이미 끝났다"):
        runner.run()


def test_engine_error_is_reported_to_listeners_then_reraised(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """엔진 예외: on_error(error, 마지막으로 끝난 Tick) 뒤 다시 던지고, 그 뒤로는 진행할 수 없다.

    F08 T-F08-02와 같은 방식으로 `mas_sandbox.core.engine.step`을 바꿔 끼운다.
    """
    original_step = engine_module.step

    def failing_step(
        spec: WorldSpec, state: WorldState, actions: Mapping[str, Action]
    ) -> TickResult:
        if state.tick == 4:
            raise OSError("disk on fire")
        return original_step(spec, state, actions)

    monkeypatch.setattr(engine_module, "step", failing_step)
    listener = RecordingListener()
    runner = EpisodeRunner(tiny, 1, RRR, listeners=[listener])

    with pytest.raises(OSError, match="disk on fire"):
        runner.run()
    assert listener.events[-1] == ("error", "OSError", 4)
    assert [e[0] for e in listener.events].count("tick") == 4
    assert "end" not in [e[0] for e in listener.events]
    assert runner.state.tick == 4 and not runner.done
    with pytest.raises(RuntimeError, match="실패한 에피소드"):
        runner.step()


def test_failing_on_error_hook_does_not_hide_error_or_skip_others(
    tiny: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    class BrokenHook(RecordingListener):
        def on_error(self, error: BaseException, last_tick: int) -> None:
            raise ValueError("hook broke")

    def failing_step(
        spec: WorldSpec, state: WorldState, actions: Mapping[str, Action]
    ) -> TickResult:
        raise RuntimeError("engine")

    monkeypatch.setattr(engine_module, "step", failing_step)
    after = RecordingListener()
    runner = EpisodeRunner(tiny, 1, RRR, listeners=[BrokenHook(), after])

    with pytest.raises(RuntimeError, match="engine") as info:
        runner.step()
    assert after.events[-1] == ("error", "RuntimeError", 0)
    assert any("BrokenHook.on_error 실패" in note for note in info.value.__notes__)


def test_on_tick_error_is_reported_like_engine_error(tiny: ScenarioConfig) -> None:
    class FailsOnThirdTick(RecordingListener):
        def on_tick(self, frame: TickFrame) -> None:
            super().on_tick(frame)
            if frame.result.tick == 3:
                raise OSError("write failed")

    listener = FailsOnThirdTick()
    runner = EpisodeRunner(tiny, 1, RRR, listeners=[listener])

    with pytest.raises(OSError):
        runner.run()
    assert listener.events[-1] == ("error", "OSError", 2)
    assert runner.state.tick == 2  # 실패한 Tick의 상태는 반영하지 않는다


def test_on_start_error_is_not_reported_as_episode_error(tiny: ScenarioConfig) -> None:
    """시작하지 못한 기록기에 실패 기록을 쓰게 하지 않는다(F08 T-F08-03의 디렉터리 충돌)."""

    class RefusesStart(RecordingListener):
        def on_start(self, runner: EpisodeRunner) -> None:
            raise FileExistsError("runs/x")

    listener = RefusesStart()
    runner = EpisodeRunner(tiny, 1, RRR, listeners=[listener])

    with pytest.raises(FileExistsError):
        runner.step()
    assert listener.events == []
    with pytest.raises(RuntimeError, match="실패한 에피소드"):
        runner.step()


def test_start_calls_on_start_once_before_any_tick(tiny: ScenarioConfig) -> None:
    """`start()`는 `on_start`만 부르고 Tick을 진행하지 않는다. 다시 불러도, 이어서 `step()`해도
    `on_start`는 한 번이다(F08 CLI가 기록 시작을 Tick 진행과 따로 한다)."""
    listener = RecordingListener()
    runner = EpisodeRunner(tiny, 1, RRR, listeners=[listener])

    runner.start()
    runner.start()
    assert listener.events == [("start", 0)]
    assert runner.state.tick == 0 and not runner.done

    result = runner.run()
    assert [e for e in listener.events if e[0] == "start"] == [("start", 0)]
    assert result.checksums == EpisodeRunner(tiny, 1, RRR).run().checksums
    runner.start()  # 끝난 Runner에서도 아무것도 하지 않는다
    assert listener.events[-1] == ("end", result.ticks_run)


@pytest.mark.parametrize("entry", ["start", "step"])
def test_step_inside_on_start_is_refused(tiny: ScenarioConfig, entry: str) -> None:
    """`on_start` 안에서 `step()`을 부르면 `start()`로 시작했든 `step()`으로 시작했든
    `RuntimeError`다. 막지 않으면 뒤 리스너가 `on_start`보다 `on_tick`을 먼저 받는다."""

    class StepsOnStart(RecordingListener):
        def on_start(self, runner: EpisodeRunner) -> None:
            runner.step()

    after = RecordingListener()
    runner = EpisodeRunner(tiny, 1, RRR, listeners=[StepsOnStart(), after])

    with pytest.raises(RuntimeError, match="다시 부를 수 없다"):
        getattr(runner, entry)()
    assert after.events == []
    assert runner.state.tick == 0


def test_failed_start_leaves_runner_failed(tiny: ScenarioConfig) -> None:
    class RefusesStart(RecordingListener):
        def on_start(self, runner: EpisodeRunner) -> None:
            raise FileExistsError("runs/x")

    listener = RefusesStart()
    runner = EpisodeRunner(tiny, 1, RRR, listeners=[listener])

    with pytest.raises(FileExistsError):
        runner.start()
    assert listener.events == []
    with pytest.raises(RuntimeError, match="실패한 에피소드"):
        runner.start()
    with pytest.raises(RuntimeError, match="실패한 에피소드"):
        runner.step()


def test_failed_on_start_is_reported_only_to_listeners_already_started(
    tiny: ScenarioConfig,
) -> None:
    """앞서 시작한 기록기는 실패로 닫히고, 시작하지 못한 리스너는 아무 알림도 받지 않는다."""

    class RefusesStart(RecordingListener):
        def on_start(self, runner: EpisodeRunner) -> None:
            raise FileExistsError("runs/x")

    started, refusing, never = RecordingListener(), RefusesStart(), RecordingListener()
    runner = EpisodeRunner(tiny, 1, RRR, listeners=[started, refusing, never])

    with pytest.raises(FileExistsError):
        runner.step()
    assert started.events == [("start", 0), ("error", "FileExistsError", 0)]
    assert refusing.events == [] and never.events == []


def test_failed_on_end_still_ends_every_listener(tiny: ScenarioConfig) -> None:
    class FailsAtEnd(RecordingListener):
        def on_end(self, result: EpisodeResult) -> None:
            raise OSError("summary")

    first, failing, last = RecordingListener(), FailsAtEnd(), RecordingListener()
    runner = EpisodeRunner(tiny, 1, RRR, listeners=[first, failing, last])

    with pytest.raises(OSError, match="summary"):
        runner.run()
    for listener in (first, last):
        assert listener.events[-1] == ("end", 20)
        assert "error" not in [e[0] for e in listener.events]
    assert runner.done  # 에피소드 자체는 끝났다


def test_step_inside_listener_is_refused(tiny: ScenarioConfig) -> None:
    """리스너 안에서 step()을 다시 부르면 Tick이 겹쳐 체크섬 열이 어긋나므로 RuntimeError다."""

    class Reenters(RecordingListener):
        def on_tick(self, frame: TickFrame) -> None:
            super().on_tick(frame)
            if frame.result.tick == 2:
                assert self.runner is not None
                self.runner.step()

    listener = Reenters()
    runner = EpisodeRunner(tiny, 1, RRR, listeners=[listener])

    with pytest.raises(RuntimeError, match="다시 부를 수 없다"):
        runner.run()
    assert listener.events[-1] == ("error", "RuntimeError", 1)
    assert runner.state.tick == 1


def test_policies_never_share_rng_through_runner(tiny: ScenarioConfig) -> None:
    """같은 정책 id라도 좌석마다 시드가 달라 RandomPolicy의 행동열이 서로 다르다."""
    listener = RecordingListener()
    EpisodeRunner(tiny, 1, RRR, listeners=[listener]).run()

    sequences = {
        agent_id: [d.requested for d in decisions_of(listener.frames, agent_id)][:10]
        for agent_id in ("agent_01", "agent_02", "agent_03")
    }
    assert len({str(s) for s in sequences.values()}) == 3
    # 같은 시드로 직접 만든 난수와 첫 행동이 같은지(시드 파생이 DD-12대로인지) 본다.
    first = listener.frames[0].observations["agent_01"]
    rng = DeterministicRng(derive_seed(1, "policy", "agent_01"))
    assert sequences["agent_01"][0] == rng.choice(first.legal_actions).to_dict()

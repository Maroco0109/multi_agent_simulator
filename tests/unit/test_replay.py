"""F10 리플레이와 체크섬 검증 인수 테스트 T-F10-01~08과 읽기 규칙(DD-23) 세부.

여러 시드·실험 에피소드·하위 프로세스 검증은 `tests/integration/test_replay_runs.py`에 있다.
"""

import json
import os
import shutil
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import mas_sandbox.cli as cli_module
import mas_sandbox.core.engine as engine_module
import mas_sandbox.policies as policies_module
import mas_sandbox.runner.episode as episode_module
from mas_sandbox.cli import main
from mas_sandbox.core.actions import Action
from mas_sandbox.core.canonical import state_checksum, state_to_canonical, static_hash
from mas_sandbox.core.engine import TickResult
from mas_sandbox.core.models import AgentStatus, Direction, WorldSpec, WorldState
from mas_sandbox.core.observation import Observation, build_observation
from mas_sandbox.policies import GreedyPolicy, PolicyDecision, RandomPolicy
from mas_sandbox.runner import EpisodeResult, EpisodeRunner, TickFrame
from mas_sandbox.scenarios.config import ScoreWeights, load_scenario_config
from mas_sandbox.telemetry import RunRecorder
from mas_sandbox.telemetry.metrics import compute_metrics
from mas_sandbox.telemetry.replay import (
    RunLogError,
    VerifyReport,
    iter_frames,
    load_run,
    observation_at,
    verify_run,
)
from mas_sandbox.telemetry.schema import ENGINE_AGENT_KEYS

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 16, 3, 4, 5, tzinfo=UTC)
RGG = ["random", "greedy", "greedy"]
TICKS_RUN = 140
"""시드 42 RGG 에피소드의 길이(F07·F08 PROGRESS의 실행 예시와 같다)."""

type Doc = dict[str, Any]


def record(run_dir: Path, *, seed: int = 42, record_observations: bool = True) -> Path:
    config = load_scenario_config(ROOT / "configs" / "resource_race.toml")
    recorder = RunRecorder(run_dir, record_observations=record_observations, created_at=NOW)
    EpisodeRunner(config, seed, RGG, listeners=[recorder]).run()
    return run_dir


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return record(tmp_path_factory.mktemp("replay") / "run")


@pytest.fixture
def run_dir(recorded: Path, tmp_path: Path) -> Path:
    """시드 42 RGG 기록(관측 포함)의 사본. 테스트마다 마음대로 고친다."""
    return Path(shutil.copytree(recorded, tmp_path / "run"))


def read_doc(run_dir: Path, name: str) -> Doc:
    doc: Doc = json.loads((run_dir / name).read_text(encoding="ascii"))
    return doc


def edit_doc(run_dir: Path, name: str, change: Callable[[Doc], object]) -> None:
    doc = read_doc(run_dir, name)
    change(doc)
    (run_dir / name).write_text(json.dumps(doc, indent=2) + "\n", encoding="ascii")


def read_lines(run_dir: Path) -> list[Doc]:
    text = (run_dir / "events.jsonl").read_text(encoding="ascii")
    return [json.loads(line) for line in text.splitlines()]


def write_lines(run_dir: Path, lines: list[Doc]) -> None:
    text = "".join(json.dumps(line, separators=(",", ":")) + "\n" for line in lines)
    (run_dir / "events.jsonl").write_text(text, encoding="ascii")


def edit_line(run_dir: Path, tick: int, change: Callable[[Doc], object]) -> None:
    lines = read_lines(run_dir)
    change(lines[tick - 1])
    write_lines(run_dir, lines)


def load_error(run_dir: Path, *, allow_partial: bool = False) -> RunLogError:
    with pytest.raises(RunLogError) as exc_info:
        load_run(run_dir, allow_partial=allow_partial)
    return exc_info.value


# --- T-F10-01 정상 검증 ------------------------------------------------------------------------


def test_recorded_run_verifies_without_calling_policies(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-F10-01: 시드 42 실행 → `ok=True`, `ticks_checked == ticks_run`. 정책을 만들거나 부르면
    예외가 나게 바꿔도 통과한다(정책 미호출 증명)."""

    def forbidden(*args: object, **kwargs: object) -> PolicyDecision:
        raise AssertionError("검증 중에 정책을 만들거나 불렀다")

    monkeypatch.setattr(policies_module, "make_policy", forbidden)
    monkeypatch.setattr(episode_module, "make_policy", forbidden)
    monkeypatch.setattr(RandomPolicy, "decide", forbidden)
    monkeypatch.setattr(GreedyPolicy, "decide", forbidden)

    run = load_run(run_dir)
    report = verify_run(run)

    summary = read_doc(run_dir, "summary.json")
    assert summary["ticks_run"] == TICKS_RUN
    assert report == VerifyReport(
        ok=True, ticks_checked=TICKS_RUN, first_mismatch=None, detail=None, fields=()
    )
    assert run.partial is False
    assert run.summary == summary
    assert run.manifest == read_doc(run_dir, "manifest.json")
    assert len(run.ticks) == len(run.states) == TICKS_RUN


def test_policy_fields_are_not_verified(run_dir: Path) -> None:
    """정책·Runner가 정하는 필드(판단 근거, 시간, 요청 행동, fallback)는 엔진으로 다시 만들 수
    없어 Tick 비교에 넣지 않는다. 바꿔도 검증은 통과한다(지표에 쓰이는 `latency_ns`·`fallback`은
    summary 지표와 어긋나므로 지표가 없는 기록으로 본다). `policy_id`는 manifest `lineup`과
    비교한다(아래 #43 테스트)."""

    def change(line: Doc) -> None:
        for entry in line["agents"]:
            entry["requested_action"] = {"type": "EXTRACT"}
            entry["fallback"] = {"reason": "POLICY_ERROR", "detail": "x"}
            entry["reason_summary"] = "바뀐 근거"
            entry["metadata"] = {"k": 1}
            entry["latency_ns"] = 1

    edit_line(run_dir, 5, change)
    edit_doc(run_dir, "summary.json", lambda doc: doc.pop("metrics"))
    assert verify_run(load_run(run_dir)).ok


# --- T-F10-02 변조 감지 ------------------------------------------------------------------------


def test_tampered_state_is_detected_at_that_tick(run_dir: Path) -> None:
    """T-F10-02: 7번째 줄 `state`의 에너지 1 변경 → `first_mismatch == 7`."""

    def change(line: Doc) -> None:
        line["state"]["agents"][0][3] += 1

    edit_line(run_dir, 7, change)
    report = verify_run(load_run(run_dir))

    assert report.ok is False
    assert report.first_mismatch == 7
    assert report.ticks_checked == 6
    assert report.fields == ("state",)  # 체크섬은 고치지 않았으므로 엔진 결과와 같다
    assert report.detail is not None and report.detail.startswith("tick 7 state.agents[0][3]:")


def test_changed_action_is_detected_at_that_tick(run_dir: Path) -> None:
    """T-F10-02: Tick 3에서 `SUCCESS`였던 MOVE의 `submitted_action`을 WAIT으로 →
    `first_mismatch == 3`."""
    lines = read_lines(run_dir)
    entry = next(
        a
        for a in lines[2]["agents"]
        if a["submitted_action"]["type"] == "MOVE" and a["outcome"] == "SUCCESS"
    )
    entry["submitted_action"] = {"type": "WAIT"}
    write_lines(run_dir, lines)

    report = verify_run(load_run(run_dir))

    assert (report.ok, report.first_mismatch, report.ticks_checked) == (False, 3, 2)
    assert report.fields[:2] == ("state", "checksum")
    assert "agents" in report.fields  # 기록된 applied_action·position_after와도 다르다


@pytest.mark.parametrize(
    ("change", "field"),
    [
        (lambda line: line.update(checksum="0" * 64), "checksum"),
        (lambda line: line["priority"].reverse(), "priority"),
        (lambda line: line["state"].update(static="0" * 64), "state"),
        (lambda line: line["agents"][0].update(outcome="COLLISION_LOST"), "agents"),
        (lambda line: line["agents"][0].update(energy_after=-1), "agents"),
        (lambda line: line["agents"][0].update(collected="LOOT"), "agents"),
        (lambda line: line["agents"][0].pop("status_after"), "agents"),
        (
            lambda line: line["resource_changes"].append(
                {"position": [0, 0], "type": "LOOT", "amount_before": 2, "amount_after": 1}
            ),
            "resource_changes",
        ),
        (lambda line: line.update(termination_reason="MAX_TICKS"), "termination_reason"),
    ],
    ids=[
        "checksum",
        "priority",
        "static",
        "outcome",
        "energy_after",
        "collected",
        "missing-status_after",
        "resource_changes",
        "termination_reason",
    ],
)
def test_each_engine_field_is_compared(
    run_dir: Path, change: Callable[[Doc], object], field: str
) -> None:
    """엔진이 정하는 필드는 하나만 바꿔도 그 Tick의 그 필드 불일치다."""
    edit_line(run_dir, 5, change)
    report = verify_run(load_run(run_dir))
    assert (report.ok, report.first_mismatch, report.fields) == (False, 5, (field,))


def test_extra_recorded_key_is_a_mismatch(run_dir: Path) -> None:
    """기록에만 있는 키도 불일치다. 방향이 없는 행동(WAIT 등)에 `direction`이 붙어 있으면 다르다."""
    lines = read_lines(run_dir)
    tick, entry = next(
        (line["tick"], a)
        for line in lines
        for a in line["agents"]
        if a["applied_action"]["type"] != "MOVE"
    )
    entry["applied_action"]["direction"] = "N"
    write_lines(run_dir, lines)
    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.fields) == (tick, ("agents",))
    assert report.detail is not None
    assert report.detail.endswith(".applied_action.direction: 기록 'N', 재실행 <없음>")


@pytest.mark.parametrize("value", [0.0, False], ids=["float", "bool"])
def test_value_type_matters_in_comparison(run_dir: Path, value: object) -> None:
    """파이썬에서는 `0 == 0.0 == False`지만 JSON 값으로는 다르다. 정수 칸을 같은 값의 float·bool로
    바꾸면 불일치다."""
    assert read_lines(run_dir)[4]["agents"][0]["inventory_before"] == 0
    edit_line(run_dir, 5, lambda line: line["agents"][0].update(inventory_before=value))
    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.fields) == (5, ("agents",))
    assert report.detail is not None and "agents[0].inventory_before" in report.detail


def test_out_of_bounds_move_is_verified_through_submitted_action(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`applied_action`이 아니라 `submitted_action`으로 다시 돌리므로 실패한 행동의 판정도
    검증된다. 맵 밖으로 나가려던 행동(OUT_OF_BOUNDS, 적용은 WAIT)을 WAIT으로 바꾸면 상태는 같아도
    결과(`outcome`)가 달라 그 Tick의 `agents` 불일치다."""

    def north(self: RandomPolicy, observation: Observation) -> PolicyDecision:
        return PolicyDecision(Action.move(Direction.N))

    monkeypatch.setattr(RandomPolicy, "decide", north)
    run_dir = record(tmp_path / "run")
    monkeypatch.undo()
    assert verify_run(load_run(run_dir)).ok

    lines = read_lines(run_dir)
    tick, entry = next(
        (line["tick"], a)
        for line in lines
        for a in line["agents"]
        if a["outcome"] == "OUT_OF_BOUNDS"
    )
    entry["submitted_action"] = entry["applied_action"]
    write_lines(run_dir, lines)

    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.fields) == (tick, ("agents",))
    assert report.detail is not None and ".outcome:" in report.detail


def test_missing_action_is_reported_as_agents_mismatch(run_dir: Path) -> None:
    """ACTIVE Agent의 기록이 빠지면 엔진이 그 Tick의 입력을 받지 않는다(DD-08) → 불일치."""
    edit_line(run_dir, 5, lambda line: line["agents"].pop(1))
    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.ticks_checked, report.fields) == (5, 4, ("agents",))
    assert report.detail is not None and "엔진이 기록된 행동을 받지 않았다" in report.detail


def test_engine_error_message_is_bounded(run_dir: Path) -> None:
    """엔진 예외 메시지에 기록의 값(모르는 agent_id)이 들어가도 보고는 짧게 자른다."""

    def add_unknown_agent(line: Doc) -> None:
        line["agents"].append({**line["agents"][0], "agent_id": "z" * 5000})

    edit_line(run_dir, 1, add_unknown_agent)
    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.fields) == (1, ("agents",))
    assert report.detail is not None
    assert report.detail.startswith("tick 1 agents: 엔진이 기록된 행동을 받지 않았다: ValueError")
    assert len(report.detail) < 300 and report.detail.endswith("…")


def test_tampered_initial_state_is_mismatch_zero(run_dir: Path) -> None:
    """초기 상태가 체크섬과 맞지 않으면 Tick 0(초기 상태)부터 불일치다."""
    edit_doc(run_dir, "initial_state.json", lambda doc: set_state_agent(doc, 3, 99))
    report = verify_run(load_run(run_dir))
    assert (report.ok, report.first_mismatch, report.ticks_checked) == (False, 0, 0)
    assert report.fields == ("checksum",)
    assert report.detail is not None and report.detail.startswith("초기 상태 checksum:")


def test_tampered_spec_is_mismatch_zero(run_dir: Path) -> None:
    """spec(충돌 시드)을 바꾸면 spec으로 계산한 `static_hash`가 기록과 다르다."""
    edit_doc(run_dir, "initial_state.json", lambda doc: doc["spec"].update(collision_seed=1))
    report = verify_run(load_run(run_dir))
    assert report.first_mismatch == 0
    assert report.fields == ("static_hash", "state", "checksum")


def test_tampered_observation_is_detected(run_dir: Path) -> None:
    """기록된 관측은 재생(F11)에 그대로 쓰이므로 검증한다. 직전 상태로 다시 만든 관측과 다르면
    그 Tick의 `observations` 불일치다(DD-10)."""

    def change(line: Doc) -> None:
        first = next(iter(line["observations"].values()))
        first["self_state"]["energy"] += 1

    edit_line(run_dir, 9, change)
    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.fields) == (9, ("observations",))
    assert report.detail is not None and ".self_state.energy:" in report.detail

    edit_line(run_dir, 9, lambda line: line.update(observations={"ghost": 5}))
    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.fields) == (9, ("observations",))


@pytest.mark.parametrize(
    ("change", "field"),
    [
        (lambda doc: doc["agents"][1].update(score=999), "summary.agents"),
        (lambda doc: doc["agents"][0].update(status="EXTRACTED"), "summary.agents"),
        (lambda doc: doc["agents"][2].update(survival_ticks=1), "summary.agents"),
        (lambda doc: doc["agents"].pop(), "summary.agents"),
        (lambda doc: doc.update(metrics={"x": 1}), "summary.metrics"),
        (lambda doc: doc["metrics"]["episode"].update(team_score=50), "summary.metrics"),
    ],
    ids=["score", "status", "survival_ticks", "missing-agent", "metrics", "team_score"],
)
def test_tampered_summary_is_detected(
    run_dir: Path, change: Callable[[Doc], object], field: str
) -> None:
    """끝난 실행의 summary(Agent 결과와 F09 지표)는 다시 돌린 최종 상태와 events로 다시 계산해
    비교한다. 모든 Tick이 맞으므로 `first_mismatch`는 `None`이다."""
    edit_doc(run_dir, "summary.json", change)
    report = verify_run(load_run(run_dir))
    assert (report.ok, report.first_mismatch, report.ticks_checked) == (False, None, TICKS_RUN)
    assert report.fields == (field,)
    assert report.detail is not None and report.detail.startswith(f"summary {field}")


# --- #43 policy_id는 manifest lineup과 비교 -------------------------------------------------------


def recompute_metrics(run_dir: Path) -> None:
    """summary의 `metrics`를 지금 summary·events로 다시 계산해 넣는다(일관되게 고친 위조)."""
    run = load_run(run_dir)
    weights = ScoreWeights(run.public_rules.score_loot, run.public_rules.score_extraction)
    edit_doc(
        run_dir,
        "summary.json",
        lambda doc: doc.update(metrics=compute_metrics(run.ticks, doc, weights)),
    )


def relabel_summary(doc: Doc) -> None:
    doc["agents"][0]["policy_id"] = "greedy"


def relabel_events(run_dir: Path) -> None:
    lines = read_lines(run_dir)
    for line in lines:
        for entry in line["agents"]:
            if entry["agent_id"] == "agent_01":
                entry["policy_id"] = "greedy"
    write_lines(run_dir, lines)


def test_recorded_policies_come_from_the_manifest_lineup(run_dir: Path) -> None:
    assert load_run(run_dir).policies == {
        "agent_01": "random",
        "agent_02": "greedy",
        "agent_03": "greedy",
    }


def test_summary_policy_id_relabelled_with_its_metrics_fails(
    run_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#43 재현: summary에서 agent_01(random)의 `policy_id`를 greedy로 바꾸고 지표까지 다시
    계산해 넣으면, 예전에는 검증을 통과했다. manifest `lineup`과 events에는 random이 남아 있으므로
    summary Agent 결과 불일치다."""
    edit_doc(run_dir, "summary.json", relabel_summary)
    recompute_metrics(run_dir)
    assert read_doc(run_dir, "summary.json")["metrics"]["agents"][0]["policy_id"] == "greedy"

    report = verify_run(load_run(run_dir))
    assert (report.ok, report.first_mismatch, report.ticks_checked) == (False, None, TICKS_RUN)
    assert report.fields == ("summary.agents",)
    assert report.detail == (
        "summary summary.agents[0].policy_id: 기록 'greedy', manifest lineup 'random'"
    )

    assert main(["replay", str(run_dir)]) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[1] == (
        "검증 실패 · summary가 다시 계산한 결과와 다르다 · 다른 필드 summary.agents · "
        f"일치한 Tick {TICKS_RUN}개"
    )


def test_summary_policy_id_is_compared_without_metrics(run_dir: Path) -> None:
    """지표가 없는 기록(F09 전)도 summary의 `policy_id`를 manifest `lineup`과 비교한다."""
    edit_doc(run_dir, "summary.json", lambda doc: doc.pop("metrics"))
    assert verify_run(load_run(run_dir)).ok
    edit_doc(run_dir, "summary.json", relabel_summary)
    assert verify_run(load_run(run_dir)).fields == ("summary.agents",)
    edit_doc(run_dir, "summary.json", lambda doc: doc["agents"][0].pop("policy_id"))
    report = verify_run(load_run(run_dir))
    assert report.detail == (
        "summary summary.agents[0].policy_id: 기록 <없음>, manifest lineup 'random'"
    )


def test_events_policy_id_is_compared_at_that_tick(run_dir: Path) -> None:
    """events Agent 항목의 `policy_id`가 manifest `lineup`과 다르면 그 Tick의 `agents` 불일치다."""
    edit_line(run_dir, 5, lambda line: line["agents"][1].update(policy_id="random"))
    report = verify_run(load_run(run_dir))
    assert (report.ok, report.first_mismatch, report.ticks_checked) == (False, 5, 4)
    assert report.fields == ("agents",)
    assert report.detail == "tick 5 agents[1].policy_id: 기록 'random', manifest lineup 'greedy'"

    edit_line(run_dir, 5, lambda line: line["agents"][1].pop("policy_id"))
    report = verify_run(load_run(run_dir))
    assert report.detail == "tick 5 agents[1].policy_id: 기록 <없음>, manifest lineup 'greedy'"


def test_events_and_summary_relabelled_together_fail_at_the_first_tick(run_dir: Path) -> None:
    """events·summary·지표를 모두 greedy로 바꿔도 manifest `lineup`과 다르므로 Tick 1부터 다르다."""
    relabel_events(run_dir)
    edit_doc(run_dir, "summary.json", relabel_summary)
    recompute_metrics(run_dir)
    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.fields) == (1, ("agents",))
    assert report.detail == "tick 1 agents[0].policy_id: 기록 'greedy', manifest lineup 'random'"


def test_recorded_only_policy_id_key_is_not_attributed_to_the_lineup(run_dir: Path) -> None:
    """기대값에 없는 `policy_id` 키(자원 변화 항목에 붙은 것)는 lineup과 상관없는 여분 키다."""
    lines = read_lines(run_dir)
    line = next(line for line in lines if line["resource_changes"])
    line["resource_changes"][0]["policy_id"] = "x"
    write_lines(run_dir, lines)
    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.fields) == (line["tick"], ("resource_changes",))
    assert report.detail is not None
    assert report.detail.endswith(".policy_id: 기록 'x', 재실행 <없음>")


def test_manifest_lineup_relabelled_alone_fails(run_dir: Path) -> None:
    """manifest `lineup`만 바꿔도 events·summary와 어긋난다(정책 배치 기록 셋이 서로 맞아야
    한다)."""
    edit_doc(run_dir, "manifest.json", lambda doc: doc["lineup"][0].update(policy_id="greedy"))
    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.fields) == (1, ("agents",))
    # 기대값의 출처가 엔진이 아니라 manifest라는 것을 메시지에 적는다.
    assert report.detail == "tick 1 agents[0].policy_id: 기록 'random', manifest lineup 'greedy'"


def test_metrics_policy_id_is_recomputed_from_the_lineup(run_dir: Path) -> None:
    """지표는 manifest `lineup`의 `policy_id`로 다시 계산한다. 지표의 `policy_id`만 바꾸면 지표
    불일치다."""
    edit_doc(
        run_dir,
        "summary.json",
        lambda doc: doc["metrics"]["agents"][0].update(policy_id="greedy"),
    )
    report = verify_run(load_run(run_dir))
    assert report.fields == ("summary.metrics",)
    assert report.detail == (
        "summary summary.metrics.agents[0].policy_id: 기록 'greedy', manifest lineup 'random'"
    )


def test_interrupted_run_compares_events_policy_id(run_dir: Path) -> None:
    """summary 단계가 없는 중단된 실행도 events의 `policy_id`는 Tick마다 비교한다."""
    edit_line(run_dir, 3, lambda line: line["agents"][0].update(policy_id="greedy"))
    truncate_last_line(run_dir)
    report = verify_run(load_run(run_dir, allow_partial=True))
    assert (report.first_mismatch, report.fields) == (3, ("agents",))


def test_failed_run_compares_events_policy_id(tmp_path: Path) -> None:
    """실패한 실행(summary `failed`, summary 단계 없음)도 events의 `policy_id`를 비교한다."""
    run_dir = record_failed(tmp_path / "run")
    edit_line(run_dir, 4, lambda line: line["agents"][2].update(policy_id="random"))
    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.fields) == (4, ("agents",))
    assert report.detail == "tick 4 agents[2].policy_id: 기록 'random', manifest lineup 'greedy'"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda doc: doc.pop("lineup"), "manifest에 lineup 키가 없다"),
        (lambda doc: doc.update(lineup={"agent_01": "random"}), "manifest.lineup: 배열이어야"),
        (lambda doc: doc["lineup"].__setitem__(1, "greedy"), "manifest.lineup[1]: 객체여야"),
        (lambda doc: doc["lineup"][0].pop("agent_id"), "manifest.lineup[0]에 agent_id 키가"),
        (lambda doc: doc["lineup"][2].pop("policy_id"), "manifest.lineup[2]에 policy_id 키가"),
        (
            lambda doc: doc["lineup"][0].update(policy_id=3),
            "manifest.lineup[0].policy_id: 문자열이어야",
        ),
        (
            lambda doc: doc["lineup"][1].update(agent_id=None),
            "manifest.lineup[1].agent_id: 문자열이어야",
        ),
        (
            lambda doc: doc["lineup"][1].update(agent_id="agent_01"),
            "manifest.lineup에 같은 agent_id가 두 번 있다",
        ),
        (lambda doc: doc["lineup"].pop(), "manifest.lineup의 Agent 목록이 spec.agent_ids와 다르다"),
        (lambda doc: doc["lineup"].reverse(), "manifest.lineup의 Agent 목록이 spec.agent_ids와"),
        (
            lambda doc: doc["lineup"].append({"agent_id": "agent_04", "policy_id": "random"}),
            "manifest.lineup의 Agent 목록이 spec.agent_ids와 다르다",
        ),
        (
            lambda doc: doc["lineup"][2].update(agent_id="agent_09"),
            "manifest.lineup의 Agent 목록이 spec.agent_ids와 다르다",
        ),
    ],
    ids=[
        "missing",
        "not-a-list",
        "entry-not-object",
        "missing-agent_id",
        "missing-policy_id",
        "policy_id-int",
        "agent_id-null",
        "duplicate-agent",
        "missing-agent",
        "order",
        "extra-agent",
        "unknown-agent",
    ],
)
def test_malformed_manifest_lineup_is_a_read_error(
    run_dir: Path, change: Callable[[Doc], object], reason: str
) -> None:
    """manifest `lineup`의 형식이 틀리면 검증 기준이 없으므로 읽기 오류(manifest.json)다."""
    edit_doc(run_dir, "manifest.json", change)
    err = load_error(run_dir)
    assert (err.path, err.line) == (run_dir / "manifest.json", None)
    assert reason in err.reason


def test_lineup_entries_may_have_other_keys(run_dir: Path) -> None:
    """lineup 항목은 `agent_id`·`policy_id`만 본다. 다른 키(`policy_version`, `params`)는 없거나
    더 있어도 받는다(파일 최상위의 허용 규칙과 같다)."""

    def change(doc: Doc) -> None:
        del doc["lineup"][0]["policy_version"]
        doc["lineup"][1]["note"] = "extra"

    edit_doc(run_dir, "manifest.json", change)
    assert verify_run(load_run(run_dir)).ok


def test_cli_replay_malformed_lineup(run_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """lineup 형식 오류는 읽기 오류라 `replay`가 종료 코드 2로 끝난다(`replay --view`는
    `test_viewer_render.py`)."""
    edit_doc(run_dir, "manifest.json", lambda doc: doc["lineup"].pop())
    assert main(["replay", str(run_dir)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(f"mas_sandbox replay: 기록을 읽을 수 없다: {run_dir}")
    assert "manifest.lineup" in captured.err


# --- 지표 재계산 실패 ---------------------------------------------------------------------------


def test_unrecomputable_metrics_are_reported(run_dir: Path) -> None:
    """지표 계산에 쓰는 정책 쪽 필드(`latency_ns`)가 깨져 지표를 다시 계산할 수 없어도 예외 없이
    summary 지표 불일치로 보고한다."""
    edit_line(run_dir, 5, lambda line: line["agents"][0].update(latency_ns="slow"))
    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.fields) == (None, ("summary.metrics",))
    assert report.detail is not None and "지표를 다시 계산할 수 없다" in report.detail


@pytest.mark.parametrize("latency", [10**400, -(10**400)], ids=["huge", "huge-negative"])
def test_latency_too_large_for_a_float_is_reported(
    run_dir: Path, capsys: pytest.CaptureFixture[str], latency: int
) -> None:
    """#44 재현: `latency_ns`가 float으로 평균 낼 수 없을 만큼 크면(JSON 정수라 `load_run`은
    받는다) traceback(OverflowError) 대신 summary 지표 불일치로 끝난다(종료 코드 1)."""
    edit_line(run_dir, 1, lambda line: line["agents"][0].update(latency_ns=latency))
    report = verify_run(load_run(run_dir))
    assert (report.ok, report.first_mismatch, report.ticks_checked) == (False, None, TICKS_RUN)
    assert report.fields == ("summary.metrics",)
    assert report.detail is not None
    assert report.detail.startswith(
        "summary summary.metrics: 지표를 다시 계산할 수 없다: OverflowError: "
    )

    assert main(["replay", str(run_dir)]) == 1
    captured = capsys.readouterr()
    assert captured.err == ""
    out = captured.out.splitlines()
    assert out[1] == (
        "검증 실패 · summary가 다시 계산한 결과와 다르다 · 다른 필드 summary.metrics · "
        f"일치한 Tick {TICKS_RUN}개"
    )
    assert out[2].startswith("summary summary.metrics: 지표를 다시 계산할 수 없다: OverflowError")


@pytest.mark.parametrize("latency", [-1, 10**30], ids=["negative", "large-float-ok"])
def test_changed_latency_within_float_range_is_a_metrics_mismatch(
    run_dir: Path, capsys: pytest.CaptureFixture[str], latency: int
) -> None:
    """float으로 나타낼 수 있는 `latency_ns`(음수 포함)는 지표를 다시 계산할 수 있고, 기록된 지표와
    달라 판단 시간 지표 불일치다."""
    edit_line(run_dir, 1, lambda line: line["agents"][0].update(latency_ns=latency))
    report = verify_run(load_run(run_dir))
    assert report.fields == ("summary.metrics",)
    assert report.detail is not None
    assert report.detail.startswith("summary summary.metrics.agents[0].latency_")
    assert main(["replay", str(run_dir)]) == 1
    assert capsys.readouterr().err == ""


def test_unrecomputable_metrics_message_is_bounded(
    run_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """지표 함수는 틀린 값의 repr을 메시지에 넣는다. 기록의 값이 아주 길어도 보고는 짧게 자른다."""
    edit_line(run_dir, 1, lambda line: line["agents"][0].update(latency_ns="x" * 100_000))
    report = verify_run(load_run(run_dir))
    assert report.detail is not None
    assert report.detail.startswith(
        "summary summary.metrics: 지표를 다시 계산할 수 없다: ValueError"
    )
    assert len(report.detail) < 300 and report.detail.endswith("…")
    assert main(["replay", str(run_dir)]) == 1
    assert max(map(len, capsys.readouterr().out.splitlines())) < 300


def test_recomputed_value_too_long_to_print_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """다시 계산한 값이 파이썬의 정수 문자열 한도(4300자리)를 넘어도 traceback 없이 보고한다.
    `public_rules.score_loot`를 4300자리로 바꾸면(읽기는 받는다) 탈출한 Agent의 점수(가중치 ×
    인벤토리)가 한도를 넘는다. 관측이 없는 기록이라 Tick 비교는 모두 맞고 summary에서 다르다."""
    run_dir = record(tmp_path / "run", seed=7, record_observations=False)
    summary = read_doc(run_dir, "summary.json")
    index = next(
        i
        for i, agent in enumerate(summary["agents"])
        if agent["status"] == "EXTRACTED" and agent["inventory"] >= 2
    )
    edit_doc(
        run_dir,
        "initial_state.json",
        lambda doc: doc["public_rules"].update(score_loot=9 * 10**4299),
    )
    report = verify_run(load_run(run_dir))
    assert (report.first_mismatch, report.fields) == (None, ("summary.agents",))
    assert report.detail == (
        f"summary summary.agents[{index}].score: 기록 {summary['agents'][index]['score']}, "
        "재실행 <int: 4300자리가 넘는 정수가 있어 표시하지 않는다>"
    )
    assert main(["replay", str(run_dir)]) == 1
    assert capsys.readouterr().err == ""


def test_fallback_decisions_verify(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """정책 예외로 fallback(WAIT)이 들어간 기록도 검증을 통과한다(`requested_action`은 null,
    `submitted_action`은 WAIT). 지표의 fallback 비율도 다시 계산한 값과 같다."""

    def broken(self: RandomPolicy, observation: Observation) -> PolicyDecision:
        raise RuntimeError("정책 오류")

    monkeypatch.setattr(RandomPolicy, "decide", broken)
    run_dir = record(tmp_path / "run")
    monkeypatch.undo()
    lines = read_lines(run_dir)
    assert lines[0]["agents"][0]["fallback"]["reason"] == "POLICY_ERROR"
    assert verify_run(load_run(run_dir)).ok


class FailsOnTick:
    """Tick 6에서 실패하는 리스너. 기록기 뒤에 두면 기록기는 줄을 5개로 자른다."""

    def on_start(self, runner: EpisodeRunner) -> None:
        pass

    def on_tick(self, frame: TickFrame) -> None:
        if frame.result.tick == 6:
            raise RuntimeError("listener")

    def on_end(self, result: EpisodeResult) -> None:
        pass

    def on_error(self, error: BaseException, last_tick: int) -> None:
        pass


def record_failed(run_dir: Path) -> Path:
    """시드 42 RGG를 Tick 6에서 실패시킨 기록(summary `failed`, `last_tick` 5)."""
    config = load_scenario_config(ROOT / "configs" / "resource_race.toml")
    recorder = RunRecorder(run_dir, record_observations=True, created_at=NOW)
    runner = EpisodeRunner(config, 42, RGG, listeners=[recorder, FailsOnTick()])
    with pytest.raises(RuntimeError, match="listener"):
        runner.run()
    return run_dir


def test_record_failed_by_a_later_listener_verifies(tmp_path: Path) -> None:
    """기록기 뒤의 리스너가 Tick 6에서 실패한 기록(기록기는 줄을 5개로 자른다)도 검증된다."""
    run = load_run(record_failed(tmp_path / "run"))
    assert run.summary is not None and run.summary["last_tick"] == 5
    assert verify_run(run) == VerifyReport(True, 5, None, None)


def test_unbuildable_observation_is_reported(run_dir: Path) -> None:
    """관측을 다시 만들 수 없는 기록(시야 반경 0, DD-09)도 예외 없이 그 Tick의 `observations`
    불일치로 보고한다. 초기 상태 검사를 지나도록 spec과 초기 상태 기록을 일관되게 고친다."""
    run = load_run(run_dir)
    spec = replace(run.spec, rules=replace(run.spec.rules, vision_radius=0))
    spec_hash = static_hash(spec)
    initial = {
        **run.initial,
        "static_hash": spec_hash,
        "state": state_to_canonical(spec_hash, run.initial_state),
        "checksum": state_checksum(spec_hash, run.initial_state),
    }
    broken = replace(
        run,
        spec=spec,
        public_rules=replace(run.public_rules, vision_radius=0),
        initial=initial,
    )
    report = verify_run(broken)
    assert (report.first_mismatch, report.fields) == (1, ("observations",))
    assert report.detail is not None and "관측을 다시 만들 수 없다" in report.detail


def test_rule_change_fails_verification_but_frames_still_play(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """엔진 규칙이 바뀌면 옛 기록의 검증은 실패하는 것이 정상이다. 재생(`iter_frames`)은 기록된
    스냅샷을 쓰므로 그대로 된다(DD-21, 설계 "위험·미결정")."""
    original = engine_module.collision_priority
    monkeypatch.setattr(
        engine_module,
        "collision_priority",
        lambda spec, tick: tuple(reversed(original(spec, tick))),
    )
    run = load_run(run_dir)
    report = verify_run(run)
    assert (report.first_mismatch, report.fields[-1]) == (1, "priority")
    assert len(list(iter_frames(run))) == TICKS_RUN + 1


# --- T-F10-03 스키마 불일치 --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "line"),
    [
        ("manifest.json", None),
        ("initial_state.json", None),
        ("events.jsonl", 4),
        ("summary.json", None),
    ],
)
def test_schema_version_mismatch(run_dir: Path, name: str, line: int | None) -> None:
    """T-F10-03: `schema_version: 2` → 기대값·실제값을 담은 `RunLogError`."""
    if line is None:
        edit_doc(run_dir, name, lambda doc: doc.update(schema_version=2))
    else:
        edit_line(run_dir, line, lambda doc: doc.update(schema_version=2))

    error = load_error(run_dir, allow_partial=True)

    assert (error.path, error.line) == (run_dir / name, line)
    assert "schema_version이 다르다: 기대 1, 실제 2" in error.reason
    assert str(error).startswith(f"{run_dir / name}")


@pytest.mark.parametrize("value", ["1", True, 1.0, None])
def test_schema_version_must_be_the_integer_one(run_dir: Path, value: object) -> None:
    edit_doc(run_dir, "manifest.json", lambda doc: doc.update(schema_version=value))
    assert "schema_version이 다르다" in load_error(run_dir).reason


def test_missing_schema_version(run_dir: Path) -> None:
    edit_doc(run_dir, "initial_state.json", lambda doc: doc.pop("schema_version"))
    assert load_error(run_dir).reason == "schema_version 키가 없다"


# --- T-F10-04 잘린 마지막 줄 / 중단된 실행 ----------------------------------------------------


def truncate_last_line(run_dir: Path) -> None:
    path = run_dir / "events.jsonl"
    *lines, tail = path.read_bytes().split(b"\n")
    assert tail == b""
    last = lines.pop()
    path.write_bytes(b"".join(line + b"\n" for line in lines) + last[: len(last) // 2])


def test_truncated_last_line(run_dir: Path) -> None:
    """T-F10-04: 마지막 줄을 절반 자름 → "마지막 정상 tick=N-1" 오류. `allow_partial=True` →
    N-1 Tick까지 읽고 `partial=True`."""
    truncate_last_line(run_dir)

    error = load_error(run_dir)
    assert (error.path, error.line) == (run_dir / "events.jsonl", TICKS_RUN)
    assert f"마지막 정상 tick={TICKS_RUN - 1}" in error.reason

    run = load_run(run_dir, allow_partial=True)
    assert run.partial is True
    assert len(run.ticks) == len(run.states) == TICKS_RUN - 1
    assert run.summary is not None and run.summary["ticks_run"] == TICKS_RUN  # 읽은 그대로
    assert verify_run(run) == VerifyReport(True, TICKS_RUN - 1, None, None)


def test_fragment_after_a_finished_run_is_corruption(run_dir: Path) -> None:
    """끝난 실행은 events를 닫은 뒤 summary를 쓴다. 줄 수가 이미 summary와 맞는데 뒤에 줄바꿈 없는
    조각이 붙어 있으면 쓰다 멈춘 줄이 아니라 손상이다(`allow_partial`로도 넘어가지 않는다)."""
    with (run_dir / "events.jsonl").open("ab") as handle:
        handle.write(b'{"schema_version":1,"ti')
    error = load_error(run_dir, allow_partial=True)
    assert (error.path, error.line) == (run_dir / "events.jsonl", TICKS_RUN + 1)
    assert "끝난 실행(status completed)의 마지막 Tick 뒤에" in error.reason


def test_truncated_first_line_leaves_only_the_initial_state(run_dir: Path) -> None:
    (run_dir / "events.jsonl").write_bytes(b'{"schema_version":1,"ti')
    assert "마지막 정상 tick=0" in load_error(run_dir).reason
    run = load_run(run_dir, allow_partial=True)
    assert run.ticks == () and verify_run(run) == VerifyReport(True, 0, None, None)
    assert [frame.tick for frame in iter_frames(run)] == [0]


def test_interrupted_run_without_summary(tmp_path: Path) -> None:
    """실행 중에 멈춘 기록(manifest `running`, summary 없음, 줄은 모두 완전)도 중단된 실행이다.
    `allow_partial`이면 끝난 Tick까지 읽고 검증한다(F08 알려진 문제)."""
    config = load_scenario_config(ROOT / "configs" / "resource_race.toml")
    run_dir = tmp_path / "run"
    recorder = RunRecorder(run_dir, record_observations=False, created_at=NOW)
    runner = EpisodeRunner(config, 42, RGG, listeners=[recorder])
    runner.start()
    for _ in range(5):
        runner.step()
    recorder.close()

    error = load_error(run_dir)
    assert (error.path, error.line) == (run_dir / "manifest.json", None)
    assert "중단된 실행, 마지막 정상 tick=5 (status가 running이다)" in error.reason

    run = load_run(run_dir, allow_partial=True)
    assert (run.partial, run.summary, len(run.ticks)) == (True, None, 5)
    assert verify_run(run) == VerifyReport(True, 5, None, None)


def test_failed_run_is_read_without_allow_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """실패한 실행(F08 T-F08-02와 같은 상황)도 기록된 Tick까지 읽고 검증한다."""
    original = engine_module.step

    def failing(spec: WorldSpec, state: WorldState, actions: dict[str, Action]) -> TickResult:
        if state.tick == 4:
            raise RuntimeError("boom")
        return original(spec, state, actions)

    monkeypatch.setattr(engine_module, "step", failing)
    with pytest.raises(RuntimeError):
        record(tmp_path / "run")
    monkeypatch.undo()

    run = load_run(tmp_path / "run")
    assert run.partial is False
    assert run.summary is not None and run.summary["status"] == "failed"
    assert verify_run(run) == VerifyReport(True, 4, None, None)

    # 실패 기록의 events 줄 수는 summary의 last_tick과 같아야 한다(F08).
    edit_doc(tmp_path / "run", "summary.json", lambda doc: doc.update(last_tick=3))
    assert "last_tick 3, 줄 4" in load_error(tmp_path / "run").reason


# --- T-F10-05 중간 손상 -----------------------------------------------------------------------


def test_broken_middle_line_is_an_error_even_with_allow_partial(run_dir: Path) -> None:
    """T-F10-05: 중간 줄 JSON 깨짐 → 파일·줄 번호를 담은 오류. `allow_partial`로도 허용하지
    않는다."""
    path = run_dir / "events.jsonl"
    lines = path.read_bytes().split(b"\n")
    lines[69] = lines[69][:-10]
    path.write_bytes(b"\n".join(lines))

    for allow_partial in (False, True):
        error = load_error(run_dir, allow_partial=allow_partial)
        assert (error.path, error.line) == (path, 70)
        assert error.reason.startswith("JSON 오류")
        assert str(error).startswith(f"{path}:70: JSON 오류")


def test_broken_last_line_with_newline_is_corruption(run_dir: Path) -> None:
    """줄바꿈까지 쓴 줄은 기록기가 끝맺은 줄이다. 마지막 줄이라도 JSON이 깨졌으면 잘린 것이 아니라
    손상이다."""
    path = run_dir / "events.jsonl"
    lines = path.read_bytes().split(b"\n")
    lines[-2] = lines[-2][:-10]
    path.write_bytes(b"\n".join(lines))

    error = load_error(run_dir, allow_partial=True)
    assert (error.line, error.reason[:7]) == (TICKS_RUN, "JSON 오류")


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"", "JSON 오류"),
        (b"[1, 2]", "JSON 객체가 아니다: list"),
        (b'{"schema_version": 1, "schema_version": 1}', "키가 중복된다"),
        (b'{"schema_version": 1, "x": NaN}', "JSON에 쓸 수 없는 값: NaN"),
        (b'{"schema_version": 1, "x": "\xff"}', "UTF-8로 읽을 수 없다"),
    ],
)
def test_middle_line_format_errors(run_dir: Path, raw: bytes, reason: str) -> None:
    path = run_dir / "events.jsonl"
    lines = path.read_bytes().split(b"\n")
    lines[2] = raw
    path.write_bytes(b"\n".join(lines))
    error = load_error(run_dir)
    assert error.line == 3
    assert reason in error.reason


def test_document_json_error_reports_its_line(run_dir: Path) -> None:
    path = run_dir / "summary.json"
    text = path.read_text(encoding="ascii").splitlines()
    text[3] = text[3] + "}"
    path.write_text("\n".join(text), encoding="ascii")
    error = load_error(run_dir)
    assert (error.path, error.line) == (path, 4)


# --- T-F10-06 구조 오류 -----------------------------------------------------------------------


@pytest.mark.parametrize("name", ["manifest.json", "initial_state.json", "events.jsonl"])
def test_required_file_is_missing(run_dir: Path, name: str) -> None:
    """T-F10-06: `initial_state.json`(과 manifest, events) 없음 → 원인을 담은 오류."""
    (run_dir / name).unlink()
    error = load_error(run_dir, allow_partial=True)
    assert (error.path, error.line, error.reason) == (run_dir / name, None, "파일이 없다")


def test_skipped_tick_number(run_dir: Path) -> None:
    """T-F10-06: Tick 번호 건너뜀(1, 2, 4) → 줄 번호와 기대값·실제값을 담은 오류."""
    lines = read_lines(run_dir)
    del lines[2]
    write_lines(run_dir, lines)
    error = load_error(run_dir, allow_partial=True)
    assert (error.path, error.line) == (run_dir / "events.jsonl", 3)
    assert error.reason == "tick 번호가 이어지지 않는다: 기대 3, 실제 4"


def test_missing_or_non_directory_run_dir(tmp_path: Path) -> None:
    assert load_error(tmp_path / "nope").reason == "실행 기록 디렉터리가 없다"
    (tmp_path / "file").write_text("x", encoding="ascii")
    assert load_error(tmp_path / "file").reason == "디렉터리가 아니다"


def test_unreachable_run_dir_is_a_read_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ "없음" 말고 다른 OS 오류(너무 긴 이름 등)도 traceback 없이 읽기 오류(종료 코드 2)다."""
    too_long = tmp_path / ("x" * 300)
    assert load_error(too_long).reason.startswith("확인할 수 없다")
    assert main(["replay", str(too_long)]) == 2
    assert "기록을 읽을 수 없다" in capsys.readouterr().err


@pytest.mark.skipif(os.geteuid() == 0, reason="root는 권한 검사를 받지 않는다")
def test_permission_denied_is_a_read_error(run_dir: Path) -> None:
    os.chmod(run_dir, 0)
    try:
        error = load_error(run_dir / "x")
        assert error.reason.startswith("확인할 수 없다")
    finally:
        os.chmod(run_dir, 0o755)


def test_non_regular_files_are_rejected(run_dir: Path) -> None:
    """디렉터리나 FIFO는 열기 전에 거절한다. FIFO를 열면 쓰는 쪽이 생길 때까지 멈춘다."""
    events = run_dir / "events.jsonl"
    saved = events.read_bytes()
    events.unlink()
    os.mkfifo(events)
    error = load_error(run_dir)
    assert (error.path, error.reason) == (events, "일반 파일이 아니다")

    events.unlink()
    events.write_bytes(saved)
    (run_dir / "summary.json").unlink()
    (run_dir / "summary.json").mkdir()
    error = load_error(run_dir)
    assert (error.path, error.reason) == (run_dir / "summary.json", "일반 파일이 아니다")


def test_positions_outside_the_grid_are_rejected(run_dir: Path) -> None:
    """칸 범위는 격자로 정해지는 불변식이라 읽을 때 본다. 재생이 격자 밖 좌표를 받지 않는다."""
    edit_line(run_dir, 5, lambda line: line["state"]["agents"][0].__setitem__(1, -3))
    error = load_error(run_dir)
    assert error.line == 5
    assert error.reason.startswith("state: 'agent_01'의 위치가 격자 밖이다: [-3, ")


def test_surrogate_key_does_not_break_the_report(
    run_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """기록에서 온 키에 짝 없는 서로게이트가 있어도 보고와 CLI 출력은 UTF-8로 쓸 수 있다."""
    edit_line(run_dir, 5, lambda line: line["agents"][0]["applied_action"].update({"\udcff": 1}))
    report = verify_run(load_run(run_dir))
    assert report.detail is not None
    report.detail.encode("utf-8")  # UnicodeEncodeError가 나지 않는다
    assert main(["replay", str(run_dir)]) == 1
    capsys.readouterr().out.encode("utf-8")


def test_surrogate_in_manifest_does_not_break_the_cli(
    run_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI가 출력하는 기록의 문자열(엔진 버전 경고 등)도 서로게이트를 이스케이프한다."""
    edit_doc(run_dir, "manifest.json", lambda doc: doc.update(engine_version="0.1.0\udcff"))
    assert main(["replay", str(run_dir)]) == 0
    assert "0.1.0\\udcff" in capsys.readouterr().err


def test_summary_may_be_missing_only_for_interrupted_runs(run_dir: Path) -> None:
    """DD-23: summary는 중단된 실행이면 없을 수 있다. `completed`인데 없으면 오류다."""
    (run_dir / "summary.json").unlink()
    assert "summary.json이 없다" in load_error(run_dir).reason
    edit_doc(run_dir, "manifest.json", lambda doc: doc.update(status="running"))
    run = load_run(run_dir, allow_partial=True)
    assert (run.summary, run.partial) == (None, True)


def ids(cases: list[tuple[Any, ...]]) -> list[str]:
    """번호와 기대 메시지로 만든 테스트 id. 같은 메시지를 다른 입력으로 확인하는 경우가 있다."""
    return [f"{i}-{case[-1]}" for i, case in enumerate(cases)]


def set_state_agent(doc: Doc, index: int, value: object) -> None:
    doc["state"]["agents"][0][index] = value


INITIAL_ERRORS: list[tuple[Callable[[Doc], object], str]] = [
    (lambda d: d.pop("spec"), "initial_state에 spec 키가 없다"),
    (lambda d: d["spec"].update(extra=1), "spec에 모르는 키가 있다: 'extra'"),
    (lambda d: d["spec"]["rules"].pop("max_ticks"), "spec.rules에 키가 없다: max_ticks"),
    (lambda d: d["spec"]["rules"].update(max_ticks=200.0), "max_ticks: 정수여야 한다, 실제 200.0"),
    (lambda d: d["spec"]["rules"].update(max_ticks=True), "max_ticks: 정수여야 한다, 실제 True"),
    (lambda d: d["spec"]["grid"].__setitem__(0, "#X"), "spec.grid 0행에 모르는 문자"),
    (lambda d: d["spec"]["grid"].append("#"), "spec: tiles 모양이"),
    (lambda d: d["spec"].update(grid=[]), "spec.grid가 비어 있다"),
    (lambda d: d["spec"]["agent_ids"].append("agent_01"), "spec: agent_id가 중복된다"),
    (lambda d: d["spec"].update(collision_seed=-1), "spec: collision_seed는"),
    (lambda d: d["public_rules"].update(width=99), "public_rules가 spec의"),
    (lambda d: d["public_rules"].update(extra=1), "public_rules에 모르는 키"),
    (lambda d: set_state_agent(d, 3, 100.0), "state.agents[0]의 energy: 정수여야 한다, 실제"),
    (lambda d: set_state_agent(d, 3, True), "state.agents[0]의 energy: 정수여야 한다, 실제"),
    (lambda d: set_state_agent(d, 5, "GONE"), "state.agents[0]의 status: ACTIVE·EXTRACTED"),
    (lambda d: d["state"]["agents"][0].pop(), "6개여야 한다"),
    (lambda d: d["state"]["agents"].pop(), "spec.agent_ids"),
    (lambda d: d["state"]["resources"][0].__setitem__(3, 0), "자원 수량은 1 이상"),
    (lambda d: d["state"]["resources"][0].__setitem__(2, "GOLD"), "type: SUPPLY·LOOT 중 하나"),
    (
        lambda d: d["state"]["resources"].append(list(d["state"]["resources"][0])),
        "자원 칸이 중복된다",
    ),
    (lambda d: d["state"].update(tick=3), "초기 상태의 tick은 0이어야 한다: 3"),
    (lambda d: d["state"].update(extra=1), "state에 모르는 키"),
    (lambda d: d.update(checksum=None), "checksum: 문자열이어야"),
]


@pytest.mark.parametrize(("change", "reason"), INITIAL_ERRORS, ids=ids(INITIAL_ERRORS))
def test_initial_state_format_errors(
    run_dir: Path, change: Callable[[Doc], object], reason: str
) -> None:
    """엔진 입력이 되는 spec·규칙·상태는 키와 int 타입을 엄격히 본다(DD-23)."""
    edit_doc(run_dir, "initial_state.json", change)
    error = load_error(run_dir)
    assert error.path == run_dir / "initial_state.json"
    assert reason in error.reason


LINE_ERRORS: list[tuple[Callable[[Doc], object], str]] = [
    (lambda d: d.pop("agents"), "줄에 agents 키가 없다"),
    (lambda d: d.update(tick="5"), "tick: 정수여야 한다, 실제 '5'"),
    (lambda d: d["priority"].__setitem__(0, 1), "priority의 값: 문자열이어야 한다, 실제 1"),
    (lambda d: d["agents"].append(dict(d["agents"][0])), "agent_id가 두 번 있다: 'agent_01'"),
    (
        lambda d: d["agents"][0].update(submitted_action={"type": "FLY"}),
        "agents[0].submitted_action: 알 수 없는 행동 타입",
    ),
    (lambda d: d["agents"][0].pop("submitted_action"), "agents[0]에 submitted_action 키가"),
    (lambda d: d["state"].update(tick=4), "state.tick이 줄의 tick과 다르다: 줄 5, state 4"),
    (lambda d: d.update(terminated=1), "terminated: true/false여야"),
    (lambda d: d.update(termination_reason=0), "termination_reason: 문자열이어야"),
    (lambda d: d.update(observations=[]), "observations: 객체여야"),
    (lambda d: d.update(terminated=True), "종료된 Tick 뒤에 줄이 더 있다"),
]


@pytest.mark.parametrize(("change", "reason"), LINE_ERRORS, ids=ids(LINE_ERRORS))
def test_event_line_format_errors(
    run_dir: Path, change: Callable[[Doc], object], reason: str
) -> None:
    edit_line(run_dir, 5, change)
    error = load_error(run_dir, allow_partial=True)
    assert (error.path, error.line) == (run_dir / "events.jsonl", 5)
    assert reason in error.reason


ENDING_ERRORS: list[tuple[str, Callable[[Doc], object], str]] = [
    ("summary.json", lambda d: d.update(ticks_run=139), "ticks_run 139, 줄 140"),
    ("summary.json", lambda d: d.update(final_checksum="0"), "final_checksum이 마지막 줄"),
    ("summary.json", lambda d: d.update(termination_reason="MAX_TICKS"), "termination_reason"),
    ("summary.json", lambda d: d.update(status="failed"), "summary failed, manifest completed"),
    ("summary.json", lambda d: d.update(status="done"), "하나여야 한다, 실제 'done'"),
    ("manifest.json", lambda d: d.update(status="aborted"), "running·completed·failed 중 하나여야"),
    ("manifest.json", lambda d: d.pop("engine_version"), "manifest에 engine_version 키가"),
]


@pytest.mark.parametrize(("name", "change", "reason"), ENDING_ERRORS, ids=ids(ENDING_ERRORS))
def test_manifest_and_summary_consistency(
    run_dir: Path, name: str, change: Callable[[Doc], object], reason: str
) -> None:
    """끝난 실행은 summary와 events 줄 수·마지막 체크섬·종료 이유가 맞아야 한다."""
    edit_doc(run_dir, name, change)
    error = load_error(run_dir)
    assert reason in error.reason


def test_unknown_top_level_keys_are_accepted(run_dir: Path) -> None:
    """파일 최상위의 모르는 키는 받는다(F09의 `metrics`처럼 버전을 올리지 않고 더한 키)."""
    for name in ("manifest.json", "initial_state.json", "summary.json"):
        edit_doc(run_dir, name, lambda doc: doc.update(future_key=[1, 2]))
    edit_line(run_dir, 5, lambda doc: doc.update(future_key={"a": 1}))
    assert verify_run(load_run(run_dir)).ok


def test_summary_without_metrics_is_accepted(run_dir: Path) -> None:
    """F09 전 기록에는 `metrics`가 없다. 읽는 데 필요한 키가 아니다."""
    edit_doc(run_dir, "summary.json", lambda doc: doc.pop("metrics"))
    assert verify_run(load_run(run_dir)).ok


# --- T-F10-07 재생 데이터 ---------------------------------------------------------------------


def test_frames_follow_the_recorded_states(run_dir: Path) -> None:
    """T-F10-07: `iter_frames`의 상태 열이 events의 `state` 열과 같다. 프레임 0은 초기 상태다."""
    run = load_run(run_dir)
    frames = list(iter_frames(run))
    lines = read_lines(run_dir)
    spec_hash = run.initial["static_hash"]
    assert isinstance(spec_hash, str)

    assert [frame.tick for frame in frames] == list(range(TICKS_RUN + 1))
    assert (frames[0].state, frames[0].records, frames[0].observations) == (
        run.initial_state,
        (),
        None,
    )
    assert state_to_canonical(spec_hash, frames[0].state) == run.initial["state"]
    assert [state_to_canonical(spec_hash, f.state) for f in frames[1:]] == [
        line["state"] for line in lines
    ]
    assert [list(f.records) for f in frames[1:]] == [line["agents"] for line in lines]


def test_recorded_observations_match_the_previous_frame(run_dir: Path) -> None:
    """T-F10-07: k번째 줄의 기록된 관측이 프레임 k-1 상태로 다시 계산한 관측과 같다(DD-02·10)."""
    run = load_run(run_dir)
    frames = list(iter_frames(run))
    off_by_one = 0
    for previous, frame in zip(frames, frames[1:], strict=False):
        assert frame.observations is not None
        assert list(frame.observations) == list(previous.state.active_ids())
        for agent_id, recorded in frame.observations.items():
            rebuilt = build_observation(run.spec, previous.state, agent_id, run.public_rules)
            assert rebuilt.to_dict() == recorded
            assert observation_at(run, frame.tick, agent_id) == rebuilt
            if frame.state.agent(agent_id).status is AgentStatus.ACTIVE:
                after = build_observation(run.spec, frame.state, agent_id, run.public_rules)
                off_by_one += after.to_dict() != recorded
    # Tick 뒤 상태로 만들면 대부분 다르다. 위 비교가 프레임 순서를 실제로 가려낸다는 확인이다.
    assert off_by_one > TICKS_RUN


def test_frames_without_recorded_observations(tmp_path: Path) -> None:
    """관측 없이 기록한 실행은 `observations`가 `None`이고, `observation_at`으로 다시 계산한다."""
    run = load_run(record(tmp_path / "run", record_observations=False))
    frames = list(iter_frames(run))
    assert all(frame.observations is None for frame in frames)
    assert observation_at(run, 1, "agent_01").tick == 1


def test_observation_at_bounds_and_inactive_agents(run_dir: Path) -> None:
    run = load_run(run_dir)
    for tick in (0, TICKS_RUN + 1):
        with pytest.raises(IndexError):
            observation_at(run, tick, "agent_01")
    tick, agent_id = next(
        (k + 2, a.agent_id)
        for k, state in enumerate(run.states[:-1])
        for a in state.agents
        if a.status is not AgentStatus.ACTIVE
    )
    with pytest.raises(ValueError, match="ACTIVE가 아닌"):
        observation_at(run, tick, agent_id)


# --- T-F10-08 CLI -----------------------------------------------------------------------------


def test_cli_replay_ok(run_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """T-F10-08: 정상 → 종료 코드 0. 최종 체크섬은 summary와 같다."""
    assert main(["replay", str(run_dir)]) == 0
    captured = capsys.readouterr()
    final = read_doc(run_dir, "summary.json")["final_checksum"]
    assert captured.out.splitlines() == [
        f"기록 {run_dir} · status completed · Tick {TICKS_RUN}",
        f"검증 통과 · 초기 상태와 Tick {TICKS_RUN}개 모두 기록과 같다",
        f"최종 체크섬 {final}",
    ]
    assert captured.err == ""


def test_cli_replay_tampered(run_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """T-F10-08: 변조 → 종료 코드 1, 첫 불일치 Tick과 다른 필드를 출력한다."""
    edit_line(run_dir, 7, lambda line: line["state"]["agents"][0].__setitem__(3, 0))
    assert main(["replay", str(run_dir)]) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[1] == "검증 실패 · 첫 불일치 tick 7 · 다른 필드 state · 일치한 Tick 6개"
    assert out[2].startswith("tick 7 state.agents[0][3]: 기록 0, 재실행 ")


def test_cli_replay_summary_mismatch(run_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """summary만 다르면 종료 코드 1이고, Tick이 아니라 summary가 다르다고 알린다."""
    edit_doc(run_dir, "summary.json", lambda doc: doc["agents"][1].update(score=999))
    assert main(["replay", str(run_dir)]) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[1] == (
        "검증 실패 · summary가 다시 계산한 결과와 다르다 · 다른 필드 summary.agents · "
        f"일치한 Tick {TICKS_RUN}개"
    )
    assert out[2] == "summary summary.agents[1].score: 기록 999, 재실행 0"


def test_cli_replay_missing_directory(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """T-F10-08: 없는 디렉터리 → 종료 코드 2, 오류는 stderr."""
    assert main(["replay", str(tmp_path / "nope")]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"replay: 기록을 읽을 수 없다: {tmp_path / 'nope'}: 실행 기록 디렉터리가 없다" in (
        captured.err
    )


def test_cli_replay_partial(run_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    truncate_last_line(run_dir)
    assert main(["replay", str(run_dir)]) == 2
    assert f"마지막 정상 tick={TICKS_RUN - 1}" in capsys.readouterr().err
    assert main(["replay", "--allow-partial", str(run_dir)]) == 0
    out = capsys.readouterr().out
    assert f"Tick {TICKS_RUN - 1} (중단된 실행, tick {TICKS_RUN - 1}까지)" in out


def test_cli_replay_warns_about_engine_version(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """manifest의 `engine_version`이 현재와 다르면 경고를 출력하고 검증을 계속한다."""
    monkeypatch.setattr(cli_module, "__version__", "9.9.9")
    assert main(["replay", str(run_dir)]) == 0
    captured = capsys.readouterr()
    assert "경고: 기록의 engine_version이 현재 버전과 다르다: 기록 0.1.0, 현재 9.9.9" in (
        captured.err
    )
    assert "검증 통과" in captured.out


# --- 형식 정의의 한 곳 -------------------------------------------------------------------------


def test_engine_agent_keys_match_record_fields(run_dir: Path) -> None:
    """`ENGINE_AGENT_KEYS`는 `record_to_dict()`의 키이고, 기록된 Agent 항목에 같은 순서로 들어
    있다."""
    entry = read_lines(run_dir)[0]["agents"][0]
    assert [key for key in entry if key in ENGINE_AGENT_KEYS] == list(ENGINE_AGENT_KEYS)


def test_run_log_error_message_and_pickling(tmp_path: Path) -> None:
    import pickle

    error = RunLogError(tmp_path / "events.jsonl", 3, "이유")
    assert str(error) == f"{tmp_path / 'events.jsonl'}:3: 이유"
    copy = pickle.loads(pickle.dumps(error))
    assert (copy.path, copy.line, copy.reason) == (error.path, 3, "이유")
    assert str(RunLogError(tmp_path, None, "x")) == f"{tmp_path}: x"

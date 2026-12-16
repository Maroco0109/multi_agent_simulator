"""F06 인수 테스트 T-F06-02~04: RandomPolicy, GreedyPolicy 규칙, 등록표."""

import copy
import dataclasses
import pickle
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence

import pytest

from mas_sandbox.core.actions import Action, ActionType
from mas_sandbox.core.models import (
    AgentState,
    AgentStatus,
    Direction,
    GridMap,
    Position,
    Resource,
    ResourceType,
    Rules,
    TileType,
    WorldSpec,
    WorldState,
)
from mas_sandbox.core.observation import Observation, build_observation, public_rules_from
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.policies import (
    AgentPolicy,
    GreedyPolicy,
    MetadataValue,
    PolicyConfigError,
    PolicyDecision,
    PolicyNotResetError,
    RandomPolicy,
    available_policies,
    make_policy,
    policy_param_names,
)

P = Position
N, E, S, W = Direction.N, Direction.E, Direction.S, Direction.W
TILES = {".": TileType.EMPTY, "#": TileType.WALL, "X": TileType.EXIT}
SUPPLY = Resource(ResourceType.SUPPLY, 1)
LOOT = Resource(ResourceType.LOOT, 1)
OPEN_20 = ["." * 20] * 20


def observe(
    me: AgentState,
    resources: Mapping[Position, Resource] | None = None,
    rows: Sequence[str] = OPEN_20,
    others: Iterable[Position] = (),
    *,
    max_energy: int = 100,
    vision_radius: int = 3,
) -> Observation:
    """`rows` 맵에서 `me`가 보는 관측. `others` 칸에 다른 ACTIVE Agent를 세운다."""
    agents = [
        me,
        *(AgentState(f"z{i:02d}", p, 50, 0, AgentStatus.ACTIVE) for i, p in enumerate(others)),
    ]
    grid = GridMap(len(rows[0]), len(rows), tuple(tuple(TILES[c] for c in r) for r in rows))
    rules = Rules(
        max_ticks=200,
        initial_energy=max_energy,
        max_energy=max_energy,
        energy_per_tick=1,
        supply_gain=20,
        vision_radius=vision_radius,
    )
    spec = WorldSpec(grid, rules, tuple(a.agent_id for a in agents), collision_seed=1)
    state = WorldState.create(0, agents, resources or {})
    return build_observation(spec, state, me.agent_id, public_rules_from(spec, 10, 20))


def me_at(x: int, y: int, *, energy: int = 50, inventory: int = 0) -> AgentState:
    return AgentState("me", P(x, y), energy, inventory, AgentStatus.ACTIVE)


def greedy(**params: int) -> GreedyPolicy:
    policy = GreedyPolicy(**params)
    policy.reset(agent_id="me", seed=7)
    return policy


def random_observations(count: int, seed: int) -> list[Observation]:
    """작은 무작위 월드(벽 25%, 탈출구 10%, 자원, 다른 Agent)에서 무작위 Agent의 관측 `count`개.

    에너지는 1·15·25·50·99·100 중에서 골라 Greedy의 모든 규칙과 SUPPLY_FULL 경계가 나오게 한다.
    """
    rng = DeterministicRng(seed)
    result: list[Observation] = []
    while len(result) < count:
        width, height = 3 + rng.randbelow(6), 3 + rng.randbelow(6)
        rows = []
        for _ in range(height):
            row = ""
            for _ in range(width):
                roll = rng.randbelow(20)
                row += "#" if roll < 5 else "X" if roll < 7 else "."
            rows.append(row)
        open_cells = [P(x, y) for y in range(height) for x in range(width) if rows[y][x] != "#"]
        if len(open_cells) < 2:
            continue
        cells = rng.shuffle(open_cells)
        n_agents = 1 + rng.randbelow(min(4, len(cells)))
        energy_choices = (1, 15, 25, 50, 99, 100)
        me = AgentState(
            "me",
            cells[0],
            rng.choice(energy_choices),
            rng.randbelow(5),
            AgentStatus.ACTIVE,
        )
        others = cells[1:n_agents]
        resources: dict[Position, Resource] = {}
        for p in cells[n_agents:]:
            roll = rng.randbelow(4)
            if roll == 0:
                resources[p] = Resource(ResourceType.SUPPLY, 1 + rng.randbelow(3))
            elif roll == 1:
                resources[p] = Resource(ResourceType.LOOT, 1 + rng.randbelow(3))
        if rng.randbelow(3) == 0:
            # 자기 칸에도 자원을 둔다(COLLECT·SUPPLY_FULL 경로).
            resources[me.position] = Resource(rng.choice(tuple(ResourceType)), 1)
        result.append(observe(me, resources, rows, others, vision_radius=1 + rng.randbelow(3)))
    return result


# 타입 확인: mypy --strict tests가 두 정책을 AgentPolicy로 받아들이는지 본다(T-F06 1단계).
_RANDOM_AS_PROTOCOL: AgentPolicy = RandomPolicy()
_GREEDY_AS_PROTOCOL: AgentPolicy = GreedyPolicy()


def test_policies_expose_id_version_params() -> None:
    assert (_RANDOM_AS_PROTOCOL.policy_id, _RANDOM_AS_PROTOCOL.version) == ("random", "1")
    assert (_GREEDY_AS_PROTOCOL.policy_id, _GREEDY_AS_PROTOCOL.version) == ("greedy", "1")
    assert dict(_RANDOM_AS_PROTOCOL.params) == {}
    assert dict(_GREEDY_AS_PROTOCOL.params) == {
        "low_energy": 30,
        "return_loot": 3,
        "critical_energy": 20,
    }
    assert dict(GreedyPolicy(low_energy=25).params)["low_energy"] == 25


@pytest.mark.parametrize("policy", [RandomPolicy(), GreedyPolicy()])
def test_decide_before_reset_raises(policy: AgentPolicy) -> None:
    with pytest.raises(PolicyNotResetError):
        policy.decide(observe(me_at(5, 5)))


def test_decision_metadata_is_a_copy() -> None:
    source: dict[str, str | int | bool] = {"rule": 3}
    decision = PolicyDecision(Action.wait(), metadata=source)
    source["rule"] = 5

    assert decision.metadata == {"rule": 3}


def test_decision_survives_pickle_deepcopy_asdict() -> None:
    """F07·F08이 결정을 복사·직렬화할 수 있다(MappingProxyType이면 셋 다 TypeError)."""
    decision = PolicyDecision(Action.move(E), "rule3 LOOT (1,2) d=1", {"rule": 3, "ok": True})

    assert pickle.loads(pickle.dumps(decision)) == decision
    assert copy.deepcopy(decision) == decision
    assert dataclasses.asdict(decision)["metadata"] == {"rule": 3, "ok": True}


@pytest.mark.parametrize(
    ("metadata", "message"),
    [
        ({"p": 0.5}, r"metadata\['p'\]는 str·int·bool"),
        ({"xs": [1]}, r"metadata\['xs'\]는 str·int·bool"),
        ({"none": None}, r"metadata\['none'\]는 str·int·bool"),
        ({1: "a"}, "metadata 키는 str"),
    ],
)
def test_decision_metadata_types_are_checked(metadata: dict[object, object], message: str) -> None:
    """기록(F08) 단계가 아니라 decide() 안에서 오류가 나야 Runner가 POLICY_ERROR로 처리한다."""
    with pytest.raises(TypeError, match=message):
        PolicyDecision(Action.wait(), metadata=metadata)  # type: ignore[arg-type]


def test_decision_metadata_ints_must_fit_in_64_bits() -> None:
    """아주 큰 int는 json.dumps가 거절하므로(4300자리 제한) 생성할 때 막는다."""
    edge: dict[str, MetadataValue] = {"lo": -(1 << 63), "hi": (1 << 63) - 1, "flag": True}
    assert PolicyDecision(Action.wait(), metadata=edge).metadata == edge
    for value in (1 << 63, -(1 << 63) - 1, 10**5000):
        with pytest.raises(ValueError, match=r"metadata\['n'\]는 -2\^63 이상"):
            PolicyDecision(Action.wait(), metadata={"n": value})


# T-F06-02 RandomPolicy ----------------------------------------------------------


def action_sequence(policy: AgentPolicy, observations: Sequence[Observation]) -> list[Action]:
    return [policy.decide(o).action for o in observations]


def test_random_actions_are_always_legal() -> None:
    observations = random_observations(1000, seed=202)
    policy = RandomPolicy()
    policy.reset(agent_id="me", seed=1)

    chosen = action_sequence(policy, observations)

    assert all(a in o.legal_actions for a, o in zip(chosen, observations, strict=True))
    # 빈 통과가 아니도록: 7가지 행동이 모두 한 번 이상 나왔다.
    assert {a for a in chosen} == {
        *(Action.move(d) for d in Direction),
        Action.collect(),
        Action.extract(),
        Action.wait(),
    }


def test_random_same_seed_same_sequence_and_reset_replays() -> None:
    observations = random_observations(200, seed=303)
    a, b, c = RandomPolicy(), RandomPolicy(), RandomPolicy()
    a.reset(agent_id="agent_01", seed=42)
    b.reset(agent_id="agent_01", seed=42)
    c.reset(agent_id="agent_01", seed=43)

    first = action_sequence(a, observations)

    assert action_sequence(b, observations) == first
    assert action_sequence(c, observations) != first
    a.reset(agent_id="agent_01", seed=42)
    assert action_sequence(a, observations) == first


def test_random_is_roughly_uniform_over_legal_actions() -> None:
    """열린 칸에서 legal 5개(MOVE 4, WAIT)를 1,000번 고르면 각 행동이 150~250번."""
    observation = observe(me_at(10, 10))
    assert len(observation.legal_actions) == 5
    policy = RandomPolicy()
    policy.reset(agent_id="me", seed=9)

    counts = Counter(policy.decide(observation).action for _ in range(1000))

    assert set(counts) == set(observation.legal_actions)
    assert all(150 <= n <= 250 for n in counts.values())


# T-F06-03 Greedy 규칙 -----------------------------------------------------------


def decide(policy: GreedyPolicy, observation: Observation) -> PolicyDecision:
    decision = policy.decide(observation)
    assert decision.action in observation.legal_actions
    return decision


def test_a_low_energy_prefers_farther_supply_over_nearer_loot() -> None:
    """(a) 에너지 25, SUPPLY 거리 2(동쪽), LOOT 거리 1(북쪽) → SUPPLY 쪽 이동."""
    obs = observe(me_at(10, 10, energy=25), {P(12, 10): SUPPLY, P(10, 9): LOOT})

    decision = decide(greedy(), obs)

    assert decision.action == Action.move(E)
    assert decision.reason_summary == "rule1 SUPPLY (12,10) d=2"


def test_b_low_energy_without_supply_goes_for_loot() -> None:
    """(b) 에너지 25, SUPPLY 없음, 인벤토리 0, LOOT 보임 → LOOT 쪽.

    에너지 25 > 20이라 바로 옆 EXIT로 가지 않는다.
    """
    rows = [row for row in OPEN_20]
    rows[9] = rows[9][:10] + "X" + rows[9][11:]  # 북쪽 바로 옆에 탈출구
    obs = observe(me_at(10, 10, energy=25), {P(10, 12): LOOT}, rows)

    decision = decide(greedy(), obs)

    assert decision.action == Action.move(S)
    assert decision.reason_summary == "rule3 LOOT (10,12) d=2"


def test_c_full_inventory_goes_to_exit_over_nearer_loot() -> None:
    """(c) 에너지 50, 인벤토리 3, EXIT(거리 3)와 더 가까운 LOOT(거리 1) → EXIT 쪽."""
    rows = [row for row in OPEN_20]
    rows[10] = rows[10][:7] + "X" + rows[10][8:]  # (7,10)
    obs = observe(me_at(10, 10, energy=50, inventory=3), {P(11, 10): LOOT}, rows)

    decision = decide(greedy(), obs)

    assert decision.action == Action.move(W)
    assert decision.reason_summary == "rule2 EXIT (7,10) d=3"


def test_d_critical_energy_goes_to_exit() -> None:
    """(d) 에너지 15, 인벤토리 0, EXIT 보임 → EXIT 쪽(LOOT가 더 가까워도)."""
    rows = [row for row in OPEN_20]
    rows[12] = rows[12][:10] + "X" + rows[12][11:]  # (10,12)
    obs = observe(me_at(10, 10, energy=15), {P(9, 10): LOOT}, rows)

    decision = decide(greedy(), obs)

    assert decision.action == Action.move(S)
    assert decision.reason_summary == "rule2 EXIT (10,12) d=2"


def test_d2_supply_rule_comes_before_exit_rule() -> None:
    """에너지 15, 인벤토리 3이면 rule 1·2 조건이 모두 맞는다. 더 먼 SUPPLY가 EXIT보다 먼저다."""
    rows = [row for row in OPEN_20]
    rows[9] = rows[9][:10] + "X" + rows[9][11:]  # (10,9), 거리 1
    obs = observe(me_at(10, 10, energy=15, inventory=3), {P(10, 13): SUPPLY}, rows)

    decision = decide(greedy(), obs)

    assert decision.action == Action.move(S)
    assert decision.reason_summary == "rule1 SUPPLY (10,13) d=3"


def test_c2_full_inventory_without_exit_keeps_looting() -> None:
    """인벤토리 3이어도 닿을 수 있는 EXIT가 없으면 rule 3으로 넘어간다."""
    obs = observe(me_at(10, 10, inventory=3), {P(10, 11): LOOT})

    decision = decide(greedy(), obs)

    assert decision.action == Action.move(S)
    assert decision.reason_summary == "rule3 LOOT (10,11) d=1"


def test_e_on_loot_collects() -> None:
    """(e) LOOT 칸 위 → COLLECT."""
    obs = observe(me_at(10, 10), {P(10, 10): LOOT, P(11, 10): LOOT})

    decision = decide(greedy(), obs)

    assert decision.action == Action.collect()
    assert decision.reason_summary == "rule3 LOOT (10,10) d=0"


def test_e2_low_energy_on_supply_collects() -> None:
    obs = observe(me_at(10, 10, energy=25), {P(10, 10): SUPPLY})

    assert decide(greedy(), obs).action == Action.collect()


def test_f_on_exit_with_full_inventory_extracts() -> None:
    """(f) EXIT 위, 인벤토리 3 → EXTRACT."""
    rows = [row for row in OPEN_20]
    rows[10] = rows[10][:10] + "X" + rows[10][11:]
    obs = observe(me_at(10, 10, inventory=3), {P(11, 10): LOOT}, rows)

    decision = decide(greedy(), obs)

    assert decision.action == Action.extract()
    assert decision.reason_summary == "rule2 EXIT (10,10) d=0"


def test_f2_on_exit_without_reason_to_leave_does_not_extract() -> None:
    """EXIT 위라도 인벤토리 0, 에너지 50이면 rule 2가 아니라서 LOOT로 간다."""
    rows = [row for row in OPEN_20]
    rows[10] = rows[10][:10] + "X" + rows[10][11:]
    obs = observe(me_at(10, 10, inventory=0), {P(11, 10): LOOT}, rows)

    assert decide(greedy(), obs).action == Action.move(E)


def test_g_nothing_visible_picks_a_legal_move() -> None:
    """(g) 아무것도 안 보임 → legal MOVE 중 하나. 시드에 따라 네 방향이 모두 나온다."""
    obs = observe(me_at(10, 10))
    moves = {a for a in obs.legal_actions if a.type is ActionType.MOVE}
    assert len(moves) == 4

    chosen = set()
    for seed in range(40):
        policy = GreedyPolicy()
        policy.reset(agent_id="me", seed=seed)
        decision = decide(policy, obs)
        assert decision.action in moves
        assert decision.reason_summary is not None
        assert decision.reason_summary.startswith("rule5 MOVE")
        chosen.add(decision.action)

    assert chosen == moves


def test_g2_random_move_avoids_blocked_directions() -> None:
    """맵 모서리 + 동쪽 벽: legal MOVE는 S 하나뿐이다."""
    rows = [".#...", ".....", "....."]
    obs = observe(me_at(0, 0), rows=rows)

    for seed in range(10):
        policy = GreedyPolicy()
        policy.reset(agent_id="me", seed=seed)
        assert decide(policy, obs).action == Action.move(S)


def test_h_boxed_in_waits() -> None:
    """(h) 사방이 막힘(벽 셋, 다른 Agent 하나) → WAIT."""
    rows = [".....", "..#..", ".#.#.", ".....", "....."]
    obs = observe(me_at(2, 2), rows=rows, others=[P(2, 3)])

    decision = decide(greedy(), obs)

    assert decision.action == Action.wait()
    assert decision.reason_summary == "rule5 WAIT (no legal move)"


def wall_column(x: int, ys: range) -> list[str]:
    rows = list(OPEN_20)
    for y in ys:
        rows[y] = rows[y][:x] + "#" + rows[y][x + 1 :]
    return rows


# (i)의 맵: (10,10)에서 볼 때 x=11 열이 시야 안에서 모두 벽이라, 동쪽 칸들((12,9), (12,10),
# (12,11), (13,10))은 보이기는 해도 보이는 칸만으로는 닿을 수 없다. 실제 우회로는 시야 밖에 있다.
WALLED = wall_column(11, range(7, 14))


def test_i_unreachable_loot_behind_wall_falls_through_to_rule5() -> None:
    """(i) 거리 2인 LOOT(12,10)가 벽 너머라 보이는 칸으로는 닿지 않음 → 도달 불가, 무작위 이동."""
    obs = observe(me_at(10, 10), {P(12, 10): LOOT}, WALLED)

    decision = decide(greedy(), obs)

    assert decision.reason_summary is not None
    assert decision.reason_summary.startswith("rule5 MOVE")
    assert decision.action in {Action.move(N), Action.move(S), Action.move(W)}


def test_i2_unreachable_loot_skipped_for_farther_reachable_loot() -> None:
    obs = observe(me_at(10, 10), {P(12, 10): LOOT, P(10, 13): LOOT}, WALLED)

    decision = decide(greedy(), obs)

    assert decision.action == Action.move(S)
    assert decision.reason_summary == "rule3 LOOT (10,13) d=3"


def test_i3_unreachable_supply_falls_through_to_loot() -> None:
    obs = observe(me_at(10, 10, energy=25), {P(12, 10): SUPPLY, P(8, 10): LOOT}, WALLED)

    decision = decide(greedy(), obs)

    assert decision.action == Action.move(W)
    assert decision.reason_summary == "rule3 LOOT (8,10) d=2"


def test_equal_distance_targets_pick_smallest_yx() -> None:
    """같은 거리 2의 LOOT (10,12)와 (12,10): (y, x)가 작은 (12,10)으로."""
    obs = observe(me_at(10, 10), {P(10, 12): LOOT, P(12, 10): LOOT})

    decision = decide(greedy(), obs)

    assert decision.action == Action.move(E)
    assert decision.reason_summary == "rule3 LOOT (12,10) d=2"


def test_other_agent_is_routed_around() -> None:
    """LOOT(12,10)로 가는 직선 칸 (11,10)에 다른 Agent가 있으면 돌아간다(거리 4)."""
    obs = observe(me_at(10, 10), {P(12, 10): LOOT}, others=[P(11, 10)])

    decision = decide(greedy(), obs)

    # 거리 4 경로는 위·아래 둘이지만 N·E·S·W 순 확장과 먼저 발견한 부모 유지로 위쪽이다:
    # (10,9) → (11,9) → (12,9) → (12,10).
    assert decision.action == Action.move(N)
    assert decision.reason_summary == "rule3 LOOT (12,10) d=4"


def test_target_occupied_by_other_agent_is_unreachable() -> None:
    obs = observe(me_at(10, 10), {P(12, 10): LOOT, P(10, 7): LOOT}, others=[P(12, 10)])

    decision = decide(greedy(), obs)

    assert decision.reason_summary == "rule3 LOOT (10,7) d=3"


def test_corridor_blocked_by_agent_does_not_repeat_failed_move() -> None:
    """한 줄 복도에서 LOOT(5,1) 앞 (3,1)을 다른 Agent가 막으면 LOOT는 도달 불가다.

    그쪽으로 MOVE를 내서 BLOCKED_OCCUPIED를 반복하지 않고, 남은 legal 이동(W)을 고른다.
    """
    rows = ["#######", "#.....#", "#######"]
    obs = observe(me_at(2, 1), {P(5, 1): LOOT}, rows, others=[P(3, 1)])

    for seed in range(10):
        policy = GreedyPolicy()
        policy.reset(agent_id="me", seed=seed)
        decision = decide(policy, obs)
        assert decision.action == Action.move(W)
        assert decision.reason_summary == "rule5 MOVE W (no target)"


def test_thresholds_are_parameters() -> None:
    """임계값을 바꾸면 규칙 선택이 바뀐다."""
    supply_obs = observe(me_at(10, 10, energy=40), {P(12, 10): SUPPLY, P(10, 9): LOOT})
    assert decide(greedy(), supply_obs).action == Action.move(N)  # 40 > 30: LOOT
    assert decide(greedy(low_energy=40), supply_obs).action == Action.move(E)

    rows = [row for row in OPEN_20]
    rows[10] = rows[10][:7] + "X" + rows[10][8:]
    exit_obs = observe(me_at(10, 10, inventory=2), {P(11, 10): LOOT}, rows)
    assert decide(greedy(), exit_obs).action == Action.move(E)  # 2 < 3: LOOT
    assert decide(greedy(return_loot=2), exit_obs).action == Action.move(W)

    critical_obs = observe(me_at(10, 10, energy=25), {P(11, 10): LOOT}, rows)
    assert decide(greedy(), critical_obs).action == Action.move(E)  # 25 > 20: LOOT
    assert decide(greedy(critical_energy=25), critical_obs).action == Action.move(W)


def test_full_energy_skips_supply_rule() -> None:
    """low_energy ≥ max_energy인 설정에서도 에너지가 가득이면 SUPPLY를 노리지 않는다(DD-05)."""
    obs = observe(me_at(10, 10, energy=100), {P(10, 10): SUPPLY, P(11, 10): LOOT})
    assert Action.collect() not in obs.legal_actions

    decision = decide(greedy(low_energy=100), obs)

    assert decision.action == Action.move(E)


def test_greedy_actions_are_always_legal_on_random_observations() -> None:
    """무작위 관측 1,000개 × 파라미터 3가지에서 Greedy 행동이 모두 legal이고 모든 규칙이 나온다."""
    observations = random_observations(1000, seed=404)
    rules_seen: Counter[str] = Counter()
    for params in ({}, {"low_energy": 100, "critical_energy": 0}, {"return_loot": 0}):
        policy = greedy(**params)
        for obs in observations:
            decision = policy.decide(obs)
            assert decision.action in obs.legal_actions, (params, obs, decision)
            assert decision.reason_summary is not None
            rules_seen[decision.reason_summary[:5]] += 1

    assert set(rules_seen) == {"rule1", "rule2", "rule3", "rule5"}
    assert all(n >= 20 for n in rules_seen.values())


def test_greedy_is_deterministic_per_seed_and_reset_replays() -> None:
    observations = random_observations(300, seed=505)
    a, b = GreedyPolicy(), GreedyPolicy()
    a.reset(agent_id="agent_02", seed=11)
    b.reset(agent_id="agent_02", seed=11)

    first = action_sequence(a, observations)

    assert action_sequence(b, observations) == first
    a.reset(agent_id="agent_02", seed=11)
    assert action_sequence(a, observations) == first


# T-F06-04 등록표 ----------------------------------------------------------------


def test_registry_lists_policies() -> None:
    assert available_policies() == (
        "adaptive_fm",
        "frontier_greedy",
        "frontier_memory_greedy",
        "greedy",
        "llm",
        "memory_greedy",
        "planner",
        "planner_off",
        "random",
        "utility",
    )
    assert policy_param_names("random") == ()
    assert policy_param_names("greedy") == ("low_energy", "return_loot", "critical_energy")


def test_registered_id_is_the_instance_policy_id() -> None:
    """등록 id와 인스턴스의 `policy_id`가 같다. events·summary는 요청한 id를, manifest `lineup`은
    인스턴스의 `policy_id`를 쓰고 F10 검증이 둘을 비교한다(#43). 다르면 정상 기록이 검증에
    실패한다."""
    for policy_id in available_policies():
        assert make_policy(policy_id).policy_id == policy_id


def test_make_policy_builds_new_instances() -> None:
    random_policy = make_policy("random")
    greedy_policy = make_policy("greedy", {"low_energy": 25})

    assert isinstance(random_policy, RandomPolicy)
    assert isinstance(greedy_policy, GreedyPolicy)
    assert dict(greedy_policy.params) == {
        "low_energy": 25,
        "return_loot": 3,
        "critical_energy": 20,
    }
    assert make_policy("random") is not make_policy("random")
    assert make_policy("greedy", {}).params == GreedyPolicy().params


def test_unknown_policy_lists_available() -> None:
    with pytest.raises(PolicyConfigError, match="unknown_policy") as excinfo:
        make_policy("unknown_policy")

    assert ", ".join(available_policies()) in str(excinfo.value)
    assert isinstance(excinfo.value, ValueError)  # CLI(F07)가 종료 코드 2로 바꾼다


@pytest.mark.parametrize(
    ("policy_id", "params", "message"),
    [
        (
            "greedy",
            {"low_energ": 25},
            "'low_energ'.*허용: low_energy, return_loot, critical_energy",
        ),
        ("random", {"seed": 1}, "'seed'.*허용: 없음"),
        ("greedy", {"low_energy": "30"}, "low_energy는 int"),
        ("greedy", {"return_loot": True}, "return_loot는 int"),
        ("greedy", {"critical_energy": -1}, "critical_energy는 0 이상"),
        ("greedy", {"low_energy": 30.0}, "low_energy는 int"),
    ],
)
def test_bad_params_raise(policy_id: str, params: dict[str, object], message: str) -> None:
    with pytest.raises(PolicyConfigError, match=message):
        make_policy(policy_id, params)


@pytest.mark.parametrize("name", ["memory_greedy", "frontier_memory_greedy"])
def test_exit_memory_only_after_sighting_and_before_reset(name: str) -> None:
    policy = make_policy(name)
    rows = ["X........."]
    far = observe(me_at(5, 0, inventory=3), {P(6, 0): LOOT}, rows)
    policy.reset(agent_id="me", seed=13)
    assert policy.decide(far).action == Action.move(E)
    policy.decide(observe(me_at(2, 0), rows=rows))
    assert policy.decide(far).action == Action.move(W)
    blocked = observe(me_at(5, 0, inventory=3), {P(6, 0): LOOT}, rows, others=[P(4, 0)])
    assert policy.decide(blocked).action == Action.move(E)
    policy.reset(agent_id="me", seed=13)
    assert policy.decide(far).action == Action.move(E)


def test_frontier_forgets_exit_identity_and_avoids_occupied_path() -> None:
    policy = make_policy("frontier_greedy")
    policy.reset(agent_id="me", seed=13)
    rows = ["X........."]
    policy.decide(observe(me_at(2, 0), rows=rows))
    far = observe(me_at(5, 0, inventory=3), {P(6, 0): LOOT}, rows)
    assert policy.decide(far).action == Action.move(E)
    assert policy.decide(observe(me_at(5, 0), rows=rows)).action == Action.move(E)
    blocked = observe(me_at(5, 0), rows=rows, others=[P(6, 0)])
    assert policy.decide(blocked).action == Action.move(W)
    policy.reset(agent_id="me", seed=13)
    assert policy.decide(observe(me_at(5, 0), rows=rows)).action == Action.move(W)

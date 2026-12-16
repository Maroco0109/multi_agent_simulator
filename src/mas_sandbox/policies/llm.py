"""Budgeted local goal selection over the Planner's observed map."""

import json
import time
from collections.abc import Mapping
from typing import ClassVar

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import Position, ResourceType, TileType
from mas_sandbox.core.observation import Observation
from mas_sandbox.policies import ollama
from mas_sandbox.policies.base import MetadataValue, PolicyDecision
from mas_sandbox.policies.greedy import PASSABLE_TILES, GreedyPolicy, _direction_to
from mas_sandbox.policies.pathfinding import bfs_tree
from mas_sandbox.policies.planner import PlannerPolicy

PROMPT_VERSION = "rooms-v1"
INSTRUCTION = (
    'Choose one option. Return only JSON {"choice":"OPTION"}. '
    "Secure loot by exiting before energy runs out. Loot only scores after EXIT. "
    "Prefer collecting 3 loot before exit if safe. SUPPLY restores energy. "
    "FRONTIER explores unknown terrain. Distances are steps. "
)


def token(action: Action) -> str:
    return action.direction.name if action.direction else action.type.name


class LLMPolicy:
    policy_id: ClassVar[str] = "llm"
    version: ClassVar[str] = PROMPT_VERSION

    def __init__(
        self,
        *,
        model: str = "mock",
        mode: str = "goal",
        budget: int = 8,
        interval: int = 20,
        timeout: int = 30,
        fallback: str = "planner",
    ) -> None:
        if model not in ("mock", *ollama.MODELS):
            raise ValueError("unsupported local model")
        if mode not in ("tick", "interval", "goal", "event") or fallback not in (
            "planner",
            "wait",
            "greedy",
        ):
            raise ValueError("unknown LLM mode or fallback")
        for name, n, lo, hi in (
            ("budget", budget, 0, 200),
            ("interval", interval, 1, 200),
            ("timeout", timeout, 1, 120),
        ):
            if type(n) is not int or not lo <= n <= hi:
                raise ValueError(f"{name} must be in {lo}..{hi}")
        self.model, self.mode, self.fallback = model, mode, fallback
        self.budget, self.interval, self.timeout = budget, interval, timeout
        self.planner = PlannerPolicy()
        self.greedy = GreedyPolicy()
        self._clear()

    def _clear(self) -> None:
        self.calls = self.failures = self.budget_skips = self.input_tokens = self.output_tokens = 0
        self._goal: tuple[str, Position] | None = None
        self._event: tuple[bool, bool, bool] | None = None

    @property
    def params(self) -> Mapping[str, MetadataValue]:
        return dict(
            model=self.model,
            mode=self.mode,
            budget=self.budget,
            interval=self.interval,
            timeout=self.timeout,
            fallback=self.fallback,
        )

    def reset(self, *, agent_id: str, seed: int) -> None:
        self._clear()
        for policy in (self.planner, self.greedy):
            policy.reset(agent_id=agent_id, seed=seed)

    def _request(
        self, prompt: str, choices: tuple[str, ...], meta: dict[str, MetadataValue]
    ) -> str | None:
        if self.calls >= self.budget:
            self.budget_skips += 1
            meta["llm_error"] = "budget"
            return None
        started = time.perf_counter_ns()
        for attempt in range(2):
            self.calls += 1
            meta["llm_calls"] = attempt + 1
            try:
                if self.model == "mock":
                    answer, inputs, outputs = choices[0], 0, 0
                else:
                    answer, inputs, outputs = ollama.generate(
                        self.model, prompt, choices, self.timeout, 32
                    )
            except ollama.ModelError as error:
                self.failures += 1
                if error.retryable and not attempt and self.calls < self.budget:
                    continue
                meta["llm_error"] = error.code
                break
            finally:
                meta["llm_ns"] = 0 if self.model == "mock" else time.perf_counter_ns() - started
            self.input_tokens += inputs
            self.output_tokens += outputs
            meta.update(input_tokens=inputs, output_tokens=outputs)
            if answer not in choices:
                self.failures += 1
                meta["llm_error"] = "invalid_choice"
                break
            meta["llm_choice"] = answer
            return answer
        return None

    def decide(self, observation: Observation) -> PolicyDecision:
        plan = self.planner.decide(observation)
        meta: dict[str, MetadataValue] = {"llm_calls": 0, "llm_source": "planner"}
        if self.mode == "tick":
            actions = {token(a): a for a in observation.legal_actions}
            prompt = (
                INSTRUCTION
                + "Choose a legal action (N,E,S,W are moves). "
                + json.dumps(observation.to_dict(), separators=(",", ":"))
            )
            answer = self._request(prompt, tuple(actions), meta)
            if answer is not None:
                meta["llm_source"] = "model"
                return PolicyDecision(actions[answer], f"tick {answer}", meta)
        else:
            decision = self._navigate(observation, plan, meta)
            if decision is not None:
                return decision
        self._goal = None
        meta["llm_source"] = "fallback"
        if self.fallback == "greedy":
            plan = self.greedy.decide(observation)
        elif self.fallback == "wait":
            plan = PolicyDecision(Action.wait())
        return PolicyDecision(plan.action, f"{self.fallback} fallback {meta['llm_error']}", meta)

    def _navigate(
        self, obs: Observation, plan: PolicyDecision, meta: dict[str, MetadataValue]
    ) -> PolicyDecision | None:
        world = self.planner.world
        me = obs.self_state
        blocked = {a.position for a in obs.visible_agents}
        floor = {p for p, t in world.tiles.items() if t in PASSABLE_TILES} - blocked
        tree = bfs_tree(floor.__contains__, me.position)
        targets: dict[str, list[Position]] = {
            "EXIT": [p for p, t in world.tiles.items() if t is TileType.EXIT],
            "LOOT": [p for p, r in world.resources.items() if r is ResourceType.LOOT],
            "SUPPLY": [
                p
                for p, r in world.resources.items()
                if r is ResourceType.SUPPLY and me.energy < obs.max_energy()
            ],
        }
        if plan.metadata.get("goal_kind") == "FRONTIER":
            targets["FRONTIER"] = [
                Position(int(plan.metadata["goal_x"]), int(plan.metadata["goal_y"]))
            ]
        options = {k: p for k, ps in targets.items() if (p := tree.nearest(ps)) is not None}
        if self._goal:
            kind, p = self._goal
            if p not in targets.get(kind, []) or p not in tree.distance:
                self._goal = None
        event = ("EXIT" in options, me.energy <= 30, me.inventory >= 3)
        trigger = (
            self.mode == "goal"
            and not self._goal
            or self.mode == "interval"
            and (obs.tick - 1) % self.interval == 0
            or self.mode == "event"
            and event != self._event
        )
        self._event = event
        if trigger and len(options) > 1:
            context = dict(
                energy=me.energy,
                inventory=me.inventory,
                steps_left=obs.public_rules.max_ticks - obs.tick + 1,
                distances={k: tree.distance[p] for k, p in options.items()},
            )
            answer = self._request(INSTRUCTION + json.dumps(context), tuple(options), meta)
            if answer is None:
                return None
            self._goal = answer, options[answer]
            meta["llm_source"] = "model"
        elif self._goal:
            meta["llm_source"] = "retained"
        if not self._goal:
            return PolicyDecision(plan.action, plan.reason_summary, {**plan.metadata, **meta})
        kind, p = self._goal
        if p == me.position:
            action = Action.extract() if kind == "EXIT" else Action.collect()
            self._goal = None
        else:
            path = tree.path_to(p)
            assert path
            action = Action.move(_direction_to(me.position, path[1]))
        meta.update(goal_kind=kind, goal_x=p.x, goal_y=p.y)
        return PolicyDecision(action, f"{kind} ({p.x},{p.y})", meta)

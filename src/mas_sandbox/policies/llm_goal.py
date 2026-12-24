"""Event-driven goal choices for a single autonomous cooperation seat (LLM-02)."""

import math
from collections.abc import Callable
from dataclasses import dataclass, replace

from mas_sandbox.core.cooperation import PolicyInput
from mas_sandbox.core.models import Position, yx_key
from mas_sandbox.policies.cooperation import CooperationAgent
from mas_sandbox.policies.llm_prompt import GOALS, GoalPrompt, PromptTooLong, build_prompt

INTERVAL = 5
MAX_CHOICES = 3


@dataclass(frozen=True)
class Choice:
    label: int
    log_probability: float | None = None  # Mock decisions carry no invented probabilities.


type Selector = Callable[[GoalPrompt], Choice]


@dataclass(frozen=True)
class Opportunity:
    tick: int
    event: str
    labels: tuple[int, ...]
    prompt: GoalPrompt | None
    proposed: int | None
    log_probability: float | None
    fallback: str | None


class GoalAgent(CooperationAgent):
    """Only the goal hook changes. The B policy still executes each tick exactly once."""

    def __init__(
        self,
        seed: int,
        bid_ticks: int,
        lease_ticks: int,
        selector: Selector | None,
        count_tokens: Callable[[str], int] | None = None,
    ) -> None:
        super().__init__("AUTONOMOUS", seed, bid_ticks, lease_ticks)
        self.selector = selector
        self.count_tokens = count_tokens
        self.opportunities: list[Opportunity] = []
        self.held: tuple[int, Position | None] | None = None
        self._last_cargo: Position | None = None
        self._last_supply: Position | None = None
        self._paired = False

    def finish_tick(self, *, active: bool, paired: bool) -> None:
        """Only the controlled seat's own status crosses the policy boundary."""
        if paired or not active:
            self.held = None
        if paired:
            self._paired = True

    def _menu(self, view: PolicyInput) -> dict[int, Position | None]:
        # Ask the pure B target resolver for its freshest non-contradicted cargo report.
        _, cargo = super()._goal(replace(view, supplies=()), "LEAD")
        menu: dict[int, Position | None] = {0: None}
        if cargo is not None:
            menu[1] = menu[2] = cargo
        if view.supplies:
            origin = view.position
            menu[3] = min(
                view.supplies,
                key=lambda p: (abs(p.x - origin.x) + abs(p.y - origin.y), yx_key(p)),
            )
        return {k: p for k, p in menu.items() if GOALS[k] in view.choices}

    def _ask(self, view: PolicyInput, menu: dict[int, Position | None], event: str) -> None:
        prompt = None
        label = None
        logp = None
        error = None
        try:
            prompt = build_prompt(view, menu, event, self.count_tokens)
            if self.selector is not None:
                choice = self.selector(prompt)
                if isinstance(choice, Choice) and type(choice.label) is int:
                    label = choice.label
                if label not in menu:
                    error = "invalid_label"
                elif choice.log_probability is not None and (
                    type(choice.log_probability) not in (float, int)
                    or not math.isfinite(choice.log_probability)
                    or choice.log_probability > 0
                ):
                    error = "invalid_probability"
                else:
                    logp = choice.log_probability
                    self.held = (choice.label, menu[choice.label])
        except PromptTooLong:
            error = "prompt_too_long"
        except TimeoutError:
            error = "timeout"
        self.opportunities.append(
            Opportunity(view.tick, event, tuple(sorted(menu)), prompt, label, logp, error)
        )

    def _goal(self, view: PolicyInput, role: str | None) -> tuple[str, Position | None]:
        if view.partner:
            self.held = None
            self._paired = True
            return super()._goal(view, role)

        menu = self._menu(view)
        cargo = menu.get(1)
        supply = menu.get(3) if view.energy <= 25 else None
        if supply is None:
            self._last_supply = None
        elapsed = view.tick - self.opportunities[-1].tick if self.opportunities else INTERVAL
        # B forces exploration after three waits. A choice here could never be executed.
        if self.waited >= 3:
            self.held = None
            return super()._goal(view, role)
        if self.held:
            label, target = self.held
            if elapsed < INTERVAL and label in menu and menu[label] == target:
                return GOALS[label], target
            self.held = None

        if elapsed >= INTERVAL and len(self.opportunities) < MAX_CHOICES and len(menu) >= 2:
            event = None
            if self._paired:
                event = "released"
            elif cargo is not None and cargo != self._last_cargo:
                event = "cargo"
            elif supply is not None and supply != self._last_supply:
                event = "low_energy"
            if event:
                self._paired = False
                if cargo is not None:
                    self._last_cargo = cargo
                self._last_supply = supply
                self._ask(view, menu, event)
                if self.held is not None:
                    return GOALS[self.held[0]], self.held[1]
        return super()._goal(view, role)

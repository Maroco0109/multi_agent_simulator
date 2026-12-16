"""Offline tests of goal persistence, triggers and capped provider failures."""

from dataclasses import replace

import pytest

from mas_sandbox.core.actions import Action
from mas_sandbox.policies import ollama
from mas_sandbox.policies.llm import LLMPolicy
from tests.unit.test_policies import LOOT, E, P, me_at, observe


def scene(tick=1, energy=50, loot=True):
    obs = observe(me_at(2, 0, energy=energy), {P(4, 0): LOOT} if loot else {}, ["X....."])
    return replace(obs, tick=tick)


def policy(**kwargs):
    agent = LLMPolicy(model=ollama.MODELS[0], **kwargs)
    agent.reset(agent_id="me", seed=1)
    return agent


def test_goal_retention_invalidation_and_reset(monkeypatch):
    monkeypatch.setattr(ollama, "generate", lambda *_: ("LOOT", 12, 3))
    agent = policy()
    first = agent.decide(scene())
    assert first.action == Action.move(E)
    assert first.metadata["llm_choice"] == "LOOT"
    assert agent.decide(scene(2)).metadata["llm_source"] == "retained"
    assert agent.decide(scene(3, loot=False)).metadata["llm_source"] == "planner"
    assert (agent.calls, agent.input_tokens, agent.output_tokens) == (1, 12, 3)
    agent.reset(agent_id="me", seed=1)
    assert (agent.calls, agent.input_tokens, agent.output_tokens) == (0, 0, 0)
    assert agent.decide(scene()).metadata["llm_source"] == "model"


@pytest.mark.parametrize("mode", ["interval", "event"])
def test_trigger(monkeypatch, mode):
    monkeypatch.setattr(ollama, "generate", lambda *_: ("LOOT", 12, 3))
    agent = policy(mode=mode, interval=2)
    observations = [scene(), scene(2), scene(3, energy=30)]
    assert [agent.decide(obs).metadata["llm_calls"] for obs in observations] == [1, 0, 1]


@pytest.mark.parametrize("budget", [0, 1, 2])
def test_timeout_charges_retry_against_budget(monkeypatch, budget):
    def timeout(*args):
        raise ollama.ModelError("TIMEOUT")

    monkeypatch.setattr(ollama, "generate", timeout)
    agent = policy(mode="tick", budget=budget, fallback="wait")
    first = agent.decide(scene())
    assert first.action == Action.wait()
    assert first.metadata["llm_error"] == ("TIMEOUT" if budget else "budget")
    assert first.metadata["llm_calls"] == budget
    assert agent.decide(scene(2)).metadata["llm_error"] == "budget"
    assert agent.calls == agent.failures == budget


def test_illegal_tick_choice_never_submitted(monkeypatch):
    monkeypatch.setattr(ollama, "generate", lambda *_: ("N", 12, 3))
    agent = policy(mode="tick")
    decision = agent.decide(scene())
    assert decision.metadata["llm_source"] == "fallback"
    assert decision.action in scene().legal_actions
    assert agent.calls == agent.failures == 1


def test_tick_retry_success(monkeypatch):
    def retry(model, prompt, choices, timeout, tokens):
        assert "E" in choices and "N" not in choices
        if agent.calls == 1:
            raise ollama.ModelError("CONNECTION")
        return "E", 10, 2

    agent = policy(mode="tick")
    monkeypatch.setattr(ollama, "generate", retry)
    decision = agent.decide(scene())
    assert decision.action == Action.move(E)
    assert decision.metadata["llm_calls"] == 2
    assert agent.failures == 1

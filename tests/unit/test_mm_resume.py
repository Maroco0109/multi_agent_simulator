import json

import pytest

from mas_sandbox.rl.qlearning import QLearner


@pytest.fixture
def resume(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import mm_resume

    return mm_resume


def test_q_resumes_one_varied_episode_and_reloads(resume, tmp_path):
    path = tmp_path / "opaque-hash.json"
    QLearner(seed=11, version=4).save(path)
    first = resume._resume_q(path)
    second = resume._resume_q(path)
    assert first["episodes_before"] == 0 and first["episodes_after"] == 1
    assert second["episodes_before"] == 1 and second["episodes_after"] == 2
    assert second["reload_verified"] and second["training_ticks"] > 0
    assert QLearner.load(path).episodes == 2


def test_resume_preserves_sources_and_removes_temporary_copies(resume, monkeypatch, tmp_path):
    q_path, ppo_path = tmp_path / "a.json", tmp_path / "b.pt"
    q_path.write_bytes(b"q original")
    ppo_path.write_bytes(b"ppo original")
    copies = []

    def train_copy(path):
        assert path not in (q_path, ppo_path)
        copies.append(path)
        path.write_bytes(b"updated")
        return {"reload_verified": True}

    monkeypatch.setattr(resume, "_resume_q", train_copy)
    monkeypatch.setattr(resume, "_resume_ppo", train_copy)
    result = resume.verify_resume(q_path, ppo_path)
    assert result["sources_unchanged"]
    assert json.loads(json.dumps(result)) == result
    assert q_path.read_bytes() == b"q original"
    assert ppo_path.read_bytes() == b"ppo original"
    assert all(not path.exists() for path in copies)


def test_training_failure_keeps_sources_and_cleans_copy(resume, monkeypatch, tmp_path):
    q_path, ppo_path = tmp_path / "a.json", tmp_path / "b.pt"
    q_path.write_bytes(b"q original")
    ppo_path.write_bytes(b"ppo original")
    copies = []

    def fail(path):
        copies.append(path)
        path.write_bytes(b"partial")
        raise ValueError("training failed")

    monkeypatch.setattr(resume, "_resume_q", fail)
    with pytest.raises(ValueError, match="training failed"):
        resume.verify_resume(q_path, ppo_path)
    assert q_path.read_bytes() == b"q original"
    assert ppo_path.read_bytes() == b"ppo original"
    assert all(not path.exists() for path in copies)


def test_source_mutation_is_detected(resume, monkeypatch, tmp_path):
    q_path, ppo_path = tmp_path / "a.json", tmp_path / "b.pt"
    q_path.write_bytes(b"q original")
    ppo_path.write_bytes(b"ppo original")

    def mutate_source(path):
        q_path.write_bytes(b"unexpected external change")
        return {}

    monkeypatch.setattr(resume, "_resume_q", mutate_source)
    monkeypatch.setattr(resume, "_resume_ppo", lambda path: {})
    with pytest.raises(ValueError, match="Source checkpoint changed"):
        resume.verify_resume(q_path, ppo_path)

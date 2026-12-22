import json

import pytest


@pytest.fixture
def si(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import si_session

    def fake(genes, cases):
        assert cases in (si_session.si_maps.training(11), si_session.si_maps.GATE)
        row = dict.fromkeys(si_session.FAILURES, 0)
        row.update(games=1, agents=3, unseen=1, empty=1, score=genes[0], escaped=2)
        return {"": row}, [row]

    monkeypatch.setattr(si_session, "measure", fake)
    return si_session


def test_terrain_guard_and_global_promotion(si):
    def totals(a, b, escaped=2):
        return {
            k: dict(score=v, escaped=escaped, games=2)
            for k, v in zip(("a", "b"), (a, b), strict=True)
        }

    parent = totals(80, 80)
    for child, expected in [
        (totals(60, 110), "accept"),
        (totals(59, 110), "terrain_drop"),
        (totals(80, 80), "tie"),
        (totals(79, 80), "lower_score"),
        (totals(100, 100, 1), "fewer_escapes"),
    ]:
        assert si.gate(parent, child)[0] == expected


def test_resume_pending_and_completed_without_duplicate_calls(si, tmp_path):
    identity = si.contract(11, "test", "fixture", {"recall": 3})
    calls = []

    def respond(step, prompt, menu, rng):
        calls.append((step, rng))
        data = json.loads(prompt)
        assert set(data) == {"parameters", "summary", "diagnosis", "examples", "menu"}
        assert data["diagnosis"]["primary"] == "unseen"
        assert [e["step"] for e in data["examples"]] == list(range(max(step - 3, 1), step))
        if step == 1:
            return {"choice": "refuel_earlier"}
        assert "save_supply_for_later" not in menu
        if step == 2:
            return {"choice": "bank_loot_sooner"}
        assert "bank_loot_sooner" not in menu
        return {"choice": "invalid"}

    for folder in ("full", "resume"):
        out = tmp_path / folder
        run = si.Session(out, identity)
        for _ in range(5):
            assert run.prepare(respond)
            if folder == "resume":
                run = si.Session(out, identity, resume=True)
                assert run.prepare(respond)
            run.finish()
            if folder == "resume":
                run = si.Session(out, identity, resume=True)
        assert not run.prepare(respond)
        assert run.state()["version"] == 1
        assert [r["decision"] for r in run.history] == ["accept", "tie", "error", "error", "error"]
        run.export()
    assert len(calls) == 10 and calls[:5] == calls[5:]
    for path in (tmp_path / "full").iterdir():
        assert path.read_bytes() == (tmp_path / "resume" / path.name).read_bytes()


def test_resume_checks_inputs_and_tamper(si, tmp_path):
    identity = si.contract(11, "test", "fixture", {})
    out = tmp_path / "resume"
    run = si.Session(out, identity)
    run.prepare(lambda *_: {"choice": "refuel_earlier"})
    for field in ("seed", "arm", "model_id", "panel", "settings"):
        with pytest.raises(ValueError, match="mismatch"):
            si.Session(out, {**identity, field: "changed"}, resume=True)
    saved = json.loads(run.path.read_text())
    saved["data"]["pending"]["candidate"][0] = 999
    run.path.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="integrity"):
        si.Session(out, identity, resume=True)


def test_failed_write_preserves_checkpoint(si, tmp_path, monkeypatch):
    run = si.Session(tmp_path / "atomic", si.contract(11, "test", "fixture", {}))
    original = run.path.read_bytes()

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(si.os, "replace", fail)
    with pytest.raises(OSError):
        run.prepare(lambda *_: {"error": "TIMEOUT"})
    assert run.path.read_bytes() == original
    assert list(run.out.iterdir()) == [run.path]


def test_failed_decision_save_can_retry_without_new_proposal(si, tmp_path, monkeypatch):
    identity = si.contract(11, "test", "fixture", {"recall": 3})
    run = si.Session(tmp_path / "session", identity)
    assert run.prepare(lambda *_: {"choice": "refuel_earlier"})
    pending = run.pending
    saved = run.path.read_bytes()

    def failed_write(*args):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(si, "atomic_write", failed_write)
        with pytest.raises(OSError, match="disk full"):
            run.finish()
    assert run.path.read_bytes() == saved
    assert run.history == []
    assert run.pending == pending
    assert run.prepare(lambda *_: pytest.fail("duplicate proposal"))
    run.finish()
    restored = si.Session(run.out, identity, resume=True)
    assert restored.pending is None
    assert restored.state() == run.state()
    assert len(restored.history) == 1


def test_retry_failed_response_write_persists_before_decision(si, tmp_path, monkeypatch):
    identity = si.contract(11, "test", "fixture", {})
    run = si.Session(tmp_path / "session", identity)

    def failed_write(*args):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(si, "atomic_write", failed_write)
        with pytest.raises(OSError, match="disk full"):
            run.prepare(lambda *_: {"choice": "refuel_earlier"})
        with pytest.raises(OSError, match="disk full"):
            run.prepare(lambda *_: pytest.fail("duplicate proposal"))
    assert run.prepare(lambda *_: pytest.fail("duplicate proposal"))
    restored = si.Session(run.out, identity, resume=True)
    assert restored.pending["response"] == {"choice": "refuel_earlier"}
    assert restored.history == []

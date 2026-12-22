import json

import pytest


@pytest.fixture
def mm(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import mm_baseline

    return mm_baseline


def test_inventory_digest_config_and_missing(mm, tmp_path):
    path = tmp_path / "checkpoint.json"
    data = dict(
        identity=dict(arm="F", seed=11, model_id="test"),
        history=[],
        state=dict(active=[30, 3, 20, 0, 0], version=0),
    )
    digest = mm.sha256_hex(mm.canonical_json(data))
    expected = dict(arm="F", train_seed=11, genes=data["state"]["active"], checkpoint=digest)
    assert mm.session_record(path, expected)["status"] == "missing"
    path.write_text(json.dumps(dict(data=data, digest=digest)))
    assert mm.session_record(path, expected)["status"] == "verified"
    assert mm.session_record(path, dict(expected, train_seed=22))["status"] == "config_mismatch"
    data["identity"]["model_id"] = "other"
    path.write_text(json.dumps(dict(data=data, digest=mm.sha256_hex(mm.canonical_json(data)))))
    assert mm.session_record(path, expected)["status"] == "hash_mismatch"
    path.write_text("{")
    assert mm.session_record(path, expected)["status"] == "invalid"


def test_timing_replays_without_model_or_simulation(mm, tmp_path):
    from si_session import FAILURES

    def evaluator(genes, cases):
        row = dict.fromkeys(FAILURES, 0)
        row.update(agents=150, games=30, escaped=50, score=genes[0])
        return {"": row}, []

    identity = dict(arm="F", seed=11, settings=dict(recall=3, retrieval="adaptive"))
    session = mm.Session(tmp_path / "original", identity, evaluator=evaluator)
    for choice in ("refuel_earlier", "escape_before_exhaustion"):
        assert session.prepare(lambda *_, choice=choice: {"choice": choice})
        session.finish()
    old = session.path.read_bytes()
    data = json.loads(old)["data"]
    init, rows = mm.replay(data, tmp_path / "copy")
    assert len(rows) == 2 and init["initial_bytes"] > 0
    assert rows[-1]["decision_bytes"] == len(old)
    assert session.path.read_bytes() == (tmp_path / "copy" / "checkpoint.json").read_bytes() == old
    assert all(r["resume_ns"] > 0 and r["response_ns"] > 0 for r in rows)
    data["history"][1]["prompt"] = "different"
    with pytest.raises(ValueError, match="mismatch"):
        mm.replay(data, tmp_path / "changed")


def test_no_overwrite(mm, tmp_path, monkeypatch):
    monkeypatch.setattr(mm, "resources", lambda: dict(free_mib=30000, swap_mib=0, pressure=1))
    with pytest.raises(FileExistsError):
        mm.main(tmp_path)


def test_latency_nearest_rank(mm):
    samples = [
        dict.fromkeys([m + "_ns" for m in (*mm.METHODS, "response", "decision", "resume")], i)
        for i in range(20, 0, -1)
    ]
    assert mm.latency(samples)["resume"] == {"median_ns": 10.5, "p95_ns": 19}

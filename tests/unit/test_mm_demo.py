import json

import pytest


def test_offline_demo(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import mm_demo

    result = mm_demo.demo(tmp_path)
    mm_demo.equal(result, json.loads(mm_demo.REPORT.read_text()))
    assert result["proposal_steps"] == [1, 2, 3, 4]
    assert result["retrieval"]["example"]["step"] == 2
    assert result["activation_history"] == [0, 2, 1]
    assert str(tmp_path) not in json.dumps(result)


def test_demo_rejects_missing_migration(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import mm_demo

    monkeypatch.setattr(mm_demo, "import_session", lambda *_: None)
    with pytest.raises(ValueError, match="comparison mismatch"):
        mm_demo.demo(tmp_path)

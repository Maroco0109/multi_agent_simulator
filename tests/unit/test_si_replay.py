import pytest


@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import si_replay

    return si_replay


def test_select_matched_extremes_and_reject_duplicates(module):
    rows = [
        dict(arm=a, train_seed="" if a == "FM" else "11", suffix="", seed=s, score=v)
        for s, scores in [(1, (100, 120)), (2, (100, 80)), (3, (100, 110))]
        for a, v in zip(("FM", "F"), scores, strict=True)
    ]
    pairs = module.select(rows)
    assert pairs["success"][0]["seed"] == 1
    assert pairs["failure"][0]["seed"] == 2
    with pytest.raises(ValueError, match="Duplicate"):
        module.select(rows + [rows[0]])
    with pytest.raises(ValueError, match="Missing"):
        module.select(rows[:-1])
    with pytest.raises(ValueError, match="Both"):
        module.select(rows[:2])

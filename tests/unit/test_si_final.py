import csv
import json

import pytest


@pytest.fixture
def final(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import si_final

    return si_final


def test_published_panel_and_bootstrap(final):
    docs = final.DOCS
    frozen = json.loads((docs / "25-frozen.json").read_text())
    assert len(frozen["strategies"]) == 19
    assert frozen["cases"] == [list(c) for c in final.si_maps.FINAL]
    rows = final.load_games(docs / "25-games.csv", frozen)
    assert len(rows) == 1140
    with (docs / "25-paired.csv").open() as f:
        assert list(csv.DictReader(f)) == [
            {k: str(v) for k, v in r.items()} for r in final.comparisons(rows)
        ]
    with (docs / "25-metrics.csv").open() as f:
        assert list(csv.DictReader(f)) == [
            {k: str(v) for k, v in r.items()} for r in final.metrics(rows)
        ]


def test_alignment_and_escape_guard(final, monkeypatch):
    monkeypatch.setattr(final.si_maps, "FINAL", (("", 1),))
    monkeypatch.setattr(final, "PAIRS", (("F", "E"),))
    rows = [dict(arm="FM", train_seed=None, suffix="", seed=1, score=10, escaped=2)]
    for arm in "ABCDEF":
        for seed in (11, 22, 33):
            rows.append(
                dict(
                    arm=arm,
                    train_seed=seed,
                    suffix="",
                    seed=1,
                    score=40 if arm == "F" and seed == 11 else 10,
                    escaped=1 if arm == "F" else 2,
                )
            )
    assert final.aligned(rows)["FM"][0] == {"score": 30, "escaped": 6}
    (pair,) = final.comparisons(rows[::-1])
    assert pair["delta"] == 10 and pair["low"] == 10
    assert not pair["supports_adaptation"]
    with pytest.raises(ValueError, match="Missing"):
        final.aligned(rows[:-1])
    with pytest.raises(ValueError, match="Duplicate"):
        final.aligned(rows + [rows[0]])
    with pytest.raises(ValueError, match="Unexpected"):
        final.aligned(rows + [dict(rows[0], seed=2)])


def test_freeze_precedes_play_and_no_overwrite(final, tmp_path, monkeypatch):
    out = tmp_path / "run"
    frozen = {"strategies": []}
    monkeypatch.setattr(final, "freeze", lambda _: (frozen, []))

    def play(snapshot):
        assert json.loads((out / "frozen.json").read_text()) == snapshot == frozen
        raise RuntimeError("stop")

    monkeypatch.setattr(final, "play", play)
    with pytest.raises(RuntimeError, match="stop"):
        final.run(out)
    with pytest.raises(FileExistsError):
        final.run(out)

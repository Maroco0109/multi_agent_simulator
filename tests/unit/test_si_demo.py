import copy
import json

import pytest


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import si_demo

    return si_demo


def test_published_data_reconstructs_and_preserves_rejections(demo):
    data = demo.build()
    assert len(data["rounds"]) == 180
    assert demo.render(data) == demo.OUTPUT.read_text()
    rounds = [r for r in data["rounds"] if (r["arm"], r["seed"]) == ("F", 11)]
    assert rounds[0]["active"] == [35, 3, 20, 0, 0]
    assert rounds[1]["parent"] == rounds[1]["active"]
    assert rounds[1]["candidate"] != rounds[1]["active"]
    assert rounds[-1]["active"] == [35, 3, 30, 0, 0]
    # A version preview can select an earlier accepted vector without altering the result.
    preview = next(r["active"][:] for r in rounds if r["version"] == 1)
    preview[0] = 0
    assert rounds[0]["active"][0] == 35
    assert rounds[-1]["active"][0] == 35


def test_modified_version_and_frozen_strategy_rejected(demo):
    records = []
    for number, arms in demo.SOURCES:
        records.extend(
            r for r in demo.read_csv(demo.DOCS / f"{number}-rounds.csv") if r["arm"] in arms
        )
    frozen = json.loads((demo.DOCS / "25-frozen.json").read_text())
    changed = copy.deepcopy(records)
    changed[0]["version"] = "99"
    with pytest.raises(ValueError, match="version"):
        demo.reconstruct(changed, frozen)
    frozen["strategies"][1]["genes"][0] = 10
    with pytest.raises(ValueError, match="frozen"):
        demo.reconstruct(records, frozen)

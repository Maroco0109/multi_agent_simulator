"""Compact S-only retrieval, independent of MLX and actual sealed split files."""

import sqlite3
from dataclasses import replace

import pytest

from mas_sandbox.core.cooperation import PolicyInput, ReceivedMessage
from mas_sandbox.core.models import Position
from mas_sandbox.core.observation import AgentView


@pytest.fixture
def retrieval(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_retrieval

    return llm_retrieval


@pytest.fixture
def view():
    return PolicyInput(
        tick=5,
        agent_id="A",
        position=Position(8, 9),
        energy=20,
        tiles=(),
        peers=(AgentView("B", Position(8, 10)),),
        supplies=(Position(7, 9),),
        cargo=None,
        partner=None,
        memory=(),
        inbox=(ReceivedMessage("C", 77, "DISCOVERY", 1, 2, 3, 9, Position(10, 9)),),
        role_rule="AUTONOMOUS",
        assignment=None,
        messages_left=10,
        choices=("EXPLORE", "SUPPLY"),
    )


@pytest.fixture
def sample(retrieval, view):
    panel = {}
    rows = []
    for i in range(1, 4):
        episode_id = f"L6-S{i:03d}"
        panel[episode_id] = dict(
            episode_id=episode_id, layout_hash=f"hash-{i}", seat="A", departure=None
        )
        rows.append(
            dict(
                sample_id=f"{episode_id}-5",
                episode_id=episode_id,
                layout_hash=f"hash-{i}",
                seat="A",
                features=retrieval.features(view, "low_energy", (0, 3)),
                label=3 if i == 1 else 0,
            )
        )
    return panel, rows


def test_features_invariant_under_translation_and_id_changes(retrieval, view):
    renamed = replace(
        view,
        agent_id="C",
        position=Position(18, 19),
        peers=(AgentView("A", Position(18, 20)),),
        supplies=(Position(17, 19),),
        inbox=(replace(view.inbox[0], sender="B", sequence=123, target=Position(20, 19)),),
    )
    query = retrieval.features(view, "low_energy", (0, 3))
    assert query == retrieval.features(renamed, "low_energy", (3, 0))
    assert query["peer_distance"] == 1
    assert query["cargo_distance"] == 4
    assert query["cargo_report"] == 1
    assert query["energy"] == 2


def test_nearest_same_event_mask_and_deterministic_ties(retrieval, tmp_path, sample):
    panel, rows = sample
    query = rows[0]["features"]
    rows[2]["features"] = {**query, "energy": 10}
    path = tmp_path / "cases.sqlite3"
    digest = retrieval.build_index(path, list(reversed(rows)), panel)
    with retrieval.Index(path, panel, digest) as index:
        assert index.cases() == rows
        plan = index.db.execute(
            "EXPLAIN QUERY PLAN " + retrieval.MATCH_QUERY, ("low_energy", "[0,3]", "outside")
        ).fetchall()
        assert any("cases_event_mask" in row["detail"] for row in plan)
        assert index.lookup(query, exclude_layout="outside") == {"features": query, "label": 3}
        assert index.lookup(query, exclude_layout="hash-1") == {"features": query, "label": 0}
        assert index.lookup({**query, "event": "released"}, exclude_layout="outside") is None
        assert index.lookup({**query, "labels": [0, 1, 2]}, exclude_layout="outside") is None
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            index.db.execute("DELETE FROM cases")
    assert digest == retrieval.sha256(path)
    with pytest.raises(FileExistsError):
        retrieval.build_index(path, rows, panel)


@pytest.mark.parametrize(
    "failure", ["episode", "seat", "layout", "mask", "outcome", "duplicate", "feature"]
)
def test_build_rejects_unapproved_or_corrupt_cases(retrieval, tmp_path, sample, failure):
    panel, rows = sample
    row = rows[0]
    if failure == "episode":
        row["episode_id"] = "L6-V001"
    elif failure == "seat":
        row["seat"] = "B"
    elif failure == "layout":
        row["layout_hash"] = "unexpected"
    elif failure == "mask":
        row["label"] = 2
    elif failure == "outcome":
        row["outcome"] = "delivered"
    elif failure == "duplicate":
        rows.append(dict(row))
    elif failure == "feature":
        row["features"]["seed"] = 123
    path = tmp_path / "cases.sqlite3"
    with pytest.raises(ValueError):
        retrieval.build_index(path, rows, panel)
    assert not path.exists()


@pytest.mark.parametrize("episode", ["L6-P001", "L6-R001", "L6-V001", "L6-T001", "CO08-public"])
def test_rejects_non_s_panel_even_when_matching_row(retrieval, tmp_path, sample, episode):
    _, rows = sample
    row = {**rows[0], "episode_id": episode}
    panel = {
        episode: dict(episode_id=episode, layout_hash=row["layout_hash"], seat="A", departure=None)
    }
    with pytest.raises(ValueError, match="only S"):
        retrieval.build_index(tmp_path / "cases.sqlite3", [row], panel)


def test_snapshot_validates_checksum_and_actual_rows(retrieval, tmp_path, sample):
    panel, rows = sample
    path = tmp_path / "cases.sqlite3"
    digest = retrieval.build_index(path, rows, panel)
    with sqlite3.connect(path) as db:
        db.execute(
            "UPDATE cases SET episode_id='L6-T001' WHERE sample_id=?", (rows[0]["sample_id"],)
        )
    with pytest.raises(ValueError, match="checksum"):
        with retrieval.Index(path, panel, digest):
            pytest.fail("tampered snapshot admitted")
    with pytest.raises(ValueError, match="outside S"):
        with retrieval.Index(path, panel, retrieval.sha256(path)):
            pytest.fail("non-S row admitted")

"""LLM-01: use synthetic roots only. Never read the private final panel in CI."""

import json
from collections import Counter
from dataclasses import replace

import pytest

from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import generate_world


@pytest.fixture
def splits(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_splits

    return llm_splits


@pytest.fixture
def small(splits, tmp_path, monkeypatch):
    monkeypatch.setattr(splits, "BASE", tmp_path)
    monkeypatch.setattr(splits, "PUBLIC", tmp_path / "public.json")
    monkeypatch.setattr(splits, "COUNTS", dict.fromkeys("PSRVT", 1))
    monkeypatch.setattr(splits, "verify_previous", lambda: (CooperationConfig(), ()))
    monkeypatch.setattr(splits, "previous_identities", lambda *a: (set(), set(), set()))
    monkeypatch.setattr(splits, "snapshot", lambda path: {})
    monkeypatch.setattr(splits, "guard", lambda *args: None)
    monkeypatch.setattr(splits, "provenance", lambda: {})
    splits.main("test")
    run = tmp_path / "test"
    splits.PUBLIC.write_bytes((run / "commitment.json").read_bytes())
    return run


def test_balanced_assignment_and_no_shared_identity(splits):
    roots = {k: i for i, k in enumerate(splits.COUNTS)}
    panels = splits.generate(CooperationConfig(), roots, (set(), set(), set()))
    assert {k: len(rows) for k, rows in panels.items()} == dict(P=24, S=120, R=96, V=24, T=120)
    for field in ("episode_id", "seed", "layout_hash"):
        assert len({r[field] for rows in panels.values() for r in rows}) == 384
    for name, rows in panels.items():
        assert all(r["episode_id"] == f"L6-{name}{i:03}" for i, r in enumerate(rows, 1))
        assert Counter((r["terrain"], r["seat"]) for r in rows) == {
            (t, s): len(rows) // 12 for t in splits.TERRAINS for s in "ABC"
        }
    assert Counter((r["terrain"], r["seat"], r["departure"]) for r in panels["T"]) == {
        (t, s, d): 5 for t in splits.TERRAINS for s in "ABC" for d in "ABC" if d != s
    }


def test_conflicts_checked_before_and_after_world_creation(splits, monkeypatch):
    monkeypatch.setattr(splits, "COUNTS", {"S": 1})
    config = CooperationConfig()
    roots = {"S": 123}
    first = splits.generate(config, roots, (set(), set(), set()))["S"][0]

    def checked(cfg, seed, terrain):
        assert seed != first["seed"]
        return generate_world(cfg, seed, terrain)

    monkeypatch.setattr(splits, "generate_world", checked)
    old = ({first["seed"]}, set(), set())
    second = splits.generate(config, roots, old)["S"][0]
    assert second["attempt"] == 1
    old[1].add(second["layout_hash"])
    assert splits.generate(config, roots, old)["S"][0]["attempt"] == 2
    old[2].add("L6-S001")
    with pytest.raises(ValueError, match="ID collision"):
        splits.generate(config, roots, old)


def test_rebuild_and_reject_changes(splits, small):
    splits.main("test", check=True)
    with pytest.raises(FileExistsError):
        splits.main("test")
    path = small / "sealed/T.json"
    path.write_text("[]")
    with pytest.raises(ValueError, match="T layout mismatch"):
        splits.main("test", check=True)
    assert path.read_text() == "[]"


def test_authorize_only_one_panel(splits, small):
    public = json.loads(splits.PUBLIC.read_text())
    assert set(public) == {"schema", "panels", "freeze_sha256", "handoff_sha256"}
    assert all(set(x) == {"count", "sha256"} for x in public["panels"].values())
    (small / "sealed").rename(small / "offline")
    for purpose in ["T", "evaluation", "unknown"]:
        with pytest.raises(ValueError, match="purpose"):
            splits.load_panel(small, purpose)
    panel = splits.load_panel(small, "sft")
    assert panel == splits.load_panel(small, "retrieval")
    row = panel["L6-S001"]
    spec, state = generate_world(CooperationConfig(), row["seed"], row["terrain"])
    splits.require_member(panel, row, spec, state)
    with pytest.raises(TypeError):
        row["seed"] = 1
    for change in [
        dict(seed=42),
        dict(episode_id="renamed"),
        dict(seat="B"),
        dict(layout_hash="changed"),
    ]:
        with pytest.raises(ValueError, match="outside"):
            splits.require_member(panel, dict(row, **change), spec, state)
    for actual, initial in [(replace(spec, seed=42), state), (spec, replace(state, supplies=()))]:
        with pytest.raises(ValueError, match="outside"):
            splits.require_member(panel, row, actual, initial)
    with pytest.raises(ValueError, match="outside"):
        splits.require_member(splits.load_panel(small, "rl"), row, spec, state)
    (small / "panels/S.json").write_bytes((small / "offline/T.json").read_bytes())
    with pytest.raises(ValueError, match="unapproved"):
        splits.load_panel(small, "sft")


def test_published_commitment_has_no_layout_data(splits):
    manifest = json.loads(splits.PUBLIC.read_text())
    assert set(manifest) == {"schema", "panels", "freeze_sha256", "handoff_sha256"}
    assert manifest["schema"] == "llm01.split.v1"
    assert manifest["freeze_sha256"] == splits.checksum(splits.FREEZE)
    assert manifest["handoff_sha256"] == splits.checksum(splits.handoff.PUBLIC)
    assert {k: v["count"] for k, v in manifest["panels"].items()} == splits.COUNTS
    for item in manifest["panels"].values():
        assert set(item) == {"count", "sha256"}
        assert len(bytes.fromhex(item["sha256"])) == 32


def test_reject_incomplete_or_linked_run(splits, small):
    path = small / "panels/P.json"
    path.rename(small / "copy")
    path.symlink_to(small / "copy")
    with pytest.raises(ValueError, match="linked"):
        splits.load_panel(small, "pilot")
    (small / "run.json").unlink()
    with pytest.raises(ValueError, match="incomplete"):
        splits.load_panel(small, "sft")
    with pytest.raises(ValueError, match="invalid run ID"):
        splits.main("../escape")

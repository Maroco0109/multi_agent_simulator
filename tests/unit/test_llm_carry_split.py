"""New development identities and allowlist verification with synthetic roots."""

import json
from collections import Counter

import pytest

from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import generate_world


@pytest.fixture
def carry(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_carry_split

    return llm_carry_split


def test_new_panel_balanced_and_excludes_identity_collisions(carry, monkeypatch):
    config = CooperationConfig()
    root = 123
    first = carry.generate(config, root, (set(), set(), set()))[0]

    def checked(cfg, seed, terrain):
        assert seed != first["seed"]
        return generate_world(cfg, seed, terrain)

    monkeypatch.setattr(carry, "generate_world", checked)
    previous = ({first["seed"]}, set(), set())
    second = carry.generate(config, root, previous)[0]
    assert second["attempt"] == 1
    previous[1].add(second["layout_hash"])
    rows = carry.generate(config, root, previous)
    assert rows[0]["attempt"] == 2
    assert Counter((r["terrain"], r["seat"]) for r in rows) == {
        (t, s): 2 for t in carry.TERRAINS for s in "ABC"
    }
    for field, expected in zip(("seed", "layout_hash", "episode_id"), previous, strict=True):
        assert not expected.intersection(r[field] for r in rows)
        assert len({r[field] for r in rows}) == 24
    previous[2].add("L6-D001")
    with pytest.raises(ValueError, match="ID collision"):
        carry.generate(config, root, previous)


@pytest.fixture
def built(carry, tmp_path, monkeypatch):
    original = carry.original
    monkeypatch.setattr(original, "BASE", tmp_path)
    monkeypatch.setattr(original, "PUBLIC", tmp_path / "original.json")
    monkeypatch.setattr(original, "COUNTS", dict.fromkeys("PSRVT", 1))
    monkeypatch.setattr(original, "verify_previous", lambda: (CooperationConfig(), ()))
    monkeypatch.setattr(original, "previous_identities", lambda *args: (set(), set(), set()))
    monkeypatch.setattr(original, "provenance", lambda: {})
    monkeypatch.setattr(carry, "RUN", tmp_path / "new")
    monkeypatch.setattr(carry, "PUBLIC", tmp_path / "public.json")
    monkeypatch.setattr(carry, "snapshot", lambda path: {})
    monkeypatch.setattr(carry, "guard", lambda *args: None)

    roots = {s: i for i, s in enumerate(original.COUNTS)}
    sealed = tmp_path / "llm01-v1" / "sealed"
    sealed.mkdir(parents=True)
    original.save(sealed / "roots.json", roots)
    panels = original.generate(CooperationConfig(), roots, (set(), set(), set()))
    original.save(original.PUBLIC, original.commitment(panels))
    # Deliberately make no original panel files, including sealed T.json.
    carry.main()
    carry.PUBLIC.write_bytes((carry.RUN / "commitment.json").read_bytes())
    return panels


def test_reconstitution_and_d_only_loader(carry, built, monkeypatch):
    carry.main(check=True)
    rows = carry.load_panel()
    for field in ("seed", "layout_hash", "episode_id"):
        assert {r[field] for r in rows.values()}.isdisjoint(
            r[field] for panel in built.values() for r in panel
        )
    monkeypatch.setattr(carry, "_exclusions", lambda *a: pytest.fail("opened prior identities"))
    assert rows == carry.load_panel()
    with pytest.raises(TypeError):
        rows["L6-D001"]["seed"] = 1
    assert set(json.loads(carry.PUBLIC.read_text())["panels"]) == {"D"}


def test_tamper_rejected(carry, built):
    rows = json.loads((carry.RUN / "D.json").read_text())
    rows[0]["seed"] += 1
    (carry.RUN / "D.json").write_text(json.dumps(rows))
    with pytest.raises(ValueError, match="unapproved D"):
        carry.load_panel()
    with pytest.raises(FileExistsError):
        carry.main()
    (carry.RUN / "run.json").unlink()
    with pytest.raises(ValueError, match="missing"):
        carry.load_panel()


def test_old_commitment_mismatch(carry, built):
    carry.original.PUBLIC.write_text("{}")
    with pytest.raises(ValueError, match="LLM-01 commitment mismatch"):
        carry.main(check=True)

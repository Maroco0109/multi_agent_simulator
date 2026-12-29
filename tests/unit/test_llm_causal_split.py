"""Generate and verify a disjoint F panel with temporary fixtures and no model."""

from collections import Counter

import pytest

from mas_sandbox.scenarios.cooperation import CooperationConfig


@pytest.fixture
def split(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_causal_split

    return llm_causal_split


@pytest.fixture
def inputs(split, tmp_path, monkeypatch):
    config = CooperationConfig()
    original, debias = split.original, split.debias
    previous = ({13}, {"prior-layout"}, {"prior-episode"})
    e_rows = debias.generate(config, 17, previous)
    monkeypatch.setattr(debias, "load_panel", lambda: {row["episode_id"]: row for row in e_rows})
    monkeypatch.setattr(debias, "exclusions", lambda *args: previous)
    monkeypatch.setattr(original, "verify_previous", lambda: (config, ()))
    monkeypatch.setattr(original, "provenance", lambda: {})
    monkeypatch.setattr(split, "RUN", tmp_path / "f")
    monkeypatch.setattr(split, "PUBLIC", tmp_path / "f-public.json")
    monkeypatch.setattr(split, "snapshot", lambda path: {})
    monkeypatch.setattr(split, "guard", lambda *args: None)
    monkeypatch.setattr(split.secrets, "randbelow", lambda _: 17)
    for module, name in ((original, "PUBLIC"), (debias, "PUBLIC"), (debias.carry, "PUBLIC")):
        path = tmp_path / (module.__name__ + ".json")
        original.save(path, {"fixture": module.__name__})
        monkeypatch.setattr(module, name, path)
    return config, previous, e_rows


def approve(split):
    split.main()
    assert not split.PUBLIC.exists()
    split.PUBLIC.write_bytes((split.RUN / "commitment.json").read_bytes())


def test_f_split_regenerates_and_avoids_previous_identities(split, inputs):
    _, previous, e_rows = inputs
    approve(split)
    split.main(check=True)
    rows = list(split.load_panel().values())
    assert [r["episode_id"] for r in rows] == [f"L6-F{i:03}" for i in range(1, 25)]
    assert Counter((r["terrain"], r["seat"]) for r in rows) == {
        (terrain, seat): 2 for terrain in split.TERRAINS for seat in "ABC"
    }
    for field, earlier in zip(split.IDENTITIES, previous, strict=True):
        values = {row[field] for row in rows}
        assert len(values) == 24
        assert values.isdisjoint(earlier | {r[field] for r in e_rows})
    assert split.read(split.RUN / "run.json")["input_sha256"]


def test_f_uses_public_commitment_without_accessing_previous_private_rows(
    split, inputs, monkeypatch
):
    approve(split)
    monkeypatch.setattr(split.debias, "load_panel", lambda: pytest.fail("F loader opened E rows"))
    assert len(split.load_panel()) == 24
    with pytest.raises(TypeError):
        split.load_panel()["L6-F001"]["seed"] = 0
    split.debias.PUBLIC.write_text("{}")
    with pytest.raises(ValueError, match="unapproved F"):
        split.load_panel()


def test_f_rejects_existing_local_panel_and_public_approval(split, inputs):
    split.main()
    with pytest.raises(FileExistsError):
        split.main()
    split.PUBLIC.write_text("{}")
    split.RUN = split.RUN.with_name("another")
    with pytest.raises(FileExistsError):
        split.main()
    assert not split.RUN.exists()


def test_f_replay_rejects_changed_data(split, inputs):
    approve(split)
    rows = [dict(row) for row in split.load_panel().values()]
    rows[0]["seed"] += 1
    path = split.RUN / "F.json"
    path.unlink()
    split.original.save(path, rows)
    with pytest.raises(ValueError, match="unapproved F"):
        split.main(check=True)


def test_f_generation_retries_collisions(split, inputs):
    config, _, _ = inputs
    previous = (set(), set(), set())
    first = split.generate(config, 17, previous)[0]
    previous[0].add(first["seed"])
    second = split.generate(config, 17, previous)[0]
    assert second["attempt"] == 1
    previous[1].add(second["layout_hash"])
    third = split.generate(config, 17, previous)[0]
    assert third["attempt"] >= 2
    previous[2].add(first["episode_id"])
    with pytest.raises(ValueError, match="ID collision"):
        split.generate(config, 17, previous)


def test_loader_rejects_generator_drift(split, inputs):
    approve(split)
    path = split.RUN / "run.json"
    path.write_text('{"input_sha256": "other"}')
    with pytest.raises(ValueError, match="changed F generator"):
        split.load_panel()

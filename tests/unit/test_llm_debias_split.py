"""The E panel reserves earlier identities and verifies a frozen local allowlist."""

from collections import Counter

import pytest

from mas_sandbox.scenarios.cooperation import CooperationConfig


@pytest.fixture
def debias(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_debias_split

    return llm_debias_split


@pytest.fixture
def panels(debias, tmp_path, monkeypatch):
    original, carry = debias.original, debias.carry
    config = CooperationConfig()
    previous = ({13}, {"earlier-layout"}, {"earlier-episode"})
    monkeypatch.setattr(original, "BASE", tmp_path)
    monkeypatch.setattr(original, "PUBLIC", tmp_path / "original.json")
    monkeypatch.setattr(original, "COUNTS", dict.fromkeys("PSRVT", 1))
    monkeypatch.setattr(original, "verify_previous", lambda: (config, ()))
    monkeypatch.setattr(original, "previous_identities", lambda *args: previous)
    monkeypatch.setattr(original, "provenance", lambda: {})
    monkeypatch.setattr(carry, "RUN", tmp_path / "carry")
    monkeypatch.setattr(carry, "PUBLIC", tmp_path / "carry-public.json")
    monkeypatch.setattr(debias, "RUN", tmp_path / "debias")
    monkeypatch.setattr(debias, "PUBLIC", tmp_path / "debias-public.json")
    monkeypatch.setattr(debias, "snapshot", lambda path: {})
    monkeypatch.setattr(debias, "guard", lambda *args: None)
    monkeypatch.setattr(debias.secrets, "randbelow", lambda _: 17)

    roots = {panel: i for i, panel in enumerate(original.COUNTS)}
    sealed = tmp_path / "llm01-v1" / "sealed"
    sealed.mkdir(parents=True)
    original.save(sealed / "roots.json", roots)
    prior = original.generate(config, roots, previous)
    original.save(original.PUBLIC, original.commitment(prior))
    # Leave the old data panels, including sealed T.json, absent.
    extended = carry._exclusions(config, (), lambda: None)
    d_rows = carry.generate(config, 17, extended)
    carry.RUN.mkdir()
    original.save(carry.RUN / "D.json", d_rows)
    original.save(carry.RUN / "run.json", {})
    manifest = carry.commitment(d_rows)
    original.save(carry.PUBLIC, manifest)
    original.save(carry.RUN / "commitment.json", manifest)

    debias.main()
    debias.PUBLIC.write_bytes((debias.RUN / "commitment.json").read_bytes())
    return prior, d_rows, previous


def test_balanced_disjoint_regeneration(debias, panels):
    prior, d_rows, previous = panels
    debias.main(check=True)
    e_rows = list(debias.load_panel().values())
    assert [r["episode_id"] for r in e_rows] == [f"L6-E{i:03}" for i in range(1, 25)]
    assert Counter((r["terrain"], r["seat"]) for r in e_rows) == {
        (terrain, seat): 2 for terrain in debias.TERRAINS for seat in "ABC"
    }
    for field, excluded in zip(debias.IDENTITIES, previous, strict=True):
        incompatible = excluded | {r[field] for r in d_rows}
        incompatible |= {r[field] for rows in prior.values() for r in rows}
        values = {r[field] for r in e_rows}
        assert len(values) == 24
        assert values.isdisjoint(incompatible)


def test_loader_uses_e_rows_only_and_checks_artifacts(debias, panels, monkeypatch):
    rows = debias.load_panel()
    monkeypatch.setattr(
        debias.carry, "load_panel", lambda: pytest.fail("loader opened D data rows")
    )
    assert debias.load_panel() == rows
    with pytest.raises(TypeError):
        rows["L6-E001"]["seed"] = 1
    with pytest.raises(FileExistsError):
        debias.main()
    (debias.RUN / "run.json").unlink()
    with pytest.raises(ValueError, match="missing"):
        debias.load_panel()


def test_d_commitment_is_bound_to_e(debias, panels):
    debias.carry.PUBLIC.write_text("{}")
    with pytest.raises(ValueError, match="unapproved E"):
        debias.load_panel()
    with pytest.raises(ValueError, match="unapproved D"):
        debias.main(check=True)


def test_e_generation_retries_seed_and_layout_collisions(debias):
    config = CooperationConfig()
    root = 17
    previous = (set(), set(), set())
    first = debias.generate(config, root, previous)[0]
    previous[0].add(first["seed"])
    second = debias.generate(config, root, previous)[0]
    assert second["attempt"] == 1
    previous[1].add(second["layout_hash"])
    third = debias.generate(config, root, previous)[0]
    assert third["attempt"] >= 2
    previous[2].add("L6-E001")
    with pytest.raises(ValueError, match="ID collision"):
        debias.generate(config, root, previous)


def test_modified_e_rows_rejected(debias, panels):
    rows = [dict(row) for row in debias.load_panel().values()]
    rows[0]["seed"] += 1
    path = debias.RUN / "E.json"
    path.unlink()
    debias.original.save(path, rows)
    with pytest.raises(ValueError, match="unapproved E"):
        debias.load_panel()

"""Verify the H panel contract with synthetic roots and temporary artifacts."""

from collections import Counter
from copy import deepcopy

import pytest

from mas_sandbox.scenarios.cooperation import CooperationConfig


@pytest.fixture
def split(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_sequence_split

    return llm_sequence_split


@pytest.fixture
def inputs(split, tmp_path, monkeypatch):
    config = CooperationConfig()
    previous = ({13}, {"prior-layout"}, {"prior-episode"})
    g_rows = split.timing.generate(config, 17, previous)
    public_g = tmp_path / "g-public.json"
    split.original.save(public_g, {"fixture": "G"})
    monkeypatch.setattr(split.timing, "PUBLIC", public_g)
    monkeypatch.setattr(split.timing, "exclusions", lambda *_: previous)
    monkeypatch.setattr(split.timing, "load_panel", lambda: {r["episode_id"]: r for r in g_rows})
    monkeypatch.setattr(split.original, "verify_previous", lambda: (config, ()))
    monkeypatch.setattr(split.original, "provenance", lambda: {})
    monkeypatch.setattr(split, "RUN", tmp_path / "h")
    monkeypatch.setattr(split, "PUBLIC", tmp_path / "h-public.json")
    monkeypatch.setattr(split, "snapshot", lambda _: {})
    monkeypatch.setattr(split, "guard", lambda *_: None)
    monkeypatch.setattr(split.secrets, "randbelow", lambda _: 17)
    return config, previous, g_rows


def approve(split):
    split.main()
    assert not split.PUBLIC.exists()
    split.PUBLIC.write_bytes((split.RUN / "commitment.json").read_bytes())


def test_h_panel_balances_strata_and_replays_from_private_root(split, inputs):
    _, previous, g_rows = inputs
    approve(split)
    split.main(check=True)
    rows = list(split.load_panel().values())
    assert [r["episode_id"] for r in rows] == [f"L6-H{i:03}" for i in range(1, 25)]
    assert Counter((r["terrain"], r["seat"]) for r in rows) == {
        (terrain, seat): 2 for terrain in split.TERRAINS for seat in "ABC"
    }
    for field, earlier in zip(split.IDENTITIES, previous, strict=True):
        values = {r[field] for r in rows}
        assert len(values) == len(rows)
        assert values.isdisjoint(earlier | {r[field] for r in g_rows})
    manifest = split.read(split.PUBLIC)
    assert manifest["schema"] == "llm066.split.v1"
    assert manifest["llm065_sha256"] == split.original.checksum(split.timing.PUBLIC)
    assert set(manifest["panels"]["H"]) == {"count", "sha256"}


def test_h_generation_checks_exclusions_for_every_identity(split, inputs):
    config, previous, g_rows = inputs
    combined = split.exclusions(config, (), lambda: None)
    assert combined == tuple(
        earlier | {row[field] for row in g_rows}
        for field, earlier in zip(split.IDENTITIES, previous, strict=True)
    )
    before = tuple(set(ids) for ids in combined)
    first = split.generate(config, 17, combined)[0]
    assert combined == before
    combined[0].add(first["seed"])
    second = split.generate(config, 17, combined)[0]
    assert second["attempt"] == 1
    combined[1].add(second["layout_hash"])
    assert split.generate(config, 17, combined)[0]["attempt"] == 2
    combined[2].add(first["episode_id"])
    with pytest.raises(ValueError, match="ID collision"):
        split.generate(config, 17, combined)


def test_loading_h_needs_only_h_and_g_public_commitment(split, inputs, monkeypatch):
    approve(split)
    (split.RUN / "root.json").unlink()
    monkeypatch.setattr(split.timing, "load_panel", lambda: pytest.fail("opened private G"))
    rows = split.load_panel()
    with pytest.raises(TypeError):
        rows["L6-H001"]["seed"] = 0
    split.timing.PUBLIC.write_text("{}")
    with pytest.raises(ValueError, match="unapproved H"):
        split.load_panel()


def test_h_refuses_to_overwrite_frozen_run_or_public_manifest(split, inputs, monkeypatch):
    approve(split)
    with pytest.raises(FileExistsError):
        split.main()
    monkeypatch.setattr(split, "RUN", split.RUN.with_name("another"))
    with pytest.raises(FileExistsError):
        split.main()
    assert not split.RUN.exists()


@pytest.mark.parametrize("changed", ["seed", "seat", "episode_id", "departure"])
def test_h_rejects_tampered_rows(split, inputs, changed):
    approve(split)
    source = split.RUN / "H.json"
    altered = deepcopy(split.read(source))
    altered[0][changed] = {
        "seed": altered[0]["seed"] + 1,
        "seat": "B",
        "episode_id": "L6-H999",
        "departure": "C",
    }[changed]
    source.unlink()
    split.original.save(source, altered)
    with pytest.raises(ValueError, match="(?:invalid|unapproved) H"):
        split.load_panel()


def test_h_rejects_generator_drift(split, inputs):
    approve(split)
    (split.RUN / "run.json").write_text('{"input_sha256": "other"}')
    with pytest.raises(ValueError, match="changed H generator"):
        split.load_panel()

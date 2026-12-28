"""Verify G split generation and loading with temporary manifests."""

import json
from collections import Counter

import pytest

from mas_sandbox.scenarios.cooperation import CooperationConfig


@pytest.fixture
def split(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_timing_split

    return llm_timing_split


@pytest.fixture
def inputs(split, tmp_path, monkeypatch):
    config = CooperationConfig()
    previous = ({13}, {"prior-layout"}, {"prior-episode"})
    f_rows = split.causal.generate(config, 17, previous)
    manifest = tmp_path / "f-public.json"
    split.original.save(manifest, {"fixture": "F"})

    monkeypatch.setattr(split.causal, "PUBLIC", manifest)
    monkeypatch.setattr(split.causal, "load_panel", lambda: {r["episode_id"]: r for r in f_rows})
    monkeypatch.setattr(split.causal, "exclusions", lambda *args: previous)
    monkeypatch.setattr(split.original, "verify_previous", lambda: (config, ()))
    monkeypatch.setattr(split.original, "provenance", lambda: {})
    monkeypatch.setattr(split, "RUN", tmp_path / "g")
    monkeypatch.setattr(split, "PUBLIC", tmp_path / "g-public.json")
    monkeypatch.setattr(split, "snapshot", lambda _: {})
    monkeypatch.setattr(split, "guard", lambda *args: None)
    monkeypatch.setattr(split.secrets, "randbelow", lambda _: 17)
    return config, previous, f_rows


def approve(split):
    split.main()
    assert not split.PUBLIC.exists()
    split.PUBLIC.write_bytes((split.RUN / "commitment.json").read_bytes())


def test_g_split_approves_and_regenerates_disjoint_stratified_panel(split, inputs):
    _, previous, f_rows = inputs
    approve(split)
    split.main(check=True)
    rows = list(split.load_panel().values())
    assert [r["episode_id"] for r in rows] == [f"L6-G{i:03}" for i in range(1, 25)]
    assert Counter((r["terrain"], r["seat"]) for r in rows) == {
        (terrain, seat): 2 for terrain in split.TERRAINS for seat in "ABC"
    }
    for field, earlier in zip(split.causal.IDENTITIES, previous, strict=True):
        values = {r[field] for r in rows}
        assert len(values) == len(rows)
        assert values.isdisjoint(earlier | {r[field] for r in f_rows})
    assert set(split.read(split.PUBLIC)["panels"]["G"]) == {"count", "sha256"}


def test_load_only_reads_g_rows_and_binds_f_commitment(split, inputs, monkeypatch):
    approve(split)
    monkeypatch.setattr(split.causal, "load_panel", lambda: pytest.fail("opened private F"))
    with pytest.raises(TypeError):
        split.load_panel()["L6-G001"]["seed"] = 0
    split.causal.PUBLIC.write_text("{}")
    with pytest.raises(ValueError, match="unapproved G"):
        split.load_panel()


def test_g_generation_retries_seed_and_layout_collisions(split, inputs):
    config, _, _ = inputs
    previous = (set(), set(), set())
    first = split.generate(config, 17, previous)[0]
    previous[0].add(first["seed"])
    second = split.generate(config, 17, previous)[0]
    assert second["attempt"] == 1
    previous[1].add(second["layout_hash"])
    assert split.generate(config, 17, previous)[0]["attempt"] >= 2
    previous[2].add(first["episode_id"])
    with pytest.raises(ValueError, match="ID collision"):
        split.generate(config, 17, previous)


def test_g_refuses_overwrite_and_rejects_changed_rows(split, inputs, monkeypatch):
    approve(split)
    with pytest.raises(FileExistsError):
        split.main()
    source = split.RUN / "G.json"
    altered = json.loads(source.read_text())
    altered[0]["seed"] += 1
    source.write_text(json.dumps(altered))
    with pytest.raises(ValueError, match="unapproved G"):
        split.main(check=True)
    monkeypatch.setattr(split, "RUN", split.RUN.with_name("another"))
    with pytest.raises(FileExistsError):
        split.main()
    assert not split.RUN.exists()


def test_g_rejects_generator_drift(split, inputs):
    approve(split)
    (split.RUN / "run.json").write_text('{"input_sha256": "other"}')
    with pytest.raises(ValueError, match="changed G generator"):
        split.load_panel()

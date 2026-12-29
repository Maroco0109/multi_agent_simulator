"""Exercise the I panel generator without accessing a real split or policy."""

from collections import Counter
from shutil import copyfile

import pytest

from mas_sandbox.scenarios.cooperation import CooperationConfig


@pytest.fixture
def split(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_reward_split

    return llm_reward_split


@pytest.fixture
def inputs(split, tmp_path, monkeypatch):
    config = CooperationConfig()
    earlier = ({13}, {"prior-layout"}, {"prior-episode"})
    h_rows = split.sequence.generate(config, 17, earlier)
    public_h = tmp_path / "h-public.json"
    split.original.save(public_h, {"fixture": "H"})
    monkeypatch.setattr(split.sequence, "PUBLIC", public_h)
    monkeypatch.setattr(split.sequence, "exclusions", lambda *_: earlier)
    monkeypatch.setattr(split.sequence, "load_panel", lambda: {r["episode_id"]: r for r in h_rows})
    monkeypatch.setattr(split.original, "verify_previous", lambda: (config, ()))
    monkeypatch.setattr(split.original, "provenance", lambda: {})
    monkeypatch.setattr(split, "RUN", tmp_path / "i")
    monkeypatch.setattr(split, "PUBLIC", tmp_path / "i-public.json")
    monkeypatch.setattr(split, "snapshot", lambda _: {})
    monkeypatch.setattr(split, "guard", lambda *_: None)
    monkeypatch.setattr(split.secrets, "randbelow", lambda _: 17)
    return config, earlier, h_rows


@pytest.fixture
def approved(split, inputs):
    split.main()
    assert not split.PUBLIC.exists()
    copyfile(split.RUN / "commitment.json", split.PUBLIC)


def test_development_panel_is_balanced_disjoint_and_reproducible(split, inputs, approved):
    _, earlier, h_rows = inputs
    split.main(check=True)
    rows = list(split.load_panel().values())
    assert [r["episode_id"] for r in rows] == [f"L6-I{i:03}" for i in range(1, 97)]
    assert Counter((r["terrain"], r["seat"]) for r in rows) == {
        (terrain, seat): 8 for terrain in split.TERRAINS for seat in "ABC"
    }
    for field, excluded in zip(split.IDENTITIES, earlier, strict=True):
        values = {r[field] for r in rows}
        assert len(values) == 96
        assert values.isdisjoint(excluded | {r[field] for r in h_rows})
    manifest = split.read(split.PUBLIC)
    assert manifest["schema"] == "llm067.split.v1"
    assert manifest["llm066_sha256"] == split.original.checksum(split.sequence.PUBLIC)
    assert manifest["panels"]["I"]["count"] == 96
    assert set(manifest["panels"]["I"]) == {"count", "sha256"}


def test_generator_rejects_or_retries_each_identity_collision(split, inputs):
    config, _, _ = inputs
    previous = split.exclusions(config, (), lambda: None)
    first = split.generate(config, 17, previous)[0]
    previous[0].add(first["seed"])
    second = split.generate(config, 17, previous)[0]
    assert second["attempt"] == 1
    previous[1].add(second["layout_hash"])
    assert split.generate(config, 17, previous)[0]["attempt"] == 2
    previous[2].add(first["episode_id"])
    with pytest.raises(ValueError, match="ID collision"):
        split.generate(config, 17, previous)


def test_load_reads_only_i_private_rows_and_binds_h_public_manifest(split, approved, monkeypatch):
    (split.RUN / "root.json").unlink()
    monkeypatch.setattr(split.sequence, "load_panel", lambda: pytest.fail("read private H rows"))
    panel = split.load_panel()
    with pytest.raises(TypeError):
        panel["L6-I001"]["seed"] = 0
    split.sequence.PUBLIC.write_text("{}")
    with pytest.raises(ValueError, match="unapproved I"):
        split.load_panel()


def test_generator_refuses_to_overwrite(split, approved, monkeypatch):
    with pytest.raises(FileExistsError):
        split.main()
    monkeypatch.setattr(split, "RUN", split.RUN.with_name("another"))
    with pytest.raises(FileExistsError):
        split.main()
    assert not split.RUN.exists()


@pytest.mark.parametrize("field,new_value", [("seed", 0), ("seat", "B"), ("departure", "C")])
def test_load_rejects_tampered_rows(split, approved, field, new_value):
    path = split.RUN / "I.json"
    rows = split.read(path)
    rows[0][field] = new_value
    path.unlink()
    split.original.save(path, rows)
    with pytest.raises(ValueError, match="(?:invalid|unapproved) I"):
        split.load_panel()


def test_load_rejects_generator_drift(split, approved):
    (split.RUN / "run.json").write_text('{"input_sha256": "other"}')
    with pytest.raises(ValueError, match="changed I generator"):
        split.load_panel()

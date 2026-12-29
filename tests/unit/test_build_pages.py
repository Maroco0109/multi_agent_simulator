from pathlib import Path

import pytest


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import build_pages

    demo = tmp_path / "docs/demo"
    demo.mkdir(parents=True)
    for name in build_pages.PAGES_FILES:
        (demo / name).write_bytes(b"sample")
    return build_pages, demo, tmp_path / "site"


def test_real_bundle_is_self_contained(site, capsys):
    pages, _, output = site
    total = pages.build(Path.cwd(), output)
    assert total == sum(p.stat().st_size for p in output.iterdir())
    assert {p.name for p in output.iterdir()} == set(pages.PAGES_FILES)
    assert {
        "index.html",
        "si07.html",
        "simulation.js",
        "portfolio-replay.js",
        "portfolio.js",
    } <= set(pages.PAGES_FILES)
    assert (output / "portfolio-replay.js").read_bytes() == Path(
        "docs/demo/portfolio-replay.js"
    ).read_bytes()
    assert all(
        p.suffix in {".html", ".js", ".css", ".gif", ".mp4", ".svg"} for p in output.iterdir()
    )
    assert f"{total} bytes" in capsys.readouterr().out


def test_excludes_unlisted_files_and_refuses_stale_output(site, tmp_path):
    pages, demo, output = site
    for name in ("actions.jsonl", "manifest.json", ".env", "test.db", "extra.js"):
        (demo / name).write_text("excluded")
    pages.build(tmp_path, output)
    assert {p.name for p in output.iterdir()} == set(pages.PAGES_FILES)
    stale = output / "old.html"
    stale.write_text("previous")
    with pytest.raises(FileExistsError):
        pages.build(tmp_path, output)
    assert stale.read_text() == "previous"


@pytest.mark.parametrize("problem", ["missing", "empty", "oversize", "symbolic", "hard"])
def test_blocks_invalid_inputs_before_staging(site, tmp_path, monkeypatch, problem):
    pages, demo, output = site
    source = demo / "demo.js"
    source.unlink()
    if problem == "empty":
        source.touch()
    elif problem == "oversize":
        source.write_text("valid")
        monkeypatch.setattr(pages, "MAX_BYTES", 10)
    elif problem in ("symbolic", "hard"):
        target = tmp_path / "private"
        target.write_text("excluded")
        if problem == "symbolic":
            source.symlink_to(target)
        else:
            source.hardlink_to(target)
    with pytest.raises(ValueError):
        pages.build(tmp_path, output)
    assert not output.exists()


@pytest.mark.parametrize("target", ["actions.jsonl", "../README.md", "/demo.js", "missing.css"])
def test_block_local_links_outside_bundle(site, tmp_path, target):
    pages, demo, output = site
    (demo / "index.html").write_text(f'<a href="{target}">link</a>')
    with pytest.raises(ValueError, match="Unpublished reference"):
        pages.build(tmp_path, output)

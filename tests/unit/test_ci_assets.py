import pytest


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import ci_assets

    demo = tmp_path / "docs/demo"
    demo.mkdir(parents=True)
    for name in ci_assets.DEMO_FILES:
        (demo / name).write_text("fixture")
    (tmp_path / "README.md").write_text(
        "[demo](docs/demo/) [web](https://example.com) [local](docs/demo/si07.html#start)"
    )
    (demo / "si07.html").write_text('<script src="si07.js?v=1"></script>')
    return ci_assets, tmp_path


def test_local_files_and_directories(site):
    assets, root = site
    assert assets.check_assets(root) == len(assets.DEMO_FILES) + 3


@pytest.mark.parametrize(
    ("file", "content"),
    [
        ("README.md", "[broken](docs/missing.md)"),
        ("docs/demo/si07.html", '<img src="missing.png">'),
        ("docs/demo/si07.css", "body {background:url('missing.png')}"),
        ("docs/demo/si07.js", 'video.src = "missing.mp4";'),
        ("docs/demo/manifest.json", ""),
        ("docs/demo/actions.jsonl", None),
    ],
)
def test_reject_missing_demo_input(site, file, content):
    assets, root = site
    if content is None:
        (root / file).unlink()
    else:
        (root / file).write_text(content)
    with pytest.raises(ValueError, match="missing|manifest.json|actions.jsonl"):
        assets.check_assets(root)

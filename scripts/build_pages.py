"""Stage only the static browser demo in a fresh GitHub Pages directory."""

import argparse
import re
from pathlib import Path

from ci_assets import PAGES_FILES, REFERENCES

MAX_BYTES = 8 * 1024 * 1024
REPO = "https://github.com/Maroco0109/multi_agent_simulator"


def check_links(root: Path, source: Path, data: bytes) -> None:
    for target in re.findall(REFERENCES[source.suffix], data.decode("utf-8")):
        if target == REPO:
            continue
        if target.startswith(REPO + "/blob/main/"):
            path = target.removeprefix(REPO + "/blob/main/")
            if (root / path).resolve().is_relative_to(root) and (root / path).is_file():
                continue
        path = re.split(r"[?#]", target, maxsplit=1)[0]
        if path and path not in PAGES_FILES:
            raise ValueError(f"Unpublished reference: {source.name} -> {target}")


def build(root: Path, output: Path) -> int:
    root = root.resolve()
    demo = root / "docs/demo"
    if demo.resolve() != demo:
        raise ValueError("Unexpected demo directory link")
    files = {}
    total = 0
    for name in PAGES_FILES:
        source = demo / name
        if source.is_symlink() or not source.is_file() or source.stat().st_nlink != 1:
            raise ValueError(f"Expected a regular file without links: {name}")
        size = source.stat().st_size
        total += size
        if not size or total > MAX_BYTES:
            raise ValueError(f"Invalid Pages size at {name}: {total} bytes")
        data = source.read_bytes()
        if source.suffix in REFERENCES:
            check_links(root, source, data)
        files[name] = data

    # Never publish stale files or delete a directory supplied by the caller.
    output.mkdir()
    for name, data in files.items():
        (output / name).write_bytes(data)
        print(f"{len(data):8d}  {name}")
    print(f"Pages: {len(files)} files, {total} bytes")
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory with an existing parent")
    build(Path.cwd(), parser.parse_args().output)

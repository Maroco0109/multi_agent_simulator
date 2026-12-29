"""Check repository-local documentation links and the shipped offline demo."""

import re
from pathlib import Path

PAGES_FILES = (
    "index.html",
    "icon.svg",
    "demo.css",
    "demo.js",
    "world.js",
    "policy.js",
    "ppo.js",
    "ppo-replay.js",
    "portfolio-replay.js",
    "portfolio.js",
    "simulation.js",
    "replay-data.js",
    "overview.mp4",
    "preview.gif",
    "rl11.mp4",
    "si07.html",
    "si07.css",
    "si07.js",
    "si07-data.js",
    "si07-success.mp4",
    "si07-failure.mp4",
    "co08.html",
    "co08-data.js",
    "co08.js",
    "co08.mp4",
)
DEMO_FILES = (*PAGES_FILES, "actions.jsonl", "manifest.json")

# The comparison archive and JS-selected movies need checks even without HTML links.
REFERENCES = {
    ".md": r"\]\(<?([^\s)>]+)",
    ".html": r"""\b(?:href|src|poster)\s*=\s*["']([^"']+)["']""",
    ".js": r"""["']([^"'\s]+\.(?:mp4|gif|png|webp))["']""",
    ".css": r"""url\(\s*["']?([^"')]+)""",
}


def check_assets(root: Path) -> int:
    root = root.resolve()
    docs = root / "docs"
    demo = docs / "demo"
    problems = []
    count = 0

    def check(source: Path, target: str, *, required: bool = False) -> None:
        nonlocal count
        if re.match(r"^(?:[a-zA-Z][\w+.-]*:|//)", target):
            return
        path = re.split(r"[?#]", target, maxsplit=1)[0]
        if not path:
            return
        count += 1
        resolved = (source.parent / path).resolve()
        if path.endswith("/") and source.suffix == ".md" and resolved.is_relative_to(root):
            if resolved.is_dir():
                return
        if (
            not resolved.is_relative_to(root)
            or not resolved.is_file()
            or not resolved.stat().st_size
        ):
            origin = "required demo file" if required else source.relative_to(root)
            problems.append(f"{origin} -> {target}")

    readme = root / "README.md"
    for name in DEMO_FILES:
        check(readme, f"docs/demo/{name}", required=True)
    for source in [
        readme,
        *sorted(docs.rglob("*.md")),
        *sorted(demo.rglob("*.html")),
        *sorted(demo.rglob("*.css")),
        *sorted(demo.rglob("*.js")),
    ]:
        for target in re.findall(REFERENCES[source.suffix], source.read_text(encoding="utf-8")):
            check(source, target)
    if problems:
        raise ValueError("Missing, empty or external local target:\n" + "\n".join(problems))
    return count


if __name__ == "__main__":
    print(f"Verified {check_assets(Path.cwd())} local references and required assets")

#!/bin/sh
# CI: run the same public checks locally and on a fresh Linux checkout.
set -eu
cd "$(dirname "$0")/.."

case "$(uv --version)" in
    "uv 0.13.15"|"uv 0.13.15 "*) ;;
    *) echo "CI requires uv 0.13.15" >&2; exit 1 ;;
esac

export SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
uv sync --locked --python "$(cat .python-version)" --extra viewer
uv run --frozen python -V
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen mypy
uv run --frozen python scripts/ci_assets.py
uv run --frozen pytest -q -rs --junitxml=ci-results.xml
uv run --frozen python scripts/ci_report.py ci-results.xml
if command -v node >/dev/null || [ "${GITHUB_ACTIONS:-}" = true ]; then
    node --check docs/demo/co08.js
    node --check docs/demo/demo.js
    node --check docs/demo/si07.js
    node scripts/check_portfolio.cjs
    node scripts/check_pf03.cjs
    uv run --frozen python scripts/ci_demo.py --check --browser
else
    echo "Node.js unavailable: checking Python replay only"
    uv run --frozen python scripts/ci_demo.py --check
fi
uv run --frozen python scripts/ppo_replay.py --check
uv run --frozen python scripts/portfolio_replay.py --check
uv run --frozen python scripts/si_demo.py --check
uv run --frozen python scripts/mm_demo.py --check
uv run --frozen python scripts/cooperation_demo.py --check
uv run --frozen python scripts/cooperation_handoff.py --check

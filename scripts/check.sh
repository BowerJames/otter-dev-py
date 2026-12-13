#!/usr/bin/env bash
# Everything a change must pass: types, import layers, tests, and the same for the page (needs Node).
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== mypy"
uv run mypy
echo "== import layers"
uv run lint-imports
echo "== tests"
uv run pytest -q
echo "== page"
[ -d ui/node_modules ] || npm --prefix ui ci
npm --prefix ui run --silent check
./scripts/build-ui.sh --check

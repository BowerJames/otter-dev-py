#!/usr/bin/env bash
# Everything a change must pass: types, import layers, tests.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== mypy"
uv run mypy
echo "== import layers"
uv run lint-imports
echo "== tests"
uv run pytest -q

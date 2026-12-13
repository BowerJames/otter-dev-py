#!/usr/bin/env bash
# Generate the page's types from the server, and build the page into the package.
# With --check, change nothing: fail if either is out of date.
set -euo pipefail
cd "$(dirname "$0")/.."

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
types=ui/src/api/schema.d.ts
static=src/otter_dev/ui/static

[ -d ui/node_modules ] || npm --prefix ui ci
uv run python scripts/ui-openapi.py > "$work/openapi.json"
npm --prefix ui run --silent types -- "$work/openapi.json" -o "$work/schema.d.ts" > /dev/null

if [ "${1:-}" = "--check" ]; then
  npm --prefix ui run --silent build -- --outDir "$work/static" --logLevel error
  if ! diff -q "$types" "$work/schema.d.ts" || ! diff -rq "$static" "$work/static"; then
    echo "the built page is out of date: run ./scripts/build-ui.sh" >&2
    exit 1
  fi
else
  cp "$work/schema.d.ts" "$types"
  npm --prefix ui run --silent build -- --logLevel error
fi

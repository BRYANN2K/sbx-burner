#!/usr/bin/env bash
# The repository's checks, run by Stip on every bot branch and usable by hand.
# The same gates as CI (ci.yml, burner.yml), without the network-only ones.
set -euo pipefail
cd "$(dirname "$0")/.."
test -z "$(gofmt -l cmd internal)" || { gofmt -l cmd internal; echo "gofmt: files above need formatting"; exit 1; }
go vet ./...
# Probes ghcr.io over the network; CI runs it, local and bot checks skip it.
NET=(--deselect tests/test_sources.py::test_image_source_order_sandbox_fallback_for_public)
go test ./... >/dev/null
if command -v uvx >/dev/null 2>&1; then
  uvx --quiet ruff check .
  uvx --quiet ruff format --check . >/dev/null
  uvx --quiet --with pytest pytest -q "${NET[@]}" 2>&1 | tail -n 3
else
  ruff check .
  ruff format --check . >/dev/null
  python3 -m pytest -q "${NET[@]}" 2>&1 | tail -n 3
fi
python3 -m lab lint >/dev/null
python3 -m lab eval >/dev/null
python3 scripts/gen_index.py --check >/dev/null
scripts/check-host-paths.sh >/dev/null
echo "checks ok"

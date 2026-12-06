#!/usr/bin/env bash
# Builder check for v0.4 PR 2: lint, types, the Python tests the pipeline change touches, and the web build and browser tests.
set -euo pipefail
cd "$(dirname "$0")/../.."
export PGTZ=UTC
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -q -p no:cacheprovider tests/pipeline tests/bench tests/e2e tests/test_cli.py tests/test_cli_core.py tests/test_llm_gateway.py tests/test_llm_budget.py tests/test_gold.py
(cd web && npm run build && npx playwright test)

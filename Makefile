.PHONY: help test e2e build typecheck py-venv py-sync py-test py-worker py-api py-dev

help:
	@echo "Available targets:"
	@echo "  help       Show this help message"
	@echo "  test       Run Bun tests"
	@echo "  e2e        Run Bun E2E tests"
	@echo "  build      Build the project"
	@echo "  typecheck  Run TypeScript type checks"
	@echo "  py-venv    Create Python virtual environment (.venv) if missing"
	@echo "  py-sync    Sync Python dependencies with uv"
	@echo "  py-test    Run Python unit tests"
	@echo "  py-worker  Run Python worker"
	@echo "  py-api     Run Python API"
	@echo "  py-dev     Run Python dev entrypoint"

test:
	bun test

e2e:
	set -a && . ./.env && set +a && E2E=1 bun test tests/e2e.test.ts --timeout 600000

build:
	bun run build

typecheck:
	bun run typecheck

.venv:
	uv venv .venv

py-venv: .venv

py-sync: py-venv
	uv sync --all-extras

py-test: py-sync
	uv run -m pytest -q python_backend/tests

py-worker: py-sync
	uv run -m python_backend.worker.main

py-api: py-sync
	uv run -m python_backend.api.main

py-dev: py-sync
	uv run -m python_backend.run_dev

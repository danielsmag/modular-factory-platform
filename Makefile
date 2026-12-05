# Development checks (same commands as .github/workflows/ci.yml).
#
#   make check
#   make help
#
# Extra flags go in ARGS.

ifneq ($(wildcard .venv/bin/python),)
  PYTHON ?= .venv/bin/python
else
  PYTHON ?= python3
endif

.DEFAULT_GOAL := help

.PHONY: help install check lint test web

WEB_TARGET := packages/api/src/mfactory_api/ui

help: ## list the checks
	@echo "  make install  uv sync --all-packages (the workspace and the dev tools into .venv)"
	@echo "checks (same as CI)"
	@echo "  make check    ruff and pytest"
	@echo "  make lint     ruff check ."
	@echo "  make test     pytest. ARGS=\"-k name\""
	@echo "build"
	@echo "  make web      build web/ into the API package, which serves it and ships it in its wheel"

install: ## uv sync --all-packages
	uv sync --all-packages

check: lint test ## everything CI runs

lint: ## ruff check .
	$(PYTHON) -m ruff check .

test: ## pytest. ARGS="-k name"
	$(PYTHON) -m pytest $(ARGS)

web: ## build web/ into the API package, which serves it and ships it in its wheel
	cd web && npm ci && npm run build
	rm -rf $(WEB_TARGET)
	cp -R web/dist $(WEB_TARGET)

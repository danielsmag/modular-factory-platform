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

.PHONY: help check lint test

help: ## list the checks
	@echo "checks (same as CI)"
	@echo "  make check    ruff and pytest"
	@echo "  make lint     ruff check ."
	@echo "  make test     pytest. ARGS=\"-k name\""

check: lint test ## everything CI runs

lint: ## ruff check .
	$(PYTHON) -m ruff check .

test: ## pytest. ARGS="-k name"
	$(PYTHON) -m pytest $(ARGS)

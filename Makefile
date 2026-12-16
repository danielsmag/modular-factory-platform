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

.PHONY: help install check lint test image sandbox-image web-image

help: ## list the checks
	@echo "  make install  uv sync --all-packages (the workspace and the dev tools into .venv)"
	@echo "checks (same as CI)"
	@echo "  make check    ruff and pytest"
	@echo "  make lint     ruff check ."
	@echo "  make test     pytest. ARGS=\"-k name\""
	@echo "build"
	@echo "  make image    docker build the platform image as mfactory:dev (see deploy/README.md)"
	@echo "  make sandbox-image   docker build the sandbox image as mfactory-sandbox:dev"
	@echo "  make web-image       docker build the web page image as mfactory-web:dev"

install: ## uv sync --all-packages
	uv sync --all-packages

check: lint test ## everything CI runs

lint: ## ruff check .
	$(PYTHON) -m ruff check .

test: ## pytest. ARGS="-k name"
	$(PYTHON) -m pytest $(ARGS)

image: ## docker build the platform image as mfactory:dev
	docker build -t mfactory:dev .

sandbox-image: ## docker build the sandbox image as mfactory-sandbox:dev
	docker build -f sandbox/Dockerfile -t mfactory-sandbox:dev .

web-image: ## docker build the web page image as mfactory-web:dev
	docker build -f web/Dockerfile -t mfactory-web:dev .

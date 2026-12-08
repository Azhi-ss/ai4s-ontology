.PHONY: install bootstrap dev-backend dev-frontend build test e2e

PYTHON := backend/.venv/bin/python
PYTEST := backend/.venv/bin/pytest
MATERIALS_DIR ?= /Users/dp/.orca/bots/ontology-workbench/materials
DATA_DIR ?= /Users/dp/Projects/ontology-workbench-data

install:
	uv venv --python 3.12 backend/.venv
	uv pip install --python $(PYTHON) -e "backend[dev]"
	npm --prefix frontend install
	npm --prefix e2e install

bootstrap:
	$(PYTHON) -m workbench.cli bootstrap-data --materials-dir $(MATERIALS_DIR) --data-dir $(DATA_DIR)

build:
	npm --prefix frontend run build

dev-backend:
	ONTOLOGY_DATA_DIR=$(DATA_DIR) backend/.venv/bin/uvicorn workbench.main:app --reload --host 127.0.0.1 --port 8000

dev-frontend:
	npm --prefix frontend run dev

test:
	$(PYTEST) backend/tests -v

e2e: build
	npx --prefix e2e playwright test --config e2e/playwright.config.ts

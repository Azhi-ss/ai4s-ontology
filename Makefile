.PHONY: install bootstrap dev-backend dev-frontend build test e2e verify-layout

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

# Geometry self-check for the celadon cluster layout: node spacing, per-pair cross-cluster clearance,
# zero-drift folding and the derived 适应画布 zoom of the three panes that reuse it. Reads real bundles,
# so it needs a backend on 127.0.0.1:8765 (`make dev-backend`) or API_BASE=<url>; it fails with that
# hint when none is up. Deliberately not part of `test` or `e2e`: those stay hermetic, and this repo
# runs no CI, so run this target by hand after any change to the layout.
verify-layout:
	cd frontend && node scripts/verify-atlas-g6-layout.mjs

e2e: build
	npx --prefix e2e playwright test --config e2e/playwright.config.ts

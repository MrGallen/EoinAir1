.PHONY: install backend frontend dev test test-live lint typecheck build e2e

install:
	cd backend && uv pip install --python .venv/bin/python -r requirements.txt
	cd frontend && npm install

backend:
	cd backend && .venv/bin/python -m uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

dev:
	@trap 'kill 0' EXIT; \
	(cd backend && .venv/bin/python -m uvicorn app.main:app --reload --port 8000) & \
	(cd frontend && npm run dev) & \
	wait

test:
	cd backend && .venv/bin/python -m pytest -q

test-live:
	cd backend && RUN_LIVE_TESTS=1 .venv/bin/python -m pytest -q -m live

lint:
	cd frontend && npm run lint

typecheck:
	cd frontend && npm run typecheck

build:
	cd frontend && npm run build

e2e:
	cd frontend && npm run test:e2e

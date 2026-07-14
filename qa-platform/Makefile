# QA Platform — developer commands. See HANDOUT.md for the full onboarding.
.PHONY: install sync lint typecheck test test-int up down migrate run-gateway fmt clean

install sync:
	uv sync --all-packages

lint:
	uv run ruff check .

fmt:
	uv run ruff check --fix .
	uv run ruff format .

typecheck:
	uv run mypy packages apps services

# Unit + integration (integration auto-skips without DATABASE_URL + S3_ENDPOINT_URL)
test:
	uv run pytest -q

# Integration E2E against local services (expects `make up` first)
test-int:
	DATABASE_URL=postgresql+psycopg://qa:qa@localhost:5432/qa \
	S3_ENDPOINT_URL=http://localhost:9000 \
	uv run pytest tests/integration -q

# Full local stack (Postgres + Redis + MinIO + MobSF + gateway + workers)
up:
	docker compose up -d --build

down:
	docker compose down

# Apply DB migrations against local Postgres
migrate:
	DATABASE_URL=postgresql+psycopg://qa:qa@localhost:5432/qa \
	uv run alembic -c packages/db/alembic.ini upgrade head

# Run the gateway locally (without docker) — needs services on localhost
run-gateway:
	uv run uvicorn gateway.main:app --reload --port 8000

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

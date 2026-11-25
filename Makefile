.PHONY: setup up down migrate seed demo check sim eval logs test psql reset

PERSONA ?=

setup:            ## create .env from the template if missing
	@test -f .env || cp .env.example .env

up: setup         ## build and start all services
	docker compose up -d --build

down:
	docker compose down

migrate:          ## apply database migrations
	docker compose exec api alembic upgrade head

seed:             ## (re)create the demo tenant
	docker compose exec api python -m scripts.seed

demo: up migrate seed
	@echo "VoxSell API is up: http://localhost:8000/docs  (health: /health)"

check: up         ## pre-interview check: migrate, alembic check, seed, row counts, /health, pytest
	docker compose exec -T api python -m scripts.check
	curl -fsS http://localhost:8000/health && echo

sim:              ## text-only call simulation: make sim  |  make sim PERSONA=skeptical_cfo
	docker compose exec api python simulate_call.py $(if $(PERSONA),--persona $(PERSONA),--all)

eval:             ## retrieval eval: hit@1/hit@3 on 15 labelled questions + weight grid
	docker compose exec api python -m scripts.eval_retrieval

logs:
	docker compose logs -f api

test:
	docker compose exec api pytest -q

psql:
	docker compose exec db psql -U voxsell voxsell

reset:            ## wipe all data volumes
	docker compose down -v

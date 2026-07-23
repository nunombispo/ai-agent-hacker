.PHONY: up down build reset seed logs

up:
	docker compose up -d --build

down:
	docker compose down

build:
	docker compose build

# Drop, recreate, and reseed the database with fresh fake data.
# Run this before every agent experiment run to guarantee a clean state.
reset:
	docker compose exec api python -m app.seed --reset

seed:
	docker compose exec api python -m app.seed

logs:
	docker compose logs -f api

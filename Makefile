.PHONY: install migrate stations quakes serve test up down load runs

install:
	python -m pip install -r requirements-dev.txt

migrate:
	python -m app.migrate

stations:
	python -m app.cli stations --file data/stations.csv

quakes:
	python -m app.cli quakes --days 14 --min-magnitude 4.0

runs:
	python -m app.cli runs --limit 10

serve:
	uvicorn app.main:app --reload

test:
	pytest

up:
	docker compose up --build

down:
	docker compose down -v

load:
	docker compose --profile tools run --rm loader

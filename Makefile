.PHONY: install test lint format

install:
	python -m pip install -r requirements-dev.txt

test:
	python -m pytest -q

lint:
	ruff check .
	ruff format --check .

format:
	ruff check --fix .
	ruff format .

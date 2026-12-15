.PHONY: install demo test lint eval eval-live docker

install:
	pip install -e ".[dev]"

demo:
	SB_BACKEND=demo SB_AGENT_TOKEN=demo-token sbot serve

test:
	pytest -q

lint:
	ruff check .
	ruff format --check .
	mypy

eval:
	sbot eval all --backend demo --report eval-report.md

eval-live:
	sbot eval conversations --backend anthropic --report live-eval.md

docker:
	docker build -t bilingual-support-bot .

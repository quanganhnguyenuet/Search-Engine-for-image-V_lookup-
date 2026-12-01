.PHONY: qdrant down logs check api-test web-check

qdrant:
	docker compose up -d qdrant

down:
	docker compose down

logs:
	docker compose logs -f

check: api-test web-check

api-test:
	uv run pytest
	uv run ruff check services packages scripts

web-check:
	npm --prefix apps/web run typecheck


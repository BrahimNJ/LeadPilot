.PHONY: install run test lint format check docker eval migrate migration key key-read n8n mcp mcp-inspect

install:  ## Install the app and the dev tools in the active virtualenv
	pip install -e ".[dev]"
	pre-commit install

run:  ## Start the API with auto-reload on http://localhost:8000
	uvicorn app.main:app --reload

test:  ## Run the test suite
	pytest

lint:  ## Lint, check formatting and types
	ruff check .
	ruff format --check .
	mypy app evals

format:  ## Fix lint issues and format the code
	ruff check --fix .
	ruff format .

check: lint test  ## Everything CI runs, except the container build

eval:  ## Score the eval datasets with the real Claude API (billed; needs ANTHROPIC_API_KEY)
	python -m evals.run $(ARGS)

migrate:  ## Apply the database migrations to DATABASE_URL
	alembic upgrade head

migration:  ## Generate a migration from the models: make migration MSG="add a column"
	alembic revision --autogenerate -m "$(MSG)"

mcp:  ## Run the MCP server over stdio, as an MCP client starts it
	python -m app.mcp_server

mcp-inspect:  ## Open the MCP Inspector on the stdio server (needs Node.js)
	npx @modelcontextprotocol/inspector python -m app.mcp_server

key:  ## Create an API key and print it once: make key NAME=n8n
	python -m app.cli keys create "$(NAME)"

key-read:  ## Create a read-only API key (GET only): make key-read NAME=dashboard
	python -m app.cli keys create "$(NAME)" --read-only

docker:  ## Build the image and run it in demo mode on http://localhost:8080
	docker build -t leadpilot .
	docker run --rm -p 8080:8080 -e DATABASE_URL=sqlite:////tmp/leadpilot.db -e SEED_DEMO=true leadpilot

n8n:  ## Run LeadPilot, PostgreSQL and n8n together (see integrations/n8n/README.md)
	docker compose -f integrations/n8n/docker-compose.yml up --build

COMPOSE = docker compose --file deploy/compose.yaml

.PHONY: help up stop logs backup restore check check-server check-web check-prototype \
	check-app check-backup face-models install-web format

help: ## Show this list
	@awk -F ':.*## ' '/^[a-z-]+:.*## / { printf "make %-16s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

up: deploy/.env ## Start the app at http://127.0.0.1:8080
	$(COMPOSE) up --build --detach --wait

stop: ## Stop the app and keep its data
	$(COMPOSE) stop

logs: ## Follow what the app reports
	$(COMPOSE) logs --follow

# TO, FILE and REPLACE reach the script through the environment, so paths may contain spaces.
backup: deploy/.env ## Back up the library to ~/face-backups, or to another folder with TO=...
	@./deploy/backup.sh backup "$$TO"

restore: deploy/.env ## Restore a backup: make restore FILE=...
	@./deploy/backup.sh restore "$$FILE"

check: check-server check-web check-prototype check-app check-backup ## Run all checks (faster with make -j4 check)

check-server: face-models ## Check the server and scanner (needs Docker)
	cd server && uv sync --locked --quiet && uv run ruff check . && uv run ruff format --check . \
		&& uv run pyright && uv run pytest --quiet --numprocesses 4

face-models: ## Download the face models for the tests, unless they are there already
	cd server && uv sync --locked --quiet && uv run python tools/get_face_models.py .models

# Apart, because two checks need it and must not install at the same moment.
install-web:
	cd web && pnpm install --frozen-lockfile --silent

check-web: install-web ## Check the web interface
	cd web && pnpm lint && pnpm build && pnpm test

check-prototype: ## Check the model comparison tool
	cd prototype && uv sync --locked --quiet && uv run ruff check . && uv run ruff format --check . \
		&& uv run pyright && uv run pytest --quiet

check-app: install-web ## Start a separate copy of the whole app and use it in two browsers (needs Docker)
	cd web && pnpm exec playwright install chromium-headless-shell webkit
	./deploy/smoke-test.sh

check-backup: ## Back up and restore separate copies of the app (needs Docker)
	./deploy/backup-test.sh

format: install-web ## Format all code
	cd server && uv run ruff check --fix . && uv run ruff format .
	cd prototype && uv run ruff check --fix . && uv run ruff format .
	cd web && pnpm format

# Made once, with a random database password. Without this file the app cannot open its database.
deploy/.env:
	@umask 077 && echo "FACE_DB_PASSWORD=$$(openssl rand -hex 24)" > $@
	@echo "Created $@ with a new database password"

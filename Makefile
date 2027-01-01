COMPOSE = docker compose --file deploy/compose.yaml
# The images that deploy/Dockerfile starts from. Docker asks the internet about them for every build,
# unless they were downloaded by name. So "up" does that once, and then works without internet.
BASE_IMAGES = $(shell awk '$$1 == "FROM" && $$2 ~ /:/ { print $$2 }' deploy/Dockerfile | sort -u)

.PHONY: help up update stop logs backup restore help-scan check check-server check-web check-prototype \
	check-app check-app-chrome check-app-safari check-backup check-k3s check-updates deploy cleanup restore-pi face-models install-web format

help: ## Show this list
	@awk -F ':.*## ' '/^##@ / { printf "\n%s\n", substr($$0, 5) } \
		/^[a-z0-9-]+:.*## / { printf "  make %-16s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

##@ On this computer

up: deploy/.env ## Start the app at http://127.0.0.1:8080
	@for image in $(BASE_IMAGES); do \
		docker image inspect $$image >/dev/null 2>&1 || docker pull $$image || exit; done
	$(COMPOSE) up --build --detach --wait

update: deploy/.env ## Get security updates for Python, Debian and Postgres, then do the same as "up"
	@for image in $(BASE_IMAGES); do docker pull $$image || exit; done
	$(COMPOSE) pull database
	@$(MAKE) --no-print-directory up

stop: ## Stop the app and keep its data
	$(COMPOSE) stop

logs: ## Follow what the app reports
	$(COMPOSE) logs --follow

# FACE, FROM, WORKERS, TO, FILE and REPLACE reach the scripts through the environment, so paths may contain
# spaces.
help-scan: ## Let this Mac help with a long scan: make help-scan FACE=https://face.example.com
	@for image in $(BASE_IMAGES); do \
		docker image inspect $$image >/dev/null 2>&1 || docker pull $$image || exit; done
	@./deploy/help-scan.sh

backup: deploy/.env ## Back up the library to ~/face-backups, or to another folder with TO=...
	@./deploy/backup.sh backup "$$TO"

restore: deploy/.env ## Restore a backup: make restore FILE=...
	@./deploy/backup.sh restore "$$FILE"

##@ On the Pi, from this computer

deploy: ## Build Face, or download it with FROM=ghcr, and start it on the Pi: make deploy PI=user@host
	@./deploy/k3s/deploy.sh "$$PI"

cleanup: ## Take Face out of the k3s on the Pi, after a question: make cleanup PI=user@host
	@./deploy/k3s/cleanup.sh "$$PI"

restore-pi: ## Restore a nightly backup on the Pi: make restore-pi PI=user@host FILE=... (no FILE lists them)
	@./deploy/k3s/restore.sh "$$PI" "$$FILE"

##@ For development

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

check-prototype: face-models ## Check the tool that measures accuracy
	cd prototype && uv sync --locked --quiet && uv run ruff check . && uv run ruff format --check . \
		&& uv run pyright && uv run pytest --quiet

check-app: install-web ## Start a separate copy of the whole app and use it in two browsers (needs Docker)
	cd web && pnpm exec playwright install chromium-headless-shell webkit
	./deploy/smoke-test.sh $(if $(ONLY),$(addprefix --project=,$(ONLY)))

# The two halves of "check-app", for GitHub, which has a machine for each.
check-app-chrome:
	$(MAKE) check-app ONLY="chromium android"

check-app-safari:
	$(MAKE) check-app ONLY="safari iphone"

check-backup: ## Back up and restore separate copies of the app (needs Docker)
	./deploy/backup-test.sh

# Not part of "check", because it needs the internet and several minutes.
check-k3s: ## Deploy to a k3s in Docker, and check version 2 there (needs Docker and the internet)
	./deploy/k3s/test.sh

# Not part of "check", because it needs the internet, and can fail without any change here.
check-updates: ## Look for known security problems in the packages that Face uses
	uv run --no-project --python 3.14 deploy/check-updates.py

format: install-web ## Format all code
	cd server && uv run ruff check --fix . && uv run ruff format .
	cd prototype && uv run ruff check --fix . && uv run ruff format .
	cd web && pnpm format

# Made once, with a random database password. Without this file the app cannot open its database.
deploy/.env:
	@umask 077 && echo "FACE_DB_PASSWORD=$$(openssl rand -hex 24)" > $@
	@echo "Created $@ with a new database password"

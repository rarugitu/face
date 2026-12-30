# One image for the server and the scanner. ARM64 only (rule 5 in AGENTS.md).
FROM --platform=linux/arm64 node:24-trixie-slim AS web
WORKDIR /web
COPY web/package.json web/pnpm-lock.yaml web/pnpm-workspace.yaml ./
RUN npm install --global "$(node --print 'require("./package.json").packageManager')" \
    && pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm build

FROM --platform=linux/arm64 python:3.14-slim-trixie AS server
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
RUN pip install --no-cache-dir uv==0.14.0
WORKDIR /app
COPY server/pyproject.toml server/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY server/src ./src
RUN uv sync --locked --no-dev --no-editable

FROM --platform=linux/arm64 python:3.14-slim-trixie
RUN useradd --system --uid 10001 face
COPY --from=server /app/.venv /app/.venv
COPY --from=web /web/dist /app/web
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 FACE_HOST=0.0.0.0 FACE_WEB_DIR=/app/web
USER 10001
EXPOSE 8080
CMD ["face-server"]

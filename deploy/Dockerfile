# One image for the server and the scanner. ARM64 only (rule 5 in AGENTS.md): compose.yaml sets that.
FROM node:24-trixie-slim AS web
WORKDIR /web
COPY web/package.json web/pnpm-lock.yaml web/pnpm-workspace.yaml ./
RUN npm install --global "$(node --print 'require("./package.json").packageManager')" \
    && pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm build

# HEIC support is built here, because the ready-made pillow-heif contains the x265 encoder. That is
# GPL, which does not fit this project, and Face only needs to read HEIC. Keep these two libraries
# on the newest version: they often get security fixes. More than 4 compilers at once can run out
# of memory.
FROM python:3.14-slim-trixie AS heic
RUN apt-get update && apt-get install --yes --no-install-recommends \
    ca-certificates cmake g++ git make pkg-config
WORKDIR /build
# The commit of version 1.1.3
RUN git init --quiet libde265 && cd libde265 \
    && git fetch --quiet --depth 1 https://github.com/strukturag/libde265 \
        ba62bf4cfb3242f3bf0a45617ff09e35236e4d82 \
    && git checkout --quiet FETCH_HEAD \
    && cmake -B build -DCMAKE_BUILD_TYPE=Release -DENABLE_DECODER=OFF -DENABLE_ENCODER=OFF \
        -DENABLE_SDL=OFF \
    && cmake --build build --parallel 4 && cmake --install build
# The commit of version 1.23.7
RUN git init --quiet libheif && cd libheif \
    && git fetch --quiet --depth 1 https://github.com/strukturag/libheif \
        12a259a5882dd99d45ec5fc77e296a3b620d1e2e \
    && git checkout --quiet FETCH_HEAD \
    && cmake -B build -DCMAKE_BUILD_TYPE=Release -DWITH_X265=OFF -DWITH_EXAMPLES=OFF \
        -DWITH_GDK_PIXBUF=OFF -DBUILD_TESTING=OFF -DBUILD_DOCUMENTATION=OFF \
        -DENABLE_PLUGIN_LOADING=OFF \
    && cmake --build build --parallel 4 && cmake --install build && ldconfig

# The face models with their licences, checked against fixed SHA-256 values. The app never downloads
# anything itself.
FROM python:3.14-slim-trixie AS models
COPY server/tools/get_face_models.py ./
RUN python get_face_models.py /models

FROM heic AS server
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_NO_BINARY_PACKAGE=pillow-heif
RUN pip install --no-cache-dir uv==0.14.0
WORKDIR /app
COPY server/pyproject.toml server/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY server/src ./src
RUN uv sync --locked --no-dev --no-editable
# Every package has to bring its licence, because we may not pass it on without. The one for the web
# interface is in web/licences.ts.
RUN .venv/bin/python -c "\
from importlib.metadata import distributions; \
missing = [d.name for d in distributions() if not any( \
    file.name.lower().startswith(('licen', 'copying')) for file in d.files or [])]; \
raise SystemExit(f'No licence text found for {missing}' if missing else 0)"

FROM python:3.14-slim-trixie
RUN useradd --system --uid 10001 face && install --directory --owner=face /storage
COPY --from=heic /usr/local/lib/libde265.so.0 /usr/local/lib/libheif.so.1 /usr/local/lib/
COPY --from=heic /build/libde265/COPYING /usr/local/share/licenses/libde265/
COPY --from=heic /build/libheif/COPYING /usr/local/share/licenses/libheif/
RUN ldconfig
COPY --from=server /app/.venv /app/.venv
COPY --from=web /web/dist /app/web
COPY --from=models /models /app/models
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 FACE_HOST=0.0.0.0 FACE_WEB_DIR=/app/web \
    FACE_MODELS_DIR=/app/models
USER 10001
EXPOSE 8080
CMD ["face-server"]

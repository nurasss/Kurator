# Pin toolchain images to patch releases AND to immutable index digests; uv.lock and
# package-lock.json lock application dependencies for the Python and Studio bundles.
# Digests (multi-arch image indexes) were read from the registries on 2026-12-10 with
#   docker buildx imagetools inspect <image:tag>
# Dependabot (docker ecosystem) proposes updates; refresh them the same way when editing a tag.
FROM ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 AS uv

# Build Kurator Studio from the committed npm lockfile.
FROM node:26.15.0-alpine3.25@sha256:86e5f875d14818ce8131f24a3e8936c20694140045b8f03b645e60534852424e AS frontend-builder
ARG SOURCE_DATE_EPOCH
ENV SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH}
WORKDIR /build/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
COPY site/ /build/site/
RUN npm run build

# Install the locked application into a virtual environment in a builder stage.
FROM python:3.15.3-slim-bookworm@sha256:703fe652e2a2e47adbeaad9e7513221004a80f013c7c2e01a5ddccf2854c43cc AS python-builder
ARG SOURCE_DATE_EPOCH
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH}

WORKDIR /app
COPY --from=uv /uv /uvx /bin/
COPY pyproject.toml uv.lock README.md LICENSE SECURITY.md ./
COPY src/ ./src/
COPY examples/ ./examples/
COPY benchmarks/*.yaml ./benchmarks/
COPY --from=frontend-builder /build/web/dist ./web/dist
RUN uv sync --locked --no-dev --no-editable

# Keep the runtime lean: the uv toolchain and build dependencies stay in the
# builder stage, while the application environment and runtime data are copied.
FROM python:3.15.3-slim-bookworm@sha256:703fe652e2a2e47adbeaad9e7513221004a80f013c7c2e01a5ddccf2854c43cc AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}"

WORKDIR /app
RUN useradd --system --create-home --shell /usr/sbin/nologin kurator
COPY --from=python-builder --chown=kurator:kurator /opt/venv /opt/venv
COPY --chown=kurator:kurator examples/ ./examples/
COPY --chown=kurator:kurator benchmarks/*.yaml ./benchmarks/

USER kurator
EXPOSE 8000 8080

ENTRYPOINT ["kurator"]
CMD ["studio", "--host", "0.0.0.0", "--port", "8000"]

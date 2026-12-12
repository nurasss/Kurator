# Pin toolchain images to patch releases AND to immutable index digests; uv.lock and
# package-lock.json lock application dependencies for the Python and Studio bundles.
# Digests (multi-arch image indexes) were read from the registries on 2026-12-10 with
#   docker buildx imagetools inspect <image:tag>
# Dependabot (docker ecosystem) proposes updates; refresh them the same way when editing a tag.
FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv

# Build Kurator Studio from the committed npm lockfile.
FROM node:22.24.0-alpine3.25@sha256:2dcba0c1231f6aeb65339ab6c76a46f4c1e5f697de5a48243abdcbf50edbc498 AS frontend-builder
ARG SOURCE_DATE_EPOCH
ENV SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH}
WORKDIR /build/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
COPY site/ /build/site/
RUN npm run build

# Install the locked application into a virtual environment in a builder stage.
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS python-builder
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
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS runtime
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

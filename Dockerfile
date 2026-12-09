# Stage 1: Build Kurator Studio frontend bundle
FROM node:22-alpine AS frontend-builder
WORKDIR /build/web
COPY web/package.json web/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY web/ ./
RUN npm run build

# Stage 2: Runtime Python image
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml README.md LICENSE SECURITY.md ./
COPY src/ ./src/
COPY examples/ ./examples/
COPY --from=frontend-builder /build/web/dist ./web/dist

RUN pip install --upgrade pip && pip install . \
    && useradd --create-home --shell /bin/bash kurator \
    && chown -R kurator:kurator /app

USER kurator
EXPOSE 8000 8080

ENTRYPOINT ["kurator"]
CMD ["studio", "--host", "127.0.0.1", "--port", "8000"]

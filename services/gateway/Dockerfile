# Build from the repo root:  docker build -f services/gateway/Dockerfile .
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DEFAULT_TIMEOUT=100 \
    PIP_RETRIES=8

WORKDIR /app
COPY services/gateway/requirements.txt requirements.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    for attempt in 1 2 3 4 5 6 7 8 9 10 11 12; do \
        pip install -r requirements.txt && exit 0; \
        echo "attempt $attempt failed, retrying"; sleep 3; \
    done; exit 1

COPY common common
COPY services/__init__.py services/__init__.py
COPY services/gateway services/gateway

RUN useradd --system --no-create-home app
USER app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
# Keep idle connections open longer than Traefik's pool, so Traefik never reuses a connection
# the gateway has already closed (that race produced 502 responses under load).
CMD ["uvicorn", "services.gateway.app:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-keep-alive", "75"]

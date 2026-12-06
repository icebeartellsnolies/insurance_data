# Build from the repo root:  docker build -f services/embedding/Dockerfile .
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DEFAULT_TIMEOUT=100 \
    PIP_RETRIES=8
ENV MODEL_DIR=/opt/models
WORKDIR /app
COPY services/embedding/requirements.txt requirements.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    for attempt in 1 2 3 4 5 6 7 8 9 10 11 12; do \
        pip install -r requirements.txt && exit 0; \
        echo "attempt $attempt failed, retrying"; sleep 3; \
    done; exit 1

COPY common common
COPY services/__init__.py services/__init__.py
COPY services/embedding services/embedding
# Bake the model into the image so replicas start without downloading it.
RUN \
    for attempt in 1 2 3 4 5 6 7 8 9 10 11 12; do \
        python -c "from services.embedding.model import load_model; load_model()" && exit 0; \
        echo "attempt $attempt failed, retrying"; sleep 3; \
    done; exit 1
RUN useradd --system --no-create-home app
USER app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "services.embedding.app:app", "--host", "0.0.0.0", "--port", "8000"]

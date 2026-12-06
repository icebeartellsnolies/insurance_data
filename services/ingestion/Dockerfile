# Build from the repo root:  docker build -f services/ingestion/Dockerfile .
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DEFAULT_TIMEOUT=100 \
    PIP_RETRIES=8
ENV TESSDATA_PREFIX=/opt/tessdata \
    TOKENIZER_PATH=/opt/tokenizer.json
WORKDIR /app
COPY services/ingestion/requirements.txt requirements.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    for attempt in 1 2 3 4 5 6 7 8 9 10 11 12; do \
        pip install -r requirements.txt && exit 0; \
        echo "attempt $attempt failed, retrying"; sleep 3; \
    done; exit 1

COPY common common
COPY services/__init__.py services/__init__.py
COPY services/ingestion services/ingestion
# OCR language data and the tokenizer are fetched once, at build time.
RUN python services/ingestion/fetch_tessdata.py /opt/tessdata/eng.traineddata
RUN \
    for attempt in 1 2 3 4 5 6 7 8 9 10 11 12; do \
        python -c "from tokenizers import Tokenizer; from common.config import EMBEDDING_MODEL; Tokenizer.from_pretrained(EMBEDDING_MODEL).save('/opt/tokenizer.json')" && exit 0; \
        echo "attempt $attempt failed, retrying"; sleep 3; \
    done; exit 1
RUN chmod -R a+rX /opt
RUN useradd --system --no-create-home app \
    && mkdir /uploads \
    && chown app /uploads
USER app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "services.ingestion.app:app", "--host", "0.0.0.0", "--port", "8000"]

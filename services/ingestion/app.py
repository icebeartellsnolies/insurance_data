"""Ingestion API: accepts uploads and reports job status. Workers do the processing."""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from qdrant_client import QdrantClient
from redis.exceptions import RedisError

from common import config
from common.web import create_app
from services.ingestion.queueing import describe, get_queue, submit

MAX_BYTES = config.env_int("MAX_UPLOAD_MB", 20) * 1024 * 1024


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.qdrant = QdrantClient(url=config.QDRANT_URL, timeout=30)
    app.state.queue = get_queue()
    yield
    app.state.qdrant.close()


def health() -> dict:
    try:
        get_queue().connection.ping()
    except RedisError as exc:
        raise HTTPException(503, "Redis is unreachable") from exc
    return {"status": "ok"}


app = create_app("ingestion", lifespan=lifespan, health=health)


def read_upload(file: UploadFile) -> bytes:
    data = file.file.read(MAX_BYTES + 1)
    if not data:
        raise HTTPException(400, "The file is empty")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "The file is too large")
    return data


@app.post("/documents")
def add_document(request: Request, response: Response, file: UploadFile = File(...),
                 title: str = Form("")) -> dict:
    data = read_upload(file)
    title = title.strip() or Path(file.filename or "document").stem
    state = request.app.state
    result = submit(state.queue, state.qdrant, data, title, Path(config.UPLOAD_DIR))
    response.status_code = 200 if result["status"] == "already_indexed" else 202
    return result


@app.get("/documents/{job_id}")
def document_status(job_id: str, request: Request) -> dict:
    job = request.app.state.queue.fetch_job(job_id)
    if job is None:
        raise HTTPException(404, "Unknown job")
    return describe(job)

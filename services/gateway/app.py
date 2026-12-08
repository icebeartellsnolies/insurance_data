"""The only service users talk to. It calls the other services in order."""
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from common.config import env_str
from common.logs import request_id_var
from common.web import create_app, elapsed_ms, get_service, post_service

RETRIEVAL_URL = env_str("RETRIEVAL_URL", "http://retrieval:8000")
GENERATION_URL = env_str("GENERATION_URL", "http://generation:8000")
INGESTION_URL = env_str("INGESTION_URL", "http://ingestion:8000")


class QueryRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    top_k: int | None = Field(default=None, ge=1, le=20)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http = httpx.Client(timeout=60)
    yield
    app.state.http.close()


def is_up(url: str) -> bool:
    try:
        return httpx.get(f"{url}/health", timeout=2).is_success
    except httpx.HTTPError:
        return False


def health() -> dict:
    """Healthy only if the query path works. Ingestion is reported, not required."""
    status = {"retrieval": is_up(RETRIEVAL_URL),
              "generation": is_up(GENERATION_URL),
              "ingestion": is_up(INGESTION_URL)}
    if not (status["retrieval"] and status["generation"]):
        raise HTTPException(503, status)
    return {"status": "ok", "services": status}


app = create_app("gateway", lifespan=lifespan, health=health)


@app.post("/query")
def query(body: QueryRequest, request: Request) -> dict:
    http, started = request.app.state.http, time.perf_counter()
    found = post_service(http, f"{RETRIEVAL_URL}/retrieve", json=body.model_dump())
    retrieval_ms = elapsed_ms(started)

    generation_started = time.perf_counter()
    result = post_service(http, f"{GENERATION_URL}/generate",
                          json={"question": body.question, "chunks": found["chunks"]})

    timings = {**found["timings_ms"], "retrieval": retrieval_ms,
               "generation": elapsed_ms(generation_started),
               "total": elapsed_ms(started)}
    top_score = max((c["score"] for c in found["chunks"]), default=0.0)
    return {**result, "top_score": top_score, "timings_ms": timings,
            "request_id": request_id_var.get()}


@app.post("/documents")
def upload_document(request: Request, file: UploadFile = File(...),
                    title: str = Form("")) -> dict:
    files = {"file": (file.filename, file.file.read(), "application/pdf")}
    return post_service(request.app.state.http, f"{INGESTION_URL}/documents",
                        files=files, data={"title": title})


@app.get("/documents/{job_id}")
def document_status(job_id: str, request: Request) -> dict:
    return get_service(request.app.state.http, f"{INGESTION_URL}/documents/{job_id}")

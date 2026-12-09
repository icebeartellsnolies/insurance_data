import logging
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from qdrant_client import QdrantClient

from common import config
from common.logs import log
from common.web import STAGE_SECONDS, create_app, elapsed_ms
from services.retrieval.routing import titles_for
from services.retrieval.search import embed_query, search_chunks

EMBEDDING_URL = config.env_str("EMBEDDING_URL", "http://embedding:8000")
TOP_K = config.env_int("TOP_K", 10)
ROUTE_BY_POLICY = config.env_str("ROUTE_BY_POLICY", "true").lower() == "true"


class RetrieveRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    top_k: int | None = Field(default=None, ge=1, le=20)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.qdrant = QdrantClient(url=config.QDRANT_URL, timeout=10)
    # Short timeout: a query embedding takes well under a second, and two attempts must
    # finish before the gateway's own 60-second timeout.
    app.state.http = httpx.Client(timeout=10)
    yield
    app.state.http.close()
    app.state.qdrant.close()


app = create_app("retrieval", lifespan=lifespan)


def safe_search(qdrant: QdrantClient, vector: list[float], top_k: int,
                titles: list[str]) -> list[dict]:
    try:
        return search_chunks(qdrant, config.collection_name(), vector, top_k, titles)
    except Exception as exc:
        log("qdrant_failed", logging.ERROR, error=repr(exc))
        raise HTTPException(503, "Vector database unavailable") from exc


@app.post("/retrieve")
def retrieve(body: RetrieveRequest, request: Request) -> dict:
    started = time.perf_counter()
    vector = embed_query(request.app.state.http, EMBEDDING_URL, body.question)
    embedding_ms = elapsed_ms(started)
    STAGE_SECONDS.labels("embedding").observe(embedding_ms / 1000)

    started = time.perf_counter()
    titles = titles_for(body.question) if ROUTE_BY_POLICY else []
    chunks = safe_search(request.app.state.qdrant, vector, body.top_k or TOP_K, titles)
    search_ms = elapsed_ms(started)
    STAGE_SECONDS.labels("qdrant_search").observe(search_ms / 1000)

    log("retrieved", routed_to=titles, doc_ids=[c["doc_id"][:12] for c in chunks],
        scores=[c["score"] for c in chunks],
        embedding_ms=embedding_ms, search_ms=search_ms)
    return {"chunks": chunks,
            "timings_ms": {"embedding": embedding_ms, "search": search_ms}}

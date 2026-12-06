import logging
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from qdrant_client import QdrantClient

from common import config
from common.logs import log
from common.web import create_app
from services.ingestion.chunking import Chunk, chunk_document
from services.ingestion.indexing import (build_points, document_id, embed_chunks,
                                         store_points)
from services.ingestion.parsing import Page, parse_pdf
from services.ingestion.tokens import load_tokenizer, make_tokenize

EMBEDDING_URL = config.env_str("EMBEDDING_URL", "http://embedding:8000")
MAX_BYTES = config.env_int("MAX_UPLOAD_MB", 20) * 1024 * 1024
parse_lock = Lock()  # PyMuPDF is not thread safe


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.tokenize = make_tokenize(load_tokenizer())
    app.state.qdrant = QdrantClient(url=config.QDRANT_URL, timeout=30)
    app.state.http = httpx.Client(timeout=300)
    yield
    app.state.http.close()
    app.state.qdrant.close()


app = create_app("ingestion", lifespan=lifespan)


def read_upload(file: UploadFile) -> bytes:
    data = file.file.read(MAX_BYTES + 1)
    if not data:
        raise HTTPException(400, "The file is empty")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "The file is too large")
    return data


def parse_or_reject(data: bytes) -> list[Page]:
    try:
        with parse_lock:
            return parse_pdf(data)
    except Exception as exc:  # any parser or OCR failure means "bad document"
        log("parse_failed", logging.ERROR, error=repr(exc))
        raise HTTPException(422, "Could not read this PDF") from exc


def index_chunks(state, doc_id: str, title: str, chunks: list[Chunk]) -> None:
    vectors = embed_chunks(state.http, EMBEDDING_URL, title, chunks)
    points = build_points(doc_id, title, chunks, vectors)
    store_points(state.qdrant, config.collection_name(), points)


@app.post("/documents")
def add_document(request: Request, file: UploadFile = File(...),
                 title: str = Form("")) -> dict:
    data = read_upload(file)
    pages = parse_or_reject(data)
    chunks = chunk_document(pages, request.app.state.tokenize,
                            config.CHUNK_TOKENS, config.CHUNK_OVERLAP_PERCENT)
    if not chunks:
        raise HTTPException(422, "No text found in this PDF")

    doc_id = document_id(data)
    title = title.strip() or Path(file.filename or "document").stem
    index_chunks(request.app.state, doc_id, title, chunks)

    summary = {"doc_id": doc_id, "title": title, "pages": len(pages),
               "ocr_pages": sum(page.used_ocr for page in pages),
               "chunks": len(chunks)}
    log("document_indexed", **summary)
    return summary

"""The slow part of ingestion: parse, chunk, embed, store. Runs in a worker process."""
from functools import lru_cache
from pathlib import Path

import httpx
from prometheus_client import Counter
from qdrant_client import QdrantClient
from rq import get_current_job

from common import config
from common.logs import log
from services.ingestion.chunking import Chunk, chunk_document
from services.ingestion.indexing import build_points, embed_chunks, store_points
from services.ingestion.parsing import Page, parse_pdf
from services.ingestion.tokens import load_tokenizer, make_tokenize

DOCUMENTS_INDEXED = Counter("documents_indexed_total", "Documents indexed successfully")
CHUNKS_INDEXED = Counter("chunks_indexed_total", "Chunks written to Qdrant")

EMBEDDING_URL = config.env_str("EMBEDDING_URL", "http://embedding:8000")


class PermanentError(Exception):
    """The document itself is bad, so trying again would fail the same way."""


def permanent(message: str) -> PermanentError:
    """Build the error and tell RQ not to retry the job that raises it."""
    job = get_current_job()
    if job is not None:
        job.retries_left = 0
    return PermanentError(message)


# Workers have no FastAPI lifespan, so each process builds these once, on first use.
@lru_cache(maxsize=1)
def get_tokenize():
    return make_tokenize(load_tokenizer())


@lru_cache(maxsize=1)
def get_qdrant() -> QdrantClient:
    return QdrantClient(url=config.QDRANT_URL, timeout=30)


@lru_cache(maxsize=1)
def get_http() -> httpx.Client:
    return httpx.Client(timeout=300)


def read_file(path: Path) -> bytes:
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise permanent("The uploaded file is missing") from exc
    if not data:
        raise permanent("The file is empty")
    return data


def parse_or_fail(data: bytes) -> list[Page]:
    try:
        return parse_pdf(data)
    except Exception as exc:  # any parser or OCR failure means "bad document"
        raise permanent("Could not read this PDF") from exc


def chunk_or_fail(pages: list[Page]) -> list[Chunk]:
    chunks = chunk_document(pages, get_tokenize(),
                            config.CHUNK_TOKENS, config.CHUNK_OVERLAP_PERCENT)
    if not chunks:
        raise permanent("No text found in this PDF")
    return chunks


def index_chunks(doc_id: str, title: str, chunks: list[Chunk]) -> None:
    vectors = embed_chunks(get_http(), EMBEDDING_URL, title, chunks)
    points = build_points(doc_id, title, chunks, vectors)
    store_points(get_qdrant(), config.collection_name(), points)


def index_document(path: Path, doc_id: str, title: str) -> dict:
    """The queued job. Bad documents raise PermanentError; other errors are retried."""
    pages = parse_or_fail(read_file(path))
    chunks = chunk_or_fail(pages)
    index_chunks(doc_id, title, chunks)
    path.unlink(missing_ok=True)  # only reached on success, so failures stay for inspection

    summary = {"doc_id": doc_id, "title": title, "pages": len(pages),
               "ocr_pages": sum(page.used_ocr for page in pages),
               "chunks": len(chunks)}
    DOCUMENTS_INDEXED.inc()
    CHUNKS_INDEXED.inc(len(chunks))
    log("document_indexed", **summary)
    return summary

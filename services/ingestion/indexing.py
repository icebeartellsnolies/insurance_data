"""Embed chunks and store them in Qdrant."""
import hashlib
import uuid

import httpx
from qdrant_client import QdrantClient, models

from common.web import post_service
from services.ingestion.chunking import Chunk

BATCH_SIZE = 16


def document_id(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def chunk_id(doc_id: str, index: int) -> str:
    """Same file and same position always give the same ID, so re-uploads overwrite."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{doc_id}:{index}"))


def embedding_input(title: str, chunk: Chunk) -> str:
    """Chunks rarely name their own policy, so put the title and section in front."""
    return f"{title} | {chunk.section}\n{chunk.text}"


def embed_chunks(http: httpx.Client, url: str, title: str,
                 chunks: list[Chunk]) -> list[list[float]]:
    vectors = []
    for start in range(0, len(chunks), BATCH_SIZE):
        texts = [embedding_input(title, c) for c in chunks[start:start + BATCH_SIZE]]
        body = {"texts": texts, "kind": "document"}
        vectors += post_service(http, f"{url}/embed", json=body)["vectors"]
    return vectors


def ensure_collection(qdrant: QdrantClient, name: str, vector_size: int) -> None:
    if qdrant.collection_exists(name):
        return
    qdrant.create_collection(
        collection_name=name,
        vectors_config=models.VectorParams(
            size=vector_size, distance=models.Distance.COSINE),
    )


def is_indexed(qdrant: QdrantClient, collection: str, doc_id: str) -> bool:
    """True if Qdrant holds at least one chunk of this document."""
    if not qdrant.collection_exists(collection):
        return False
    same_document = models.Filter(must=[
        models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id))])
    return qdrant.count(collection, count_filter=same_document, exact=True).count > 0


def build_points(doc_id: str, title: str, chunks: list[Chunk],
                 vectors: list[list[float]]) -> list[models.PointStruct]:
    return [
        models.PointStruct(
            id=chunk_id(doc_id, chunk.index),
            vector=vector,
            payload={
                "doc_id": doc_id,
                "title": title,
                "page": chunk.page,
                "page_end": chunk.page_end,
                "section": chunk.section,
                "chunk_index": chunk.index,
                "text": chunk.text,
            },
        )
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]


def store_points(qdrant: QdrantClient, collection: str,
                 points: list[models.PointStruct]) -> None:
    ensure_collection(qdrant, collection, len(points[0].vector))
    qdrant.upsert(collection_name=collection, points=points, wait=True)

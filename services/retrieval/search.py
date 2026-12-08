"""Question -> vector -> nearest chunks."""
from itertools import chain, zip_longest
from math import ceil

import httpx
from qdrant_client import QdrantClient, models

from common.web import post_service


def embed_query(http: httpx.Client, url: str, question: str) -> list[float]:
    body = {"texts": [question], "kind": "query"}
    # Embedding a question is safe to repeat, so one retry can reach a healthy replica.
    return post_service(http, f"{url}/embed", json=body, retries=1)["vectors"][0]


def title_filter(title: str) -> models.Filter:
    match = models.MatchValue(value=title)
    return models.Filter(must=[models.FieldCondition(key="title", match=match)])


def search_once(qdrant: QdrantClient, collection: str, vector: list[float],
                limit: int, title: str | None = None) -> list[dict]:
    result = qdrant.query_points(
        collection_name=collection, query=vector, limit=limit, with_payload=True,
        query_filter=title_filter(title) if title else None)
    return [{**point.payload, "score": round(point.score, 4)} for point in result.points]


def interleave(groups: list[list[dict]], limit: int) -> list[dict]:
    """Take turns between groups, so a comparison gets text from every policy."""
    mixed = chain.from_iterable(zip_longest(*groups))
    return [chunk for chunk in mixed if chunk is not None][:limit]


def search_chunks(qdrant: QdrantClient, collection: str, vector: list[float],
                  top_k: int, titles: list[str] | None = None) -> list[dict]:
    if not qdrant.collection_exists(collection):  # nothing ingested yet
        return []
    if titles:
        per_title = ceil(top_k / len(titles))
        groups = [search_once(qdrant, collection, vector, per_title, title)
                  for title in titles]
        found = interleave(groups, top_k)
        if found:  # otherwise those titles were never uploaded
            return found
    return search_once(qdrant, collection, vector, top_k)

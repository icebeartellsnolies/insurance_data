"""Load the embedding model once and turn text into vectors."""
from fastembed import TextEmbedding

from common.config import EMBEDDING_MODEL, env_int, env_str

# nomic models are trained with these prefixes, so we add them ourselves.
PREFIXES = {"document": "search_document: ", "query": "search_query: "}


def load_model() -> TextEmbedding:
    return TextEmbedding(
        model_name=EMBEDDING_MODEL,
        cache_dir=env_str("MODEL_DIR") or None,
        threads=env_int("EMBED_THREADS", 2),
    )


def add_prefix(texts: list[str], kind: str) -> list[str]:
    return [PREFIXES[kind] + text for text in texts]


def embed_texts(model: TextEmbedding, texts: list[str], kind: str) -> list[list[float]]:
    batch_size = env_int("EMBED_BATCH_SIZE", 4)
    vectors = model.embed(add_prefix(texts, kind), batch_size=batch_size)
    return [vector.tolist() for vector in vectors]

"""Settings shared by several services. Everything comes from environment variables."""
import os


def env_str(name: str, default: str = "") -> str:
    return os.getenv(name) or default


def env_int(name: str, default: int) -> int:
    return int(env_str(name, str(default)))


def env_float(name: str, default: float) -> float:
    return float(env_str(name, str(default)))


CHUNK_TOKENS = env_int("CHUNK_TOKENS", 512)
CHUNK_OVERLAP_PERCENT = env_int("CHUNK_OVERLAP_PERCENT", 10)
EMBEDDING_MODEL = env_str("EMBEDDING_MODEL", "nomic-ai/nomic-embed-text-v1.5")
QDRANT_URL = env_str("QDRANT_URL", "http://qdrant:6333")
REDIS_URL = env_str("REDIS_URL", "redis://redis:6379/0")
UPLOAD_DIR = env_str("UPLOAD_DIR", "/uploads")
JOB_TIMEOUT_SECONDS = env_int("JOB_TIMEOUT_SECONDS", 900)


def collection_name() -> str:
    """One collection per chunking setting, so experiments never mix."""
    default = f"policies_{CHUNK_TOKENS}_{CHUNK_OVERLAP_PERCENT}"
    return env_str("COLLECTION", default)

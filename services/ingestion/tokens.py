"""The embedding model's own tokenizer, used only to measure chunk sizes."""
from tokenizers import Tokenizer

from common.config import EMBEDDING_MODEL, env_str
from services.ingestion.chunking import Tokenize


def load_tokenizer() -> Tokenizer:
    path = env_str("TOKENIZER_PATH")
    tokenizer = (Tokenizer.from_file(path) if path
                 else Tokenizer.from_pretrained(EMBEDDING_MODEL))
    tokenizer.no_truncation()  # we need every token of a long document
    tokenizer.no_padding()
    return tokenizer


def make_tokenize(tokenizer: Tokenizer) -> Tokenize:
    def tokenize(text: str) -> list[tuple[int, int]]:
        return tokenizer.encode(text, add_special_tokens=False).offsets

    return tokenize

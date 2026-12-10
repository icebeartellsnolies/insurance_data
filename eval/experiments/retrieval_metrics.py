"""Score a retrieval setting against the source pages in eval/questions.md.

Needs no LLM, so it costs no Groq tokens. For each answerable question it embeds the
question, searches one Qdrant collection (the same functions the retrieval service uses)
and checks whether the chunks come from the pages the question cites.

Qdrant and the embedding service are not published on the host, so run it inside the
Docker network, from the repo root (PowerShell):

  docker compose run --rm --no-deps --user root -e PYTHONPATH=/app `
    -v "${PWD}/eval:/app/eval" -v "${PWD}/scripts:/app/scripts" retrieval `
    python eval/experiments/retrieval_metrics.py --collection policies_512_10 --top-k 5

  ... python eval/experiments/retrieval_metrics.py --summary     (rebuild SUMMARY.md)

Each run writes eval/experiments/retrieval_<collection>_k<k>.json.
"""
import argparse
import json
import re
import statistics
import sys
import time
from datetime import date
from pathlib import Path

import httpx
from qdrant_client import QdrantClient

from common import config
from scripts.run_eval import ABSTENTION_CATEGORIES, load_questions
from services.retrieval import routing
from services.retrieval.search import embed_query, search_chunks, title_filter

EXPERIMENTS = Path(__file__).resolve().parent
EMBEDDING_URL = config.env_str("EMBEDDING_URL", "http://embedding:8000")
# Same switch the retrieval service reads, so routing matches production.
ROUTE_BY_POLICY = config.env_str("ROUTE_BY_POLICY", "true").lower() == "true"

# Labels used in the Source column of eval/questions.md.
LABELS = {"DAT": routing.DOMESTIC, "CS": routing.INTERNATIONAL, "Home": routing.HOME,
          "Motor": routing.MOTOR, "PA": routing.ACCIDENT}
LABEL = re.compile(r"^(DAT|CS|Home|Motor|PA)\b")
PAGES = re.compile(r"\bp\.(\d+)(?:\s+to\s+p\.(\d+))?")

Target = tuple[str, set[int]]  # (document title, pages that hold the answer)


def parse_source(source: str) -> list[Target]:
    """'DAT p.8; CS p.4 to p.5 (benefit 6)' -> [(domestic title, {8}), (international title, {4, 5})]."""
    targets = []
    for segment in source.split(";"):
        label = LABEL.match(segment.strip())
        pages = {page for first, last in PAGES.findall(segment)
                 for page in range(int(first), int(last or first) + 1)}
        if label and pages:
            targets.append((LABELS[label.group(1)], pages))
    return targets


def covers(chunk: dict, target: Target) -> bool:
    title, pages = target
    return chunk["title"] == title and any(
        page in pages for page in range(chunk["page"], chunk["page_end"] + 1))


def score_question(chunks: list[dict], targets: list[Target]) -> dict:
    relevant = [any(covers(chunk, target) for target in targets) for chunk in chunks]
    found = [any(covers(chunk, target) for chunk in chunks) for target in targets]
    first_rank = next((rank for rank, hit in enumerate(relevant, start=1) if hit), None)
    return {"recall": sum(found) / len(targets),
            "precision": sum(relevant) / len(chunks) if chunks else 0.0,
            "mrr": 1 / first_rank if first_rank else 0.0}


def ask_one(qdrant: QdrantClient, http: httpx.Client, collection: str,
            question: dict, top_k: int) -> dict:
    started = time.perf_counter()
    vector = embed_query(http, EMBEDDING_URL, question["question"])
    embed_ms = (time.perf_counter() - started) * 1000

    started = time.perf_counter()
    titles = routing.titles_for(question["question"]) if ROUTE_BY_POLICY else []
    chunks = search_chunks(qdrant, collection, vector, top_k, titles)
    search_ms = (time.perf_counter() - started) * 1000

    row = score_question(chunks, parse_source(question["source"]))
    row.update(id=question["id"], embed_ms=embed_ms, search_ms=search_ms,
               context_tokens=sum(len(chunk["text"]) for chunk in chunks) // 4)
    return row


def chunks_per_document(qdrant: QdrantClient, collection: str) -> dict:
    counts = {title: qdrant.count(collection, count_filter=title_filter(title), exact=True).count
              for title in LABELS.values()}
    return {"total": qdrant.count(collection, exact=True).count, **counts}


def average(rows: list[dict], key: str, digits: int = 3) -> float:
    return round(statistics.fmean(row[key] for row in rows), digits)


def run(collection: str, top_k: int) -> dict:
    qdrant = QdrantClient(url=config.QDRANT_URL, timeout=30)
    if not qdrant.collection_exists(collection):
        raise SystemExit(f"Collection {collection} does not exist. Ingest with the matching "
                         "CHUNK_TOKENS and CHUNK_OVERLAP_PERCENT first.")
    questions = [q for q in load_questions()
                 if q["category"] not in ABSTENTION_CATEGORIES and parse_source(q["source"])]
    with httpx.Client(timeout=30) as http:
        embed_query(http, EMBEDDING_URL, "warm up")  # the first call loads the model
        rows = [ask_one(qdrant, http, collection, q, top_k) for q in questions]
    return {
        "command": " ".join(sys.argv),
        "date": date.today().isoformat(),
        "collection": collection,
        "top_k": top_k,
        "route_by_policy": ROUTE_BY_POLICY,
        "chunks_in_collection": chunks_per_document(qdrant, collection),
        "questions_scored": len(rows),
        "metrics": {"recall": average(rows, "recall"), "precision": average(rows, "precision"),
                    "mrr": average(rows, "mrr"), "embed_ms": average(rows, "embed_ms", 1),
                    "search_ms": average(rows, "search_ms", 1),
                    "context_tokens": round(average(rows, "context_tokens", 0))},
        "per_question": rows,
    }


def write_summary() -> None:
    runs = sorted((json.loads(path.read_text(encoding="utf-8"))
                   for path in EXPERIMENTS.glob("retrieval_*.json")),
                  key=lambda r: (r["collection"], r["top_k"]))
    lines = ["# Retrieval experiments", "",
             "Measured on answerable questions only. Context tokens are estimated (4 characters a token).", "",
             "| Collection | Top-k | Chunks stored | Questions | Recall | Precision | MRR "
             "| Embed ms | Search ms | Context tokens | Date |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        m = r["metrics"]
        lines.append(f"| {r['collection']} | {r['top_k']} | {r['chunks_in_collection']['total']} "
                     f"| {r['questions_scored']} | {m['recall']} | {m['precision']} | {m['mrr']} "
                     f"| {m['embed_ms']} | {m['search_ms']} | {m['context_tokens']} | {r['date']} |")
    (EXPERIMENTS / "SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--collection", help="for example policies_512_10")
    parser.add_argument("--top-k", type=int, help="chunks to fetch per question (1 to 20)")
    parser.add_argument("--summary", action="store_true", help="rebuild SUMMARY.md and exit")
    args = parser.parse_args(argv)
    if args.summary:
        write_summary()
        return 0
    if not args.collection or not args.top_k:
        parser.error("--collection and --top-k are required")
    result = run(args.collection, args.top_k)
    path = EXPERIMENTS / f"retrieval_{args.collection}_k{args.top_k}.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"{path.name}: {json.dumps(result['metrics'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

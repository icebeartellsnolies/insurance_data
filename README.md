# Insurance policy RAG

Answers questions about insurance policy wordings (PDFs in `data/`) and cites the
document and page for each claim. It runs as five small services plus Qdrant,
all started with Docker Compose.

```
client -> gateway -> retrieval -> embedding, Qdrant
                  -> generation -> Groq LLM
        gateway -> ingestion -> embedding, Qdrant   (PDF upload)
```

| Service | Job |
|---|---|
| gateway | The only public endpoint (port 8080). `POST /query`, `POST /documents`, `GET /health` |
| ingestion | Parse PDFs (OCR for scanned pages), chunk, embed, store in Qdrant |
| embedding | Turns text into vectors (`nomic-ai/nomic-embed-text-v1.5`) |
| retrieval | Embeds the question and searches Qdrant, optionally only the policy named in it |
| generation | Builds the prompt, calls the LLM, abstains when the evidence is weak |
| qdrant | Vector database (volume `qdrant_data`) |

## Requirements

- Docker Desktop (or Docker Engine) with Compose v2 and about 8 GB of RAM for the containers
- A [Groq](https://console.groq.com) API key
- Python 3.11 only if you want to run the helper scripts or the tests

## Install and run

```bash
cp .env.example .env          # then put your key in GROQ_API_KEY
docker compose build embedding   # build one image at a time on a flaky network
docker compose build ingestion
docker compose build retrieval
docker compose build generation
docker compose build gateway
docker compose up -d
curl http://localhost:8080/health
```

`docker compose build` with no service name also works on a stable connection.
The first build downloads the embedding model and OCR data into the images, so
it takes a while; later builds use the cache.

Never run `docker compose config` without `--quiet`: it prints the API key.

## Load the policies and ask questions

Run these from the repo root. They need `httpx` (`pip install httpx`).

```bash
python -m scripts.ingest      # uploads every PDF in data/ through the gateway
python -m scripts.ask         # asks 10 sample questions
```

Both take `--url` (default `http://localhost:8080`). `ask` pauses between
questions and retries when the LLM is busy, because the free Groq tier allows
about 8,000 tokens a minute.

Or call the API directly:

```bash
curl -X POST http://localhost:8080/query \
  -H "Content-Type: application/json" \
  -d '{"question": "Does home insurance cover theft? What conditions apply?"}'

curl -X POST http://localhost:8080/documents -F "file=@data/Home-Insurance-Policy-Wording.pdf"
```

A query response contains `answer`, `abstained`, `sources` (the retrieved
passages with title, page and score), `top_score`, `timings_ms`, `usage` and
`request_id`.

## Behaviour worth knowing

- **Abstention:** if the best retrieved passage scores below `MIN_SCORE` the
  answer is "I don't have enough information" and no LLM call is made. The model
  is also told to abstain when the passages do not answer the question.
- **LLM failures:** generation retries 429, 5xx and timeouts up to
  `LLM_MAX_ATTEMPTS` times (default 3) with exponential backoff, honouring
  `Retry-After`, inside `LLM_TOTAL_BUDGET_SECONDS` (default 45). If it still
  fails the caller gets a 503 with a clear message.
- **Citations:** answers cite `[document title, page N]`. After the model replies,
  the generation service tidies the citations: full-width brackets and non-breaking
  hyphens become plain ones, section names are removed, combined citations are split,
  and a missing space before a bracket is added. A citation to a document or page that
  was not retrieved is removed and logged (`citations_dropped`). `sources` in the
  response lists only the chunks the answer cites (all retrieved chunks if it cites none).

## Configuration

Set in `.env` (see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `GROQ_API_KEY` | required | Only the generation service receives it |
| `LLM_MODEL` | `openai/gpt-oss-120b` | Any Groq chat model |
| `LLM_REASONING_EFFORT` | `low` | Reasoning models only; leave empty for others |
| `CHUNK_TOKENS`, `CHUNK_OVERLAP_PERCENT` | 512, 10 | Chunking; each setting gets its own Qdrant collection |
| `TOP_K` | 10 | Passages retrieved per question |
| `ROUTE_BY_POLICY` | `true` | Search only the policy named in the question |
| `MIN_SCORE` | 0.55 | Abstain below this best score |
| `EMBED_THREADS`, `EMBED_BATCH_SIZE` | 4, 4 | Lower the batch if memory runs out |

## Tests

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt     # Windows
python -m pytest -q
```

## Troubleshooting

- **`SSL record layer failure` or `bad record MAC` during build:** the network
  is dropping HTTPS connections. The Dockerfiles retry downloads; build one
  service at a time and re-run the build if it still fails.
- **Out of memory while ingesting:** lower `EMBED_BATCH_SIZE`, and give Docker
  more memory (on Windows, `memory=` in `%UserProfile%\.wslconfig`).
- **Repeated 429 from `ask`:** wait a minute and rerun; the free tier is the limit.
- **Reset the database:** `docker compose down -v` removes the Qdrant volume.

# Insurance policy RAG

Answers questions about insurance policy wordings (PDFs in `data/`) and cites the
document and page for each claim. It runs as five small services, background ingestion
workers, Redis, Qdrant and a monitoring stack, all started with Docker Compose.

![Architecture: online and offline paths](docs/architecture.png)

The monitoring stack, drawn separately: [docs/architecture-monitoring.png](docs/architecture-monitoring.png).
Diagram sources are `docs/architecture.mmd` and `docs/architecture-monitoring.mmd`.

| Service | Job |
|---|---|
| traefik | Load balancer. Publishes port 8080 and spreads requests over the gateway replicas |
| gateway | The only public API. `POST /query`, `POST /documents`, `GET /documents/{job_id}`, `GET /health` |
| ingestion | Accepts PDF uploads, skips files already indexed, queues a job, reports job status |
| ingestion-worker | Two copies of the ingestion image that run the jobs: parse (OCR for scanned pages), chunk, embed, store in Qdrant |
| redis | The job queue (volume `redis_data`) |
| embedding | Turns text into vectors (`nomic-ai/nomic-embed-text-v1.5`) |
| retrieval | Embeds the question and searches Qdrant, optionally only the policy named in it |
| generation | Builds the prompt, calls the LLM, abstains when the evidence is weak |
| qdrant | Vector database, one node (volume `qdrant_data`) |
| prometheus, grafana, loki, alloy and exporters | Metrics, dashboards and central logs (see [Monitoring and logs](#monitoring-and-logs)) |

The `uploads` volume holds each file until a worker has indexed it.

## Requirements

- Docker Desktop (or Docker Engine) with Compose v2, and about 8 GB of RAM for the containers (12 GB to run the 4-replica load tests)
- A [Groq](https://console.groq.com) API key
- Python 3.11 or newer with `httpx` (`pip install httpx`), only for the helper scripts

## Install and deploy

1. Create your settings file and put your Groq key in it. Every other setting has a default.

   ```bash
   cp .env.example .env          # PowerShell: Copy-Item .env.example .env
   # open .env and set GROQ_API_KEY=<your key>
   ```

2. Build and start everything:

   ```bash
   docker compose up --build -d
   ```

   The first build downloads the embedding model and the OCR data into the images, so it
   takes a while (<BUILD_MINUTES> minutes on the test machine). Later builds use the cache.
   If the network drops during the build (`SSL record layer failure` or `bad record MAC`),
   run the same command again: finished layers are not rebuilt.

3. Check that everything is up:

   ```bash
   docker compose ps                   # every service running; (healthy) where a health check exists
   curl http://localhost:8080/health   # {"status":"ok","services":{"retrieval":true,"generation":true,"ingestion":true}}
   ```

   The ingestion workers have no health check (they serve no API). Only port 8080 (gateway,
   through Traefik) is published to the network. Grafana (3000) and Prometheus (9090) listen on
   `127.0.0.1` only. The other services are reachable only inside the Docker network; each one
   serves `GET /health`.

4. Load the policies and ask questions:

   ```bash
   python -m scripts.ingest        # uploads every PDF in data/, then waits for the workers
   python -m scripts.smoke_test    # health, one answered question, one refused question
   python -m scripts.ask           # asks 10 sample questions
   ```

   All three take `--url` (default `http://localhost:8080`) and run from the repo root. `ask`
   pauses between questions and retries when the LLM is busy, because the free Groq tier
   allows about 8,000 tokens a minute.

Never run `docker compose config` without `--quiet`: it prints the API key.

## API

The full reference (every field and status code) is in [docs/api.md](docs/api.md). In short:

```bash
curl -X POST http://localhost:8080/query \
  -H "Content-Type: application/json" \
  -d '{"question": "Does home insurance cover theft? What conditions apply?"}'

curl -X POST http://localhost:8080/documents -F "file=@data/Home-Insurance-Policy-Wording.pdf"
# {"job_id": "<sha256>", "doc_id": "<sha256>", "status": "already_indexed"}   (or "queued" for a new file)

curl http://localhost:8080/documents/<job_id>
# {"job_id": "...", "status": "done", "summary": {"doc_id": "...", "title": "...", "pages": N, "ocr_pages": M, "chunks": K}}
```

Example answer to the first request (the passage text is shortened here):

```json
{
  "answer": "Home insurance does provide coverage for loss or damage caused by theft – specifically loss or damage “by theft consequent upon actual forcible and violent entry upon the said premises or committed by any person or persons (other than employees) feloniously concealed thereon” [Home Insurance Policy, page 12]。  \n\nHowever, that coverage is subject to a number of conditions and exclusions:  \n\n* The loss must arise from a forcible and violent entry; theft by the insured’s family, staff, domestic servants or any person lawfully on the premises is excluded [Home Insurance Policy, page 12]。  \n* The policy does not cover loss or damage that is directly or indirectly caused by any of the listed large-scale occurrences (war, invasion, act of foreign enemies, civil war, mutiny, civil commotion, terrorism, etc.) [Home Insurance Policy, pages 7-8]。  \n* The insured must prove that the loss was not caused by, or connected with, any of those excluded occurrences; otherwise the insurer may deny the claim [Home Insurance Policy, pages 7-8]。  \n* The amount payable is limited to the market value of the property at the time of loss (excluding profit) and to the net cost of repairing the damage, subject to per-item limits in the schedule and an overall cap of five percent of the total sum insured for any one period [Home Insurance Policy, page 12]。  \n* No claim will be paid for loss or damage arising while the premises are unoccupied for more than 30 consecutive days unless the insurer’s written consent and any required additional premium have been obtained [Home Insurance Policy, pages 12-13]。  \n* The policy also excludes loss or damage to certain items (medals, coins, curiosities, sculptures, manuscripts, rare books, plans, patterns, models, moulds, designs, deeds, bonds, bills of exchange, promissory notes, money, securities, stamps, documents of title or business books) unless they are specifically included in the schedule [Home Insurance Policy, pages 12-13]。  \n\nThus, theft is covered, but only when it results from a forcible, violent break-in by an unauthorised outsider, and the claim must satisfy the above exclusions, proof requirements, and monetary limits.",
  "abstained": false,
  "sources": [
    {
      "doc_id": "8d2a051fcdd9761e7e63652d6b16740b026e6217d477a2b9cc94dfac2b6375f3",
      "title": "Home Insurance Policy",
      "page": 7,
      "page_end": 8,
      "section": "SPECIAL CONDITIONS APPLICABLE T0 THIS EXTENSION",
      "score": 0.7774,
      "text": "ii) only combustion shall include any self-sustaining process of nuclear fission. ' , IL This insurance does not cover a..."
    },
    {
      "doc_id": "8d2a051fcdd9761e7e63652d6b16740b026e6217d477a2b9cc94dfac2b6375f3",
      "title": "Home Insurance Policy",
      "page": 12,
      "page_end": 12,
      "section": "BURGLARY AND HOUSE BREAKING ENDORSEMENT",
      "score": 0.7681,
      "text": "ENDORSEMENT _ Attached to and forming part of Peakey Dh,SS If at any time during the Period of Insurance stated in the S..."
    }
  ],
  "usage": {
    "queue_time": 0.005695846,
    "prompt_tokens": 5659,
    "prompt_time": 0.333000694,
    "completion_tokens": 508,
    "completion_time": 1.063123239,
    "total_tokens": 6167,
    "total_time": 1.396123933,
    "completion_tokens_details": {
      "reasoning_tokens": 16
    }
  },
  "model": "openai/gpt-oss-120b",
  "top_score": 0.7825,
  "timings_ms": {
    "embedding": 474.3,
    "search": 18.0,
    "retrieval": 500.7,
    "generation": 1779.8,
    "total": 2280.5
  },
  "request_id": "9f3c816edd96432183e272f812d3666e"
}
```

A query response contains `answer`, `abstained`, `sources` (the cited passages with title,
page and score), `top_score`, `timings_ms`, `usage`, `model` and `request_id`.

## Dataset

Five policy wordings from UBL Insurers, in `data/`. The titles are the ones the system stores and routes by.

| File | Title in the system | Pages | Kind |
|---|---|---|---|
| `Domestic-Air-Travel-Policy-Wording.pdf` | Domestic Air Travel Insurance Policy | 19 | text |
| `Policy-Wording-ScheduleEx.-Countries.pdf` | International Travel Insurance Policy | 23 | text |
| `Home-Insurance-Policy-Wording.pdf` | Home Insurance Policy | 14 | scanned |
| `Motor-Insurance-Policy-Wording.pdf` | Motor Insurance Policy (Private Car) | 3 | scanned |
| `Personal-Accident-Insurance-Policy-Wording.pdf` | Personal Accident Insurance Policy | 3 | scanned |

The Home, Motor and Personal Accident files are scans (no text layer), so every page of them is read
with OCR (Tesseract, 300 DPI) during ingestion. OCR can misread characters; the evaluation questions
for these files (Q51 to Q65) were checked against the page images. Indexed with the default settings
(512-token chunks, 10% overlap) the five files give 72 chunks.

## Evaluation questions

[eval/questions.md](eval/questions.md) holds 65 questions with reference answers and the source page of
each: simple factual (15), exclusions and limitations (5), complex and conditional (10),
cross-document reasoning (10), questions on the scanned policies (15), unanswerable (5, the system
must abstain) and irrelevant (5, it must abstain). Sample rows:

| ID | Category | Question | Reference answer | Source |
|---|---|---|---|---|
| Q01 | Simple factual | What is the maximum duration of one covered trip under the domestic air travel policy? | 7 days | DAT p.1 (Cover trip) |
| Q09 | Simple factual | How much can the company advance after loss of a credit card abroad, and within how many days must it be repaid? | Up to USD 1,000, repaid within 45 days | CS p.3 (benefit 2) |
| Q41 | Unanswerable | What is the premium for a 7-day domestic air travel policy? | Not stated in the policy. The answer must be an abstention | DAT |
| Q51 | Scanned policy | What is the most the company pays to protect and tow a disabled car to the nearest repairer after a covered loss? | Rs. 500 per accident | Motor p.1, Section 1 cl.3 |

The scripts and results are in the repo; nothing here is a score.

```bash
python -m scripts.run_eval answers   # ask every question through the gateway
python -m scripts.run_eval judge     # score the answers with Groq as the judge
python -m scripts.run_eval report    # write eval/results/summary.md
```

Each step resumes where it stopped. A full run uses a lot of Groq tokens (about 5,000 per answer), so
on the free daily limit it takes more than one day. Results: [eval/results/](eval/results/)
(`summary.md`, `answers.jsonl`, `judgments.jsonl`, `manual_review.md`).

## Scaling and load tests

Start N copies of the stateless services. Always pass every flag: a partial `up` resets the
replica counts of the services you leave out.

```bash
docker compose up -d --scale gateway=2 --scale retrieval=2 --scale embedding=2 \
  --scale generation=2 --scale ingestion-worker=2
```

Traefik spreads requests over the gateway replicas; the other services find their replicas
through Docker's DNS. More about limits and replica failure tests: [docs/scaling.md](docs/scaling.md).

Load tests use a **mock LLM** (`LLM_MODE=mock` in `.env`), because the free Groq limit
(200,000 tokens a day) would be used up in minutes. The mock waits 1.5 s and returns a fixed
answer, so the results measure the system, not Groq. Rules and setup: [docs/load-testing.md](docs/load-testing.md).

```bash
pip install -r loadtest/requirements.txt
python -m loadtest.run_matrix     # 1, 2, 4 replicas x 1, 10, 25, 50, 100 users (about 1 hour)
python -m loadtest.plot           # graphs and tables
```

Results (Locust files, resource samples, graphs, summary): [loadtest/](loadtest/), start at
[loadtest/results/SUMMARY.md](loadtest/results/SUMMARY.md). Retrieval experiments (chunk size,
overlap, top-k): [eval/experiments/](eval/experiments/SUMMARY.md). Remove `LLM_MODE=mock`
from `.env` and recreate the generation service afterwards.

## Monitoring and logs

**Live Grafana: <LIVE_URL>** (login: `viewer`; the password is in the submission). The address
comes from a Cloudflare quick tunnel on the author's laptop: it changes when the tunnel
restarts and works only while the laptop and the stack are running.

Four dashboards, provisioned from files in `monitoring/grafana/dashboards/`:

| Dashboard | Shows |
|---|---|
| Overview | Requests per second, latency P50/P95/P99, error rate, LLM tokens per minute, gateway logs |
| Pipeline stages and LLM cost | P95 time in embedding, Qdrant search and the LLM; tokens per minute; estimated LLM cost; ingestion throughput; error rate by stage |
| Resources and Qdrant | CPU and memory per service, ingestion queue depth, Qdrant vectors stored, query latency and requests per second |
| Logs | Errors and LLM failures, retrieval and abstention decisions, and one request followed across services by its request ID |

Every service logs one JSON line per event; Alloy ships them to Loki. Three alerts (high P95
latency, high error rate, service down) are defined in `monitoring/alerts.yml`. Details and the
alert tests: [docs/monitoring.md](docs/monitoring.md).

On your own machine Grafana is at <http://127.0.0.1:3000>. Its admin password is `admin` until
you change it. Before exposing it, set one and create the read-only login:

```bash
# put GRAFANA_ADMIN_PASSWORD=<new password> in .env, then:
docker compose up -d grafana
docker compose exec grafana grafana cli admin reset-admin-password <new password>
python -m scripts.grafana_access create-viewer    # asks for the admin password, prints the viewer login
```

Setting `GRAFANA_ADMIN_PASSWORD` alone only works the first time Grafana starts with an empty
volume; the `reset-admin-password` command changes an existing one. To publish it for a short time:
`cloudflared tunnel --url http://127.0.0.1:3000`, then
`python -m scripts.grafana_access check --url <the address it prints>`.

## Failure tests

Seven failure scenarios (replica failure, Qdrant down, LLM unavailable, invalid and duplicate
documents, high load, no relevant context), each with command, expected and actual result:
[docs/failure_tests.md](docs/failure_tests.md).

## Behaviour worth knowing

- **Ingestion:** an upload returns at once with a job ID. Workers process jobs in
  the background; `GET /documents/{job_id}` reports `queued`, `running`, `done` (with page,
  OCR and chunk counts) or `failed` (with a short error). The job ID is the SHA-256 of the
  file, so uploading a file that is already indexed returns `already_indexed` and does no
  work, and uploading it twice while it is queued gives one job. A transient failure
  (embedding service or Qdrant down) is retried up to 3 attempts in all, waiting 10 s and
  then 30 s. A corrupt, empty or textless PDF fails at once without retries. If a worker is
  killed, its job is re-queued after about `JOB_TIMEOUT_SECONDS` plus two minutes.
- **Qdrant:** one node, one shard, no replica. Sharding and replication are not configured, so if Qdrant stops, questions fail with a clear 503 until it is back (the data is on the `qdrant_data` volume).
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
| `REDIS_URL` | `redis://redis:6379/0` | Where the queue lives |
| `UPLOAD_DIR` | `/uploads` | Shared folder for uploaded files |
| `JOB_TIMEOUT_SECONDS` | 900 | Longest one document may take before its job is stopped |
| `GRAFANA_ADMIN_PASSWORD` | `admin` | Grafana admin password. Only read when Grafana starts with an empty volume (see Monitoring and logs) |
| `LLM_MODE` | `live` | `mock` answers with a fixed text after a short wait and never calls Groq. For load tests only |
| `LLM_MOCK_LATENCY_SECONDS` | 1.5 | The mock's wait |

## Tests

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt     # Windows
python -m pytest -q
```

## Troubleshooting

- **`SSL record layer failure` or `bad record MAC` during build:** the network
  is dropping HTTPS connections. The Dockerfiles retry downloads; run
  `docker compose up --build -d` again (finished layers are cached), or build one service at a time with `docker compose build <service>`.
- **Out of memory while ingesting:** lower `EMBED_BATCH_SIZE`, and give Docker
  more memory (on Windows, `memory=` in `%UserProfile%\.wslconfig`).
- **Repeated 429 from `ask`:** wait a minute and rerun; the free tier is the limit.
- **A document shows `failed`:** read the `error` in `GET /documents/<job_id>`. "Could not read
  this PDF" and "No text found" are permanent: fix the file. An embedding or Qdrant error was
  retried 3 times: check those services (`docker compose logs ingestion-worker`) and upload again.
- **`port is already allocated`:** something else uses 8080, 3000 or 9090. Stop it, or stop another copy of this stack (`docker compose down`).
- **`failed to connect to the docker API`:** Docker Desktop is not running. Start it and wait until it reports running.
- **Grafana still accepts `admin` / `admin` after setting `GRAFANA_ADMIN_PASSWORD`:** the variable only counts for a new Grafana volume. Run the `reset-admin-password` command from the Monitoring section.
- **Reset the database:** `docker compose down -v` removes the Qdrant, Redis and uploads volumes.

# API reference

Clients talk only to the **gateway**, published on port 8080 through Traefik, which balances requests across the gateway replicas. Bodies are JSON, except uploads (multipart form). Errors are `{"detail": "<message>"}`.

Every response carries an `X-Request-ID` header. Send your own `X-Request-ID` (up to 64 characters) to follow a request through the logs: the same ID appears in the gateway, retrieval, embedding and generation logs (Grafana, Logs dashboard).

## POST /query

Ask a question about the policies.

Request body:

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `question` | string | yes | 3 to 1000 characters |
| `top_k` | integer | no | passages to retrieve, 1 to 20. Default: the `TOP_K` setting (10) |

```bash
curl -X POST http://localhost:8080/query \
  -H "Content-Type: application/json" \
  -d '{"question": "Does home insurance cover theft? What conditions apply?"}'
```

Response (200):

| Field | Type | Meaning |
| --- | --- | --- |
| `answer` | string | The answer, with citations such as `[Home Insurance Policy, page 3]`. When `abstained` is true it is `I don't have enough information` |
| `abstained` | boolean | True when the system declined to answer |
| `sources` | list | The passages the answer cites (all retrieved passages if it cites none). Empty when abstained |
| `sources[].doc_id` | string | SHA-256 of the source PDF |
| `sources[].title` | string | Policy title |
| `sources[].page`, `sources[].page_end` | integer | First and last page of the passage |
| `sources[].section` | string | Nearest heading above the passage |
| `sources[].score` | number | Cosine similarity to the question |
| `sources[].text` | string | The passage text |
| `top_score` | number | Best similarity among all retrieved passages. Below `MIN_SCORE` (0.55) the system abstains without calling the LLM |
| `timings_ms` | object | `embedding`, `search` (inside retrieval), `retrieval`, `generation`, `total`, all in milliseconds |
| `usage` | object | Token counts from the LLM (`prompt_tokens`, `completion_tokens`, `total_tokens`). Empty when no LLM call was made |
| `model` | string | The LLM that answered |
| `request_id` | string | The request's ID, as in the `X-Request-ID` header |

Status codes:

| Code | When |
| --- | --- |
| 200 | Answered or abstained |
| 422 | Invalid body (question too short or too long, `top_k` out of range) |
| 429 | The LLM's rate limit was reached. Try again shortly |
| 502 | The LLM API is unreachable or returned an error |
| 503 | The vector database or the LLM service is unavailable, or a service cannot be reached |
| 504 | A service or the LLM timed out |

## POST /documents

Upload a PDF for indexing. Indexing runs in the background; the call returns at once.

Multipart form fields:

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `file` | file | yes | the PDF, up to 20 MB |
| `title` | string | no | policy title. Default: the file name without its extension |

```bash
curl -X POST http://localhost:8080/documents -F "file=@data/Home-Insurance-Policy-Wording.pdf"
```

Response:

| Field | Type | Meaning |
| --- | --- | --- |
| `job_id` | string | Use it with `GET /documents/{job_id}`. It equals `doc_id` |
| `doc_id` | string | SHA-256 of the file's bytes |
| `status` | string | `queued` or `running` (a job for this file is already waiting or running: no second job is made), or `already_indexed` |

| Code | When |
| --- | --- |
| 200 | The request was accepted. Read `status`: `queued` or `running` means a job exists, `already_indexed` means nothing was done. (The internal ingestion service answers 202 for a queued job; the gateway passes the body on with 200.) |
| 400 | The file is empty |
| 413 | The file is larger than 20 MB |
| 422 | The `file` field is missing |
| 503 | The ingestion service is unavailable |

## GET /documents/{job_id}

Report on an indexing job.

| Field | Type | Present | Meaning |
| --- | --- | --- | --- |
| `job_id` | string | always | The job ID |
| `status` | string | always | `queued`, `running`, `done` or `failed` |
| `summary` | object | when `done` | `doc_id`, `title`, `pages`, `ocr_pages`, `chunks` |
| `error` | string | when `failed` | Short reason, for example `Could not read this PDF`. A temporary failure (embedding service or Qdrant down) is retried up to 3 attempts in all, 10 s and then 30 s apart, before it shows as `failed` |

| Code | When |
| --- | --- |
| 200 | The job exists |
| 404 | Unknown job. Finished jobs are kept for 24 hours |

## GET /health

Healthy when the query path works. The ingestion service is reported, not required.

```json
{"status": "ok", "services": {"retrieval": true, "generation": true, "ingestion": true}}
```

Returns 503 with the same service map in `detail` when retrieval or generation is down.

## GET /metrics

Prometheus metrics in text format (requests, latency, pipeline stage times, LLM tokens). Through port 8080 it reaches one gateway replica; Prometheus scrapes every replica directly.

## Internal services

These are reachable only inside the Docker network. They are listed because the gateway and the workers call them, and each one also serves `GET /health` and `GET /metrics`.

| Service | Endpoint | Request | Response |
| --- | --- | --- | --- |
| retrieval | `POST /retrieve` | `question`, optional `top_k` | `chunks` (each has `doc_id`, `title`, `page`, `page_end`, `section`, `chunk_index`, `text`, `score`) and `timings_ms` (`embedding`, `search`) |
| generation | `POST /generate` | `question`, `chunks` | `answer`, `abstained`, `sources`, `usage`, `model` |
| embedding | `POST /embed` | `texts` (1 to 64 strings), `kind` (`query` or `document`) | `vectors` |
| ingestion | `POST /documents`, `GET /documents/{job_id}` | as above | as above |

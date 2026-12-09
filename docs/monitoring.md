# Monitoring and logging (Phase 4)

## What is running

`compose.monitoring.yml`, included from `docker-compose.yml`:

- **Prometheus** scrapes every replica of gateway, retrieval, embedding, generation and ingestion (Docker DNS, `dns_sd_configs`), the ingestion workers (port 9100), Qdrant, Redis, and the Docker-stats exporter.
- **Grafana** loads four dashboards from files in `monitoring/grafana/dashboards/`: Overview, Pipeline stages and LLM cost, Resources and Qdrant, Logs.
- **Loki** stores logs. **Alloy** reads each container's stdout and sends it to Loki, with `level` as a label and `request_id` searchable inside the JSON.
- **Docker-stats exporter** reports CPU and memory for each container, labelled by Compose service. It reads the Docker API through **docker-socket-proxy**, which allows only container list, stats, logs, events and network reads, and refuses writes (checked: a create request returns 403). Alloy and Traefik also go through the proxy. Only the proxy mounts the Docker socket, read-only.
- **redis-exporter** reports the ingestion queue length (`rq:queue:default`).

## Coverage of the assignment's metrics (section 6)

| Metric | Where |
| --- | --- |
| Request throughput | `http_requests_total`, Overview |
| End-to-end latency, P50/P95/P99 | `http_request_duration_seconds`, Overview |
| Embedding / retrieval / LLM latency | `stage_duration_seconds{stage=...}`, Pipeline dashboard |
| Error rate | `http_requests_total{status=~"5.."}`, Overview and Pipeline |
| CPU and memory per service | `container_cpu_percent`, `container_memory_bytes`, Resources dashboard |
| Token consumption | `llm_tokens_total{type=input|output}`, Overview and Pipeline |
| Ingestion throughput | `documents_indexed_total`, `chunks_indexed_total`, Pipeline dashboard |
| Qdrant statistics | `collections_vector_total`, `rest_responses_duration_seconds`, Resources dashboard |
| LLM API cost (estimate) | `llm_cost_usd_estimate_total`, from `LLM_PRICE_*_PER_MTOK` |

## Logs

Each service writes one JSON line per event with `time`, `service`, `request_id`, `message`, and the event fields (durations, retrieved document IDs, scores, errors). Upstream LLM error bodies are redacted for the API key before logging (`services/generation/llm.py`, `redact`).

Checked: one question's request ID appears in gateway, retrieval, embedding and generation logs in Loki.

## Alerts

Three rules in `monitoring/alerts.yml`, each with `for: 5m`:

| Alert | Condition |
| --- | --- |
| HighP95Latency | P95 request latency over 5 min above 5 s, per service |
| HighErrorRate | 5xx share over 5 min above 5%, per service |
| ServiceDown | a target reports `up == 0`, or a service has no replica left |

### Alert tests

Times are from the local clock during the session.

| Test | Fault | Result |
| --- | --- | --- |
| ServiceDown | Stopped all generation replicas | Pending at once; firing about 270 s later. Cleared after restarting generation. |
| HighErrorRate | Stopped Qdrant for about 6 min, so every question returned 503 | Firing by about 12:51, after the 5-minute window. Cleared after Qdrant restarted and the window passed (no alerts at 13:01). |
| HighP95Latency | Throttled both embedding replicas to 0.01 CPU and sent questions for 9 min | Firing at 13:20. Also fired HighErrorRate and ServiceDown, because the throttled replicas timed out and failed their health scrape. Restored to 4 CPUs afterwards. |

Pausing one embedding replica (`docker pause`) did not trigger the latency alert: retrieval kept reusing connections to the running replica, so requests were fast.

## Ingestion and cost checks

- Uploaded a 3-page test PDF. The job finished as `done`, and the counters read `documents_indexed_total = 1` and `chunks_indexed_total = 1`.
- LLM cost is an estimate. It reads $0 until `LLM_PRICE_INPUT_PER_MTOK` and `LLM_PRICE_OUTPUT_PER_MTOK` are set from the Groq pricing page.

## Memory

At idle, all containers together use about 3.15 GiB of the 7.58 GiB Docker has. The sum of the container limits is larger than that. Peak use under load is measured in the Phase 7 load tests.

## Known limits

- Container CPU and memory come from the Docker API, not from cgroups, so cAdvisor (which could not read container cgroups on Docker Desktop) was not used.
- Rate limits for Groq are per process, so with two generation replicas each one gets half the configured budget. Set `LLM_TOKENS_PER_MINUTE` per replica.
- Alerts are shown in Prometheus and Grafana. No notification channel (email, chat) is configured.
- `docker pause` does not reliably reach a replica through connection reuse. Use `docker stop` to test replica failure.
- Loki 3.5.0 logged "negative structured metadata" errors for some lines. Upgrading to 3.5.8 removed them.

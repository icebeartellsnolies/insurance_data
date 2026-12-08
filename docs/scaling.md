# Scaling and resilience (Phase 3)

Branch: `feat/scaling` (starts from `main` at `f03d003`, which includes Phase 2).
Host: 12 CPUs, Docker Desktop memory 7.583 GiB.

## 1. CPU and memory limits

### How the numbers were measured

`docker stats --no-stream` sampled every 5 seconds, saved to:

- `docs/stats_baseline.txt`: 24 samples (about 2 minutes) with 20 question requests sent. The Groq LLM was unavailable (rate limit or outage) for most of the run, so retrieval and generation are underrepresented.
- `docs/stats_upload.txt`: 30 samples (about 2.5 minutes) with a 3-policy PDF (`measure-upload-3.pdf`, 20 OCR pages) uploaded at the start. This run captured the ingestion workers under load.

### Observed peaks

| Service | Peak CPU | Peak memory | Run |
| --- | --- | --- | --- |
| embedding | 404.9% (about 4 cores) | 1.55 GiB (steady) | both |
| ingestion-worker-2 | 100.1% (1 core) | 538.6 MiB | upload |
| ingestion-worker-1 | 0.0% (idle) | 497 MiB | both |
| ingestion | 35.6% | 115.5 MiB | upload |
| retrieval | 46.8% | 84.8 MiB | upload |
| generation | 49.6% | 42.1 MiB | upload |
| gateway | 27.0% | 78.1 MiB | both |
| qdrant | 7.2% | 194.4 MiB | both |
| redis | 6.2% | 9.0 MiB | both |

### Limits applied (in `docker-compose.yml`)

| Service | Memory | CPUs | Reason |
| --- | --- | --- | --- |
| embedding | 2g | 4.0 | Peak about 4 cores and 1.55 GiB; 2 GiB leaves headroom |
| ingestion-worker (each of 2) | 1g | 1.0 | Peak 1 core and 539 MiB; OCR is single-threaded |
| qdrant | 1g | 1.0 | Peak 194 MiB and 7% CPU; 1 GiB leaves room for growth |
| ingestion | 512m | 1.0 | Peak 116 MiB and 36% CPU |
| retrieval | 512m | 1.0 | Peak 85 MiB and 47% CPU |
| generation | 512m | 1.0 | Peak 42 MiB and 50% CPU; CPU limit raised from 0.5 after the upload run |
| gateway | 256m | 0.5 | Peak 78 MiB and 27% CPU |
| redis | 256m | 0.5 | Peak 9 MiB and 6% CPU |

Totals: memory 7.0 GiB of 7.58 GiB available; CPUs 11.0 of 12.

Rule used: memory = peak × 1.5, rounded up to a sensible size; CPUs = at least the observed peak core usage, at least 0.5.

### Verification

`docker inspect` on all nine containers, run after `docker compose up -d`:

- every `HostConfig.Memory` and `HostConfig.NanoCpus` matches the table,
- every `State.OOMKilled` is `false`.

`python -m scripts.ask` after the change: 10 of 10 questions answered. The spacecraft and Bitcoin questions were refused, and the home theft answer still cites page 12.

## 2. Limits and caveats

- The baseline was taken during an LLM outage, so generation and retrieval peaks come mostly from the upload run and may still be low. The Phase 7 load tests will show real peaks under query load.
- The embedding peak is about 4 cores. With a 4.0 limit it can use up to four full cores, so two embedding replicas in Phase 3 would share the laptop's 12 cores.
- The limits were chosen from one measurement, not tested against larger PDFs. A bigger document could push the worker memory above 1 GiB. Watch `OOMKilled` during the load tests.
- The worker showed 497 MiB while idle. That is the Python and dependency baseline, not a leak, and is covered by the 1 GiB limit.

## 3. Phase 3 demonstrations

Setup: Traefik (`traefik:v3.6`) publishes port 8080 and routes to the gateway by Docker labels. Replicas were started with:

```
docker compose up -d --scale gateway=2 --scale retrieval=2 --scale embedding=2 --scale generation=2
```

### 3.1 Load balancing across gateway replicas

Ten questions were sent to `http://localhost:8080/query`. `docker compose logs gateway --since 15m` shows the requests split between the replicas:

- `gateway-1`: 5 requests, all `200 OK`
- `gateway-2`: 5 requests, all `200 OK`

All requests came from the same internal address (`172.18.0.9`), which is the proxy in front of the gateways, most likely Traefik. The split comes from the proxy, not from the client. Confirm the address with `docker inspect insurance_data-traefik-1` before relying on this wording.

### 3.2 Gateway replica failure

`insurance_data-gateway-2` was stopped (`docker stop`), then one question was sent. It was answered (`abstained=False`) through `gateway-1`. The replica was restarted with `docker start` and came back `healthy`.

### 3.3 Embedding replica failure

`insurance_data-embedding-2` was stopped, then one question was sent. It was answered (`abstained=False`, top score 0.7825). The replica was restarted and came back `healthy`.

### 3.4 Query during ingestion

A new PDF (Home and Domestic Air Travel policies, 33 pages, 14 OCR'd) was uploaded, and a question was sent immediately:

- Upload: `queued`, job `1ba18aa4…d860c`
- Query during processing: answered in 77.8 ms (`abstained=True`, expected for the Bitcoin question)
- Job final status: `done`, 34 chunks

The query didn't wait for the ingestion to finish, which satisfies the online-availability requirement in section 5.1.

### 3.5 Frozen replica, before and after the retry

`docker pause` froze `insurance_data-embedding-2` (it stays running but stops responding). Six questions were sent with the Bitcoin question, which is refused before the LLM is called, so the Groq rate limit isn't involved. `docker unpause` restored the replica afterwards.

| Version | Results (questions 1 to 6) |
| --- | --- |
| No retry on the embedding call | 504, 504, 504, 200, 504, 504 (2 of 6 answered) |
| Retrieval retries the embedding call once, with a 10 s client timeout | 504, 200, 200, 200, 200, 200 (5 of 6 answered) |

The change is in `common/web.py` (`call_service` takes `retries`, only for calls that are safe to repeat), `services/retrieval/search.py` (one retry for `/embed`), and `services/retrieval/app.py` (client timeout 30 s to 10 s, so two attempts still finish before the gateway's 60 s timeout). Unit tests for the retry are in `tests/test_web_retry.py`; the suite passes (66 tests).

**Still open:** one question in six still fails. Docker's DNS doesn't guarantee that the retry goes to a different replica, so both attempts can reach the frozen one. A stronger fix would be health-aware load balancing for the embedding service, or a second retry. Document this as a limitation.

Also: a partial `docker compose up -d <service>` without the `--scale` flags reset the embedding service to one replica and removed `embedding-2`. Always repeat the full scale command.

### 3.6 Not done in Phase 3

- **Qdrant 3-node cluster:** not built. The single Qdrant node is still in use. The sharding and replication settings are not applied to the collection. This needs to be stated in the report as a limitation.
- **Limits under query load:** tested in Phase 7, not here.

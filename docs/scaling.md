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

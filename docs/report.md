# Scalable RAG for insurance policy wordings: technical report

This report covers the system's architecture (section 1), the online query pipeline (3), scaling and resilience (4), monitoring and logging (5), evaluation and experiments (6), failure tests (8) and limitations (9). Sections 2 (ingestion) and 7 (load testing and scalability) are written separately; the load-test results are in section 4.

---

## 1. Overview and architecture

The system answers questions about five insurance policy wordings and cites the document and page for every claim. The five documents are the Domestic Air Travel policy, the International Travel policy (the "country schedule"), and the Home, Motor (Private Car) and Personal Accident policies. The last three are scanned PDFs and were OCR'd; the OCR was corrected by hand where it was garbled (see section 9).

The system runs as a set of services started with Docker Compose:

```
client -> traefik -> gateway -> retrieval -> embedding, qdrant
                             -> generation -> Groq LLM
        gateway -> ingestion -> redis queue -> ingestion-worker x2 -> embedding, qdrant   (PDF upload)
```

| Service | Role |
|---|---|
| traefik | Single public entry point (port 8080); load-balances across gateway replicas |
| gateway | `POST /query`, `POST /documents`, `GET /documents/{job_id}`, `GET /health` |
| retrieval | Embeds the question and searches Qdrant, optionally only the policy named in the question |
| embedding | Text to vectors with `nomic-ai/nomic-embed-text-v1.5` (fastembed) |
| generation | Builds the prompt, calls the Groq LLM, abstains when evidence is weak, tidies citations |
| ingestion | Accepts PDF uploads, skips files already indexed, queues a job |
| ingestion-worker (x2) | Parses (OCR where a page has no text layer), chunks, embeds, stores in Qdrant |
| redis | Job queue (RQ) |
| qdrant | Vector database; one collection per chunking setting |
| prometheus, grafana, loki, alloy | Monitoring and logs (section 5) |

Key settings, all in `.env`: chunks of 512 tokens with 10% overlap; top-k of 10; abstention below a best score of 0.55; the answer model `openai/gpt-oss-120b` on Groq.

Design choices that matter for the rest of the report:
- **Stateless services.** Gateway, retrieval, embedding and generation keep no state, so any replica can serve any request. This is what makes horizontal scaling (section 4) possible.
- **Content-addressed ingestion.** The job ID is the SHA-256 of the file, so re-uploading an indexed document does no work and cannot create duplicate vectors.
- **Abstention before generation.** If the best retrieved passage scores below the threshold, the service returns "I don't have enough information" without calling the LLM.

---

## 3. Online pipeline (query path)

For one question the path is:

1. **Gateway** receives `POST /query`, assigns a request ID, and forwards to retrieval with a timeout.
2. **Retrieval** embeds the question through the embedding service, then searches Qdrant for the top-k passages. With `ROUTE_BY_POLICY` on, the search is limited to the policy the question names (for example "motor" or "country"), which stops passages from unrelated policies competing for the top places. Results are returned with title, page and score.
3. **Generation** checks the best score. Below 0.55 it abstains. Otherwise it builds a prompt from the passages, instructs the model to abstain when the passages do not answer the question, and calls Groq.
4. **Citation handling.** After the reply, the service normalises citations (full-width brackets, non-breaking hyphens, combined citations), removes citations to documents or pages that were not retrieved (logged as `citations_dropped`), and returns only the passages the answer cites in `sources`.

**Reliability on the LLM call.** Generation retries HTTP 429, 5xx and timeouts up to three attempts with exponential backoff, honouring `Retry-After`, within a 45-second budget. If the model is still unavailable, the caller receives HTTP 503 with a readable message, not a stack trace (failure test 3, section 8).

**Measured end-to-end behaviour (live run).** Five simple factual questions (Q01 to Q05) were asked one at a time against the real model with one replica of each service. All returned HTTP 200 and none abstained. Each took 1.0 to 1.5 s end to end, of which the LLM call was 0.8 to 1.4 s. Each answer used 5,315 to 6,127 tokens, 28,610 in total. This run measures one user, not load, so it is not comparable with the load tests in section 4.

---

## 4. Scaling and resilience

### 4.1 Replicas and resource limits

Each service can run several replicas under Compose (`--scale`). Traefik spreads requests across the gateway replicas, and the other services are reached by Docker DNS, which also balances across their replicas. Every service has a CPU and memory limit and a health check.

| Service | CPU limit | Memory limit |
|---|---|---|
| gateway | 0.5 | 256 MB |
| retrieval | 1.0 | 512 MB |
| embedding | 4.0 | 2 GB |
| generation | 1.0 | 512 MB |
| ingestion-worker | 1.0 | 1 GB |
| qdrant | 1.0 | 1 GB |
| traefik | 0.5 | 128 MB |

Limits matter for the load tests: without them, extra replicas would share the same host CPU and show no change.

### 4.2 Load tests (mock LLM)

Method: 1, 2 and 4 replicas of gateway, retrieval, embedding and generation, with 2 ingestion workers in every run. Users: 1, 10, 25, 50 and 100. Think time 1 to 2 s; 30 s ramp; 150 s measured per level; questions drawn at random from 55 answerable questions. The LLM was a mock with a fixed 1.5 s wait, so no Groq tokens were used. One run per level, so differences of a few percent are within noise.

| Replicas | Users | Successful (req/s) | Average (ms) | P95 (ms) | Errors (%) |
|---|---|---|---|---|---|
| 1 | 1 | 0.3 | 1621 | 1700 | 0.0 |
| 1 | 10 | 3.1 | 1715 | 2100 | 0.0 |
| 1 | 25 | 8.0 | 1622 | 1800 | 0.0 |
| 1 | 50 | 10.0 | 3545 | 5000 | 0.0 |
| 1 | 100 | 9.5 | 4826 | 11000 | 41.5 |
| 2 | 1 | 0.3 | 1608 | 1668 | 0.0 |
| 2 | 10 | 3.2 | 1595 | 1700 | 0.0 |
| 2 | 25 | 7.5 | 1844 | 2600 | 0.0 |
| 2 | 50 | 13.8 | 2120 | 3000 | 0.0 |
| 2 | 100 | 15.7 | 3541 | 6400 | 20.0 |
| 4 | 1 | 0.3 | 1610 | 1696 | 0.0 |
| 4 | 10 | 3.2 | 1602 | 1700 | 0.0 |
| 4 | 25 | 7.9 | 1677 | 1900 | 0.0 |
| 4 | 50 | 13.1 | 2306 | 3300 | 0.0 |
| 4 | 100 | 19.2 | 3710 | 6000 | 0.0 |

"Successful" counts only requests that returned a valid answer; failed requests return in milliseconds and would otherwise inflate throughput.

What the numbers show:
- **Up to 25 users, replicas make no difference.** Each request takes about 1.6 s, of which 1.5 s is the mock wait.
- **At 50 users, two replicas give 1.4 times the successful throughput of one** (13.8 against 10.0 req/s), and cut P95 from 5.0 s to 3.0 s. Four replicas give no further gain at this level.
- **At 100 users, successful throughput is 9.5, 15.7 and 19.2 req/s** for 1, 2 and 4 replicas: 1.65 and 2.0 times the single replica, short of the ideal 2 and 4 times. Only the four-replica run had no errors.
- **Errors at 100 users.** One replica returned HTTP 404 on 41.5% of requests, and two replicas on 20%. Traefik's log shows these requests with no matching route, answered in 0 ms. The logs are consistent with Traefik dropping an overloaded gateway from its pool after failed health checks. This is an inference from the logs, not something the test measured directly.

### 4.3 Bottleneck at each replica count

- **One replica: embedding.** It runs at 100% of its 4-CPU limit from 10 users on. Throughput stops rising near 10 req/s, and P95 jumps from 1.8 s to 5.0 s between 25 and 50 users. The single gateway (0.5 CPU) also reaches about 100% at 50 users and starts failing at 100.
- **Two replicas: embedding again, with the gateways close behind.** Both embedding containers average 91 to 94% of their limit at 50 and 100 users. The busiest gateway peaks at 98 to 117%.
- **Four replicas: the host's 12 CPUs.** No single container reaches its limit on average (embedding 54 to 61%, gateway 28 to 30%), but all containers together use 10.7 to 11.2 of the 12 cores, and Locust and Windows use the rest. Four embedding replicas compete for the same cores, so throughput is well short of four times one replica.

The load was spread evenly across replicas. At 100 users, the gateway shares were 25, 25, 25 and 24% across four replicas. Embedding was the least even (29, 29, 21 and 20%).

Conclusion: on one laptop, extra replicas helped until the machine's CPUs ran out, and they removed the errors at 100 users. In a real deployment, the next bottleneck after embedding would be the host, not the services.

### 4.4 Resilience

The single-service failure tests are in section 8. Resilience features in the code:
- Bounded retries: ingestion retries a transient failure up to three times (10 s, then 30 s); generation retries LLM errors up to three times within a 45 s budget.
- Health checks on the core services, and a gateway keep-alive timeout raised to 75 s after 502 errors appeared under load.
- Controlled responses under overload: the gateway returns 503 or 429 rather than dropping connections.

**Not built:** the planned three-node Qdrant cluster with replication. Every test in this report used one Qdrant node, so a Qdrant failure stops retrieval (section 8, test 2). Traefik also ran as one instance.

---

## 5. Monitoring and logging

### 5.1 Components

- **Prometheus** scrapes every replica of gateway, retrieval, embedding, generation and ingestion (Docker DNS service discovery), the ingestion workers, Qdrant, Redis, and a Docker-stats exporter.
- **Grafana** loads four dashboards from files: Overview, Pipeline stages and LLM cost, Resources and Qdrant, and Logs.
- **Loki** stores logs. **Alloy** reads each container's output and sends it to Loki, with the level as a label and the request ID searchable in the JSON.
- **Docker-stats exporter** reports CPU and memory per container. It reads the Docker API through **docker-socket-proxy**, which allows only read operations and refuses writes (a create request returns 403). Only the proxy mounts the Docker socket.
- **redis-exporter** reports the ingestion queue length.

### 5.2 What is measured

| Metric | Where |
|---|---|
| Request throughput; end-to-end latency P50, P95, P99 | Overview dashboard, from `http_requests_total` and `http_request_duration_seconds` |
| Embedding, retrieval and LLM latency | Pipeline dashboard, `stage_duration_seconds` |
| Error rate | Overview and Pipeline, 5xx share |
| CPU and memory per service | Resources dashboard |
| Token consumption | Overview and Pipeline, `llm_tokens_total` |
| Ingestion throughput | Pipeline dashboard, `documents_indexed_total`, `chunks_indexed_total` |
| Qdrant statistics | Resources dashboard, `collections_vector_total` |
| LLM cost (estimate) | `llm_cost_usd_estimate_total`, set from the Groq price settings |

### 5.3 Logs and request tracing

Each service writes one JSON line per event with `time`, `service`, `request_id`, `message`, and the event's fields (durations, retrieved document IDs, scores, errors). The same request ID appears in the gateway, retrieval, embedding and generation logs of one question, which was checked in Loki. Upstream LLM error bodies are redacted for the API key before they are logged.

### 5.4 Alerts and tests

Three alert rules, each with a five-minute window:

| Alert | Condition |
|---|---|
| HighP95Latency | P95 latency above 5 s, per service |
| HighErrorRate | 5xx share above 5%, per service |
| ServiceDown | a target is down, or a service has no replica left |

Each alert was triggered deliberately:

| Alert | Fault | Result |
|---|---|---|
| ServiceDown | All generation replicas stopped | Pending at once; firing about 270 s later. Cleared after generation restarted. |
| HighErrorRate | Qdrant stopped for about 6 minutes, so every question returned 503 | Firing after the five-minute window. Cleared after Qdrant restarted. |
| HighP95Latency | Both embedding replicas throttled to 0.01 CPU; questions sent for 9 minutes | Firing. HighErrorRate and ServiceDown also fired, because the throttled replicas timed out. |

Pausing one embedding replica with `docker pause` did not trigger the latency alert, because retrieval kept reusing connections to the running replica. Stopping the replica with `docker stop` is the reliable way to test replica failure.

### 5.5 Limits

- Container CPU and memory come from the Docker API, not cgroups, because cAdvisor could not read container cgroups on Docker Desktop.
- Groq rate limits are per process, so with two generation replicas each gets half the configured budget.
- Alerts appear in Prometheus and Grafana only. No email or chat notification is configured.
- Loki 3.5.0 logged "negative structured metadata" errors for some lines; upgrading to 3.5.8 removed them.

---

## 6. Evaluation and experiments

### 6.1 Answer quality (RAG evaluation)

**Dataset.** 65 questions with reference answers, each checked against the policy text and the cited page (the scanned pages for Q51 to Q65):

| Category | Questions |
|---|---|
| Simple factual | 15 (Q01 to Q15) |
| Complex and conditional | 10 (Q16 to Q25) |
| Cross-document reasoning | 10 (Q26 to Q35) |
| Exclusions and limitations | 5 (Q36 to Q40) |
| Unanswerable | 5 (Q41 to Q45) |
| Irrelevant | 5 (Q46 to Q50) |
| Scanned policies (added) | 15 (Q51 to Q65) |

**Method.** Each question was sent to `/query` and the answer and sources saved. A custom judge (not the Ragas library) then scored each answer with `qwen/qwen3.8-27b` on Groq:
- **Faithfulness:** the share of the answer's claims supported by the cited passages.
- **Answer correctness:** 0, 0.5 or 1 against the reference answer.
- **Abstention:** for the unanswerable and irrelevant questions, whether the system refused. No judge call is needed for these.

Refusals on answerable questions count as correctness 0.

**Results (final run, 10 Dec, clean index):**

| Metric | Result |
|---|---|
| Faithfulness (mean) | 0.84 (53 answered questions) |
| Answer correctness (mean) | 0.81 (55 answerable questions, refusals counted as 0) |
| Answered rate | 82% of all 65 questions |
| Abstention correct, Unanswerable | 5 of 5 |
| Abstention correct, Irrelevant | 5 of 5 |

**Manual review.** The judge's scores were checked by hand against the reference and the policy text (`eval/results/manual_review.md`). The judge's scores do not replace this review:
- **Wrong answers (4):** Q08 (gives 65 for the country policy's age limit; the general limit is 85), Q19 (misses the International emergency dental benefit), Q33 (says the International policy has no hospitalisation benefit; it does), Q55 (misreads the "standard accessory" clause for radios and air conditioners).
- **Wrong refusals (2):** Q13 (the policy gives a minimum of 21 days for a missing bag) and Q30 (the International policy requires a police or property report within 24 hours). Retrieval missed the relevant passages.
- **Partly right (6):** Q12, Q20, Q32, Q34, Q35, and Q60. Q60 is correct for the policy it cites, but the question does not name a policy, and the reference refers to the Personal Accident policy.

The judge scored some of these answers wrongly in the other direction: Q32 is a partial answer scored 0, and Q60 is correct for its policy but scored 0. The automatic scores are reported as measured; the manual review is the better guide to answer quality.

**Incident and rerun.** The first run was made while test documents from the failure and load tests were in the index. Ten answers cited them, so the first results were provisional. The test documents were removed from the index, the affected Motor and Home policy text was re-ingested from a corrected version, and all 65 questions were answered and judged again on the clean index. The earlier results are kept in `eval/results/archive_contaminated/`.

**Open item.** Q60 needs to name the Personal Accident policy, and then that answer and its judgment would be rerun. This has not been done.

### 6.2 Retrieval experiments

The experiments varied the chunk size (256, 512 and 1,024 tokens), the overlap (0, 10 and 20%) and the top-k (3, 5 and 10). Retrieval was measured on the 55 answerable questions by checking each retrieved chunk against the source pages of its reference answer. No LLM calls were made, so these runs used no Groq tokens.

| Collection | Top-k | Chunks stored | Recall | Precision | MRR | Context tokens (est.) |
|---|---|---|---|---|---|---|
| 256 tokens, 10% | 5 | 141 | 0.873 | 0.385 | 0.785 | 1,533 |
| 256 tokens, 10% | 10 | 141 | 0.891 | 0.264 | 0.788 | 3,014 |
| 512 tokens, 0% | 5 | 65 | 0.855 | 0.319 | 0.696 | 2,998 |
| 512 tokens, 0% | 10 | 65 | 0.918 | 0.228 | 0.702 | 5,784 |
| 512 tokens, 10% | 3 | 72 | 0.791 | 0.461 | 0.724 | 1,810 |
| 512 tokens, 10% | 5 | 72 | 0.836 | 0.345 | 0.732 | 2,985 |
| 512 tokens, 10% | 10 | 72 | 0.873 | 0.235 | 0.738 | 5,815 |
| 512 tokens, 20% | 5 | 80 | 0.809 | 0.382 | 0.705 | 3,014 |
| 512 tokens, 20% | 10 | 80 | 0.891 | 0.262 | 0.716 | 5,799 |
| 1,024 tokens, 10% | 5 | 37 | 0.836 | 0.310 | 0.712 | 5,692 |
| 1,024 tokens, 10% | 10 | 37 | 0.900 | 0.212 | 0.719 | 10,816 |

Trade-offs:
- **Top-k drives recall against precision.** Going from 5 to 10 chunks raises recall by 0.02 to 0.08, depending on the setting, but cuts precision by about 30%, and it roughly doubles the context sent to the model.
- **256-token chunks** give the highest precision at top-5 and the smallest context (1,533 tokens), at the cost of the most chunks to store (141).
- **1,024-token chunks** store the fewest chunks but give the lowest precision and the largest context (10,816 tokens at top-10). They are the most expensive to send to the model.
- **Overlap** at 512 tokens (top-5) trades recall for precision: 0%, 10% and 20% give recall 0.855, 0.836 and 0.809, and precision 0.319, 0.345 and 0.382.
- The current setting (512 tokens, 10% overlap, top-k 10) has recall 0.873 and precision 0.235. A top-k of 5 keeps most of the recall at a much smaller context.

These are retrieval measures only. Their effect on answer correctness would need LLM runs for each setting, which were not carried out.

---

## 8. Failure tests

Each failure was run against the live stack by `scripts/failure_tests.py`. Screenshots are in `docs/screenshots/`.

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| 1 | Embedding replica stopped | Served by the remaining replica | HTTP 200, top score 0.54, 0.4 s | Pass |
| 2 | Qdrant stopped | Clean 503, no crash; answers after restart | HTTP 503 "Vector database unavailable" in 4.4 s; HTTP 200 after restart | Pass |
| 3 | LLM API unavailable (closed port) | Bounded retries, then readable 503 within the gateway timeout | HTTP 503 "The LLM service is unavailable, try again shortly" in 6.3 s | Pass |
| 4 | Invalid document (text file named .pdf) | Job failed with a readable error; workers keep running | Job failed, "Could not read this PDF"; workers running | Pass |
| 5 | Same PDF uploaded twice | Second upload reports already indexed; no new vectors | "already_indexed"; vectors 231 to 231 | Pass |
| 6 | 300 questions, 50 concurrent | No dropped connections; at least 95% answered or controlled 429/503 | 300 answered in 34 s; gateway healthy after the run | Pass |
| 7 | Question no policy answers | Abstain | HTTP 200, abstained, top score 0.55 | Pass |

Notes:
- **Test 2** shows a clean failure and recovery, not continued retrieval. With one Qdrant node nothing can take over.
- **Test 3** lifted the token pacing for that run, so the time measures only the retries.
- **Test 6:** one run returned a single 503, which is a controlled response. An earlier 502 was fixed by raising the gateway keep-alive timeout to 75 s; none appeared in the three later runs.
- No failure test used live LLM answers, because each one would spend daily Groq tokens. Questions refused before the model is called were used instead.

---

## 9. Limitations

**Architecture and scaling**
- **No replicated Qdrant cluster.** Every test used one Qdrant node, so a Qdrant failure stops retrieval. The three-node cluster with replication was planned but not built.
- **One Traefik instance** in every run, and its failures were not tested.
- **Load tests ran on one laptop** with Locust and the containers sharing 12 CPUs. Four replicas ran out of host CPU before they ran out of service capacity, so the results show the laptop's limit, not the design's.
- **Load tests used a mock LLM** with a fixed 1.5 s wait. They measure the infrastructure, not the real model. The one live run (5 questions) is too small to measure load.
- **Errors at 100 users** (HTTP 404 from Traefik) are explained only by log inference, not by a controlled test.

**Model and cost**
- **Groq limits.** The free tier allows about 8,000 tokens a minute and 200,000 tokens a day for the organisation. These limits, not the system, set how many questions can be evaluated in a day. A full evaluation run needed about two days. Per-process limits also halve the budget per replica.
- **The judge is an LLM** with a custom prompt, not a validated metric. Its scores disagreed with the manual review in several places (section 6.1).
- **Refusals on answerable questions** count as 0 in the correctness score. This penalises the system for its two wrong refusals.

**Data and ingestion**
- **Scanned policies.** Home, Motor and Personal Accident are scanned. The OCR was garbled in places, notably the Motor depreciation table. It was corrected by hand against the scans, and the corrected text was re-ingested as a new PDF built from that text. The index therefore holds a re-typed copy, not the original scan. Other small OCR errors may remain.
- **Test documents** from the failure and load tests were once left in the index and contaminated ten answers. The fix is in `scripts/failure_tests.py`, which now removes its own uploads. The load-test scripts may need the same change; this was not verified.
- **Evaluation question wording.** Q60 does not name a policy, so the reference and the system's answer refer to different policies. It remains open.

**Answer quality**
- **Retrieval failures.** Two answerable questions (Q13, Q30) were refused because the relevant wording was not retrieved. Four answers are wrong and six partly right (section 6.1).
- **Citations and policy inconsistency.** The International policy states the delayed-departure trigger as "at least 8 hours" in one clause and "more than 8 hours" in another. The system follows one of them, and does not flag the inconsistency.

**Operations**
- **No notification channel.** Alerts show in Prometheus and Grafana only.
- **Monitoring limits.** Container metrics come from the Docker API, not cgroups, and Groq cost is an estimate that depends on the price settings.

**Not done**
- The retrieval experiments do not measure answer quality, so the best chunk size for answers is not known.
- Ragas was not used for evaluation.
- The Kubernetes and Redis query-cache bonus features were not built.

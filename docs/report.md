# Technical report

Sections 2 and 7 are written here. The other sections belong to the second author and are merged in.

1. Overview and architecture (second author; the diagrams are `docs/architecture.png` and `docs/architecture-monitoring.png`)
2. Ingestion
3. Online pipeline (second author)
4. Scaling and resilience (second author)
5. Monitoring and logging (second author)
6. Evaluation and experiments (second author; a measured draft of the retrieval experiments is in 6.1 below)
7. Load testing
8. Failure tests (second author)
9. Limitations and improvements (both)

---

## 2. Ingestion

The offline pipeline turns a PDF into searchable chunks. It runs in separate containers from the
question-answering path, so indexing a document never blocks a question.

```
upload -> gateway -> ingestion API -> Redis queue -> ingestion worker (x2) -> embedding service -> Qdrant
```

### 2.1 Parsing and OCR

Each page is read with PyMuPDF. If a page has fewer than 50 characters of text, it is treated as a
picture and read with OCR (Tesseract through PyMuPDF, English, 300 DPI). The decision is made per page, and the
job summary reports how many pages needed OCR. Text is then normalised: Unicode NFKC, icon bullets removed,
runs of spaces and blank lines collapsed.

In the dataset, the Domestic Air Travel (19 pages) and International Travel (23 pages) files have a text layer.
The Home (14 pages), Motor (3) and Personal Accident (3) files are scans, so all 20 of their pages go through OCR.
OCR can misread characters, which can lower retrieval quality on those three policies.

### 2.2 Chunking

The text of the whole document is joined and cut into windows of **512 tokens** with **10% overlap** (51 tokens), where
tokens are counted with the embedding model's own tokenizer, so a chunk always fits the model. Because the cut runs over
the whole document, a chunk can span a page break; each chunk records its first page, its last page and the nearest
section heading above it (found with simple rules: all-capital lines, `SECTION` headings, numbered headings, short
labels ending in a colon). The five policies give **72 chunks**. Other settings were tested as experiments (section 6.1):
256 tokens give 141 chunks, 1024 give 37, and 512 tokens with 0% or 20% overlap give 65 and 80.

### 2.3 Embedding

Each chunk is embedded with `nomic-embed-text-v1.5` by the embedding service, in batches of 16. The text sent is
`<policy title> | <section>` followed by the chunk, because chunk text often does not name its own policy. The service
adds the model's `document` or `query` prefix.

### 2.4 Storage, IDs and duplicates

Vectors go into a Qdrant collection named after the chunking setting (`policies_512_10`), with cosine distance and a
payload of document ID, title, pages, section, chunk index and text. Experiments with other settings therefore never mix.

- **Document ID:** the SHA-256 of the file's bytes. It is also the job ID.
- **Chunk ID:** a UUID derived from `<document ID>:<chunk index>`. The same file always produces the same IDs, so storing it
  again overwrites instead of duplicating.
- **Duplicate upload:** before queueing, the API asks Qdrant whether any chunk of that document exists. If so it answers
  `already_indexed` and does nothing. If a job for the same file is already queued or running, it returns that job.
  In the failure test, uploading a policy twice left the vector count unchanged (231 before and after, on the index of that day).
- Limit: the ID follows the bytes. The same policy saved by a different tool is a different file and is indexed again.

### 2.5 Queue, workers, retries and failures

Uploads are saved to a shared volume and queued in Redis (RQ). Two worker containers take jobs; each runs one job at a time
(1 CPU and 1 GiB each). The API answers at once; the caller polls `GET /documents/{job_id}`, which reports
`queued`, `running`, `done` (with page, OCR page and chunk counts) or `failed` (with a short reason).

| Failure | Handling |
| --- | --- |
| Temporary: embedding service or Qdrant down or slow | Retried: 3 attempts in all, waiting 10 s and then 30 s. The job then shows `failed` with the last error |
| Permanent: unreadable PDF, empty file, file missing, no text found | Fails at once with no retry (retrying would fail the same way). The uploaded file is kept for inspection |
| A job runs longer than 900 s | Stopped (`JOB_TIMEOUT_SECONDS`) |
| A worker dies mid-job | The queue library re-queues the job after the job timeout plus a margin (about 17 minutes). This follows from the queue's design; it is not among the recorded failure tests |

Failures are logged, and the failed-job reason is returned by the API (limited to 200 characters).
The failure test with a text file named `.pdf` produced `failed` with `Could not read this PDF` while both workers kept running.

### 2.6 Questions keep working during ingestion

Ingestion and answering run in different containers, and queries do not wait for the queue. In the recorded test, a 33-page upload
(14 pages OCR'd) was started and a question sent at once; it was answered in 77.8 ms while the job ran (it was an off-topic question that
is refused before the LLM, so this shows the path is not blocked, not the full answer time). Both paths do share the embedding service. In
a resource measurement during an upload, the embedding container reached about 4 cores (its limit) and a worker used one full core, so a large
upload can slow the embedding step of questions.

### 2.7 Limits

- OCR quality bounds the quality of answers from the three scanned policies.
- Uploads are limited to 20 MB. Worker memory (1 GiB) was sized from one measurement (a 20-page OCR upload peaked at 539 MiB) and no out-of-memory kill was observed; a much larger PDF might need more.
- All vectors are in a single Qdrant node. Sharding and replication, which the assignment asks for, were not built: the collection has one shard and no replica. A Qdrant failure therefore stops answering until it returns (the failure test shows a clean 503 and recovery after restart, not failover).

---

## 6.1 Retrieval experiments (draft for the evaluation section)

Method: for each of the 55 answerable questions, embed the question, search one collection and check whether the returned chunks come from
the page(s) the question's reference cites. Recall is the share of cited pages found, precision is the share of returned chunks that
come from a cited page, MRR is 1 divided by the rank of the first useful chunk. No LLM is involved, so these are retrieval metrics only; they do not show
answer quality. One run per setting. With 55 questions, differences of about 0.02 are within noise. Full table: `eval/experiments/SUMMARY.md`.

| Setting | Top-k | Chunks stored | Recall | Precision | MRR | Context tokens (estimate) |
| --- | --- | --- | --- | --- | --- | --- |
| 512 tokens, 10% overlap (default) | 3 | 72 | 0.791 | 0.461 | 0.724 | 1810 |
| 512 tokens, 10% overlap (default) | 5 | 72 | 0.836 | 0.345 | 0.732 | 2985 |
| 512 tokens, 10% overlap (default) | 10 | 72 | 0.873 | 0.235 | 0.738 | 5815 |
| 256 tokens, 10% overlap | 5 | 141 | 0.873 | 0.385 | 0.785 | 1533 |
| 256 tokens, 10% overlap | 10 | 141 | 0.891 | 0.264 | 0.788 | 3014 |
| 1024 tokens, 10% overlap | 5 | 37 | 0.836 | 0.310 | 0.712 | 5692 |
| 1024 tokens, 10% overlap | 10 | 37 | 0.900 | 0.212 | 0.719 | 10816 |
| 512 tokens, 0% overlap | 5 | 65 | 0.855 | 0.319 | 0.696 | 2998 |
| 512 tokens, 0% overlap | 10 | 65 | 0.918 | 0.228 | 0.702 | 5784 |
| 512 tokens, 20% overlap | 5 | 80 | 0.809 | 0.382 | 0.705 | 3014 |
| 512 tokens, 20% overlap | 10 | 80 | 0.891 | 0.262 | 0.716 | 5799 |

What the numbers show:

- **Top-k:** going from 3 to 10 raises recall from 0.79 to 0.87 but cuts precision from 0.46 to 0.24 and roughly triples the context sent to the LLM (1810 to 5815 estimated tokens), which is the cost driver on a token-limited plan.
- **Chunk size:** at 5 chunks, 256-token chunks had the best recall (0.873) and MRR (0.785) and sent about half the context of 512 tokens (1533 against 2985). 1024-token chunks sent about twice as much context (5692) for no better recall at k=5. At k=10 the three sizes are within 0.03 of each other in recall.
- **Overlap:** more overlap did not clearly help. Among the 512-token settings, 0% overlap had the highest recall at both k (0.855 and 0.918). 20% overlap beat 10% at k=10 (0.891 against 0.873) and lost at k=5 (0.809 against 0.836), so there is no consistent effect. The differences are small and a single run cannot rank them.
- Embedding and search times were about 50 to 240 ms and 5 to 19 ms, and were measured while other work shared the machine, so they are not comparable between rows.
- The system's default (512 tokens, 10%, top-k 10) was kept. These metrics do not measure whether a smaller chunk or lower top-k gives better *answers*; that needs LLM runs, which were not done (see the Groq limits in section 7.4).

---

## 7. Load testing

### 7.1 Setup

| Item | Value |
| --- | --- |
| Tool | Locust, headless, on the same laptop as the stack |
| Machine | Docker saw 12 CPUs and 11.7 GiB of memory |
| LLM | **Mock**: a fixed 1.5 s wait and a fixed answer. No Groq calls (section 7.4) |
| Replicas | 1, 2 and 4 of gateway, retrieval, embedding and generation. 2 ingestion workers, 1 Qdrant, 1 Traefik (0.5 CPU) in every run |
| Users | 1, 10, 25, 50 and 100 concurrent users, each waiting 1 to 2 s between questions |
| Duration | 30 s ramp-up, then 150 s measured (statistics reset after the ramp) |
| Questions | Drawn at random from 55 answerable questions the system answers (none abstained), so every request passes through retrieval and the LLM stage |
| Runs | One run per level. Differences of a few percent are within noise |

Resource use was sampled every 5 seconds from `docker stats`, and the spread of requests over replicas was read from Prometheus. Raw files, graphs and the full
tables are in `loadtest/results/`.

### 7.2 Results

Throughput counts successful requests only. A failed request (HTTP 404, below) returns in milliseconds, so counting it would flatter the system; the all-requests rate is shown next to it.
Average and P95 latency include failed requests.

| Replicas | Users | Requests | Successful (req/s) | All requests (req/s) | Average (ms) | P95 (ms) | Errors (%) |
|---|---|---|---|---|---|---|---|
| 1 | 1 | 48 | 0.3 | 0.3 | 1621 | 1700 | 0.0 |
| 1 | 10 | 451 | 3.1 | 3.1 | 1715 | 2100 | 0.0 |
| 1 | 25 | 1199 | 8.0 | 8.0 | 1622 | 1800 | 0.0 |
| 1 | 50 | 1490 | 10.0 | 10.0 | 3545 | 5000 | 0.0 |
| 1 | 100 | 2443 | 9.5 | 16.3 | 4826 | 11000 | 41.5 |
| 2 | 1 | 48 | 0.3 | 0.3 | 1608 | 1668 | 0.0 |
| 2 | 10 | 481 | 3.2 | 3.2 | 1595 | 1700 | 0.0 |
| 2 | 25 | 1123 | 7.5 | 7.5 | 1844 | 2600 | 0.0 |
| 2 | 50 | 2062 | 13.8 | 13.8 | 2120 | 3000 | 0.0 |
| 2 | 100 | 2928 | 15.7 | 19.6 | 3541 | 6400 | 20.0 |
| 4 | 1 | 48 | 0.3 | 0.3 | 1610 | 1696 | 0.0 |
| 4 | 10 | 485 | 3.2 | 3.2 | 1602 | 1700 | 0.0 |
| 4 | 25 | 1181 | 7.9 | 7.9 | 1677 | 1900 | 0.0 |
| 4 | 50 | 1969 | 13.1 | 13.1 | 2306 | 3300 | 0.0 |
| 4 | 100 | 2869 | 19.2 | 19.2 | 3710 | 6000 | 0.0 |

![Throughput by users and replicas](../loadtest/results/graphs/throughput.png)

![P95 latency](../loadtest/results/graphs/p95_latency.png)

![Error rate](../loadtest/results/graphs/error_rate.png)

![Speed-up at 100 users](../loadtest/results/graphs/speedup.png)

What the results show:

- Up to 25 users the replica count makes no difference: about 1.6 s per request (1.5 s of that is the mock wait), and throughput matches users divided by (think time plus latency).
- At 50 users, 2 replicas give 1.4 times the successful throughput of 1 replica (13.8 against 10.0 req/s) and cut P95 from 5.0 s to 3.0 s. 4 replicas give no further gain (13.1 req/s, P95 3.3 s).
- At 100 users, successful throughput is 9.5, 15.7 and 19.2 req/s for 1, 2 and 4 replicas: 1.65 and 2.0 times the single replica, not the ideal 2 and 4. Only 4 replicas finished without errors (41.5%, 20.0% and 0.0% errors for 1, 2 and 4).
- The errors at 100 users were HTTP 404 responses: 1,014 of 2,443 requests with 1 replica, 585 of 2,928 with 2. Traefik's access log shows them as requests with no matching router, answered in 0 ms. This fits Traefik dropping an overloaded gateway container after failed health checks; that is an inference from the logs, not something the test measured directly.
- Requests were spread evenly across replicas: at 4 replicas the busiest-first shares were 25/25/25/24 (gateway), 28/25/24/23 (retrieval), 29/29/21/20 (embedding, the least even) and 27/25/25/24 (generation).

### 7.3 Resources and bottlenecks

CPU figures are percent of each container's own limit (embedding 4 CPUs, gateway 0.5); memory is the busiest container of the service. Full table: `loadtest/results/SUMMARY.md`.

![Peak CPU per service at 100 users](../loadtest/results/graphs/cpu_per_service.png)

| Replicas | Bottleneck | Evidence |
| --- | --- | --- |
| 1 | **Embedding** | At its 4 CPU limit from 10 users on (105% peak at 10 users, 89% to 100% average at 50 and 100 users). Throughput stops near 10 req/s and P95 jumps from 1.8 s to 5.0 s between 25 and 50 users. The 0.5 CPU gateway also touched 102% at 50 users, and at 100 users it started failing |
| 2 | **Embedding, with the gateways close behind** | Both embedding containers averaged 91% to 94% of their limit at 50 and 100 users, and the busiest gateway peaked at 98% to 117%. 20% errors at 100 users |
| 4 | **The host's 12 CPUs** | No container's average CPU reached its limit (embedding 54% to 61%, gateway 28% to 30%), but all containers together used 10.7 to 11.2 of the 12 cores, and Locust and Windows use the rest. Four embedding replicas can each use up to 4 cores, so they compete for the same cores |

Scaling gain: more replicas helped until the laptop's CPUs ran out, and they removed the errors at 100 users. With the mock, the LLM wait is not CPU work, so the limit is set mostly by embedding. Embedding used about 1 GiB per container; the only memory problem was the host running low at 4 replicas and 50 users in the first run (section 7.5).

### 7.4 Mock LLM against the real LLM

The mock results measure the system around the LLM, not Groq. They are kept apart from the live check below, and the two are not comparable: the live check is one user, the load runs are up to 100.

**Why a mock.** The free Groq plan for `openai/gpt-oss-120b` allows 200,000 tokens a day, 8,000 tokens a minute and 30 requests a minute for the whole API key. One real answer uses about 5,200 tokens, so a day covers about 38 answers for the whole team; a single 100-user run would send thousands of requests. The generation service also paces itself (a per-replica token and request budget, `LLM_TOKENS_PER_MINUTE` and `LLM_REQUESTS_PER_MINUTE`) and retries a 429 with backoff, so under real load it would queue and slow, not scale.

**Live check.** 5 real questions (simple factual, Q01 to Q05) went through the real LLM (`openai/gpt-oss-120b` on Groq), one at a time, 65 s apart, with 1 replica of each service.

- All 5 returned HTTP 200, none abstained, and there was no rate-limit error.
- End-to-end time was 1.0 to 1.5 s (average 1.3 s). The LLM call took 0.8 to 1.4 s of that; embedding plus search took 0.07 to 0.4 s (the first question was slowest while the model warmed up).
- Tokens: 5,315 to 6,127 per answer, 28,610 in all (about 14% of the daily limit). Details: `loadtest/results/live_run.json`.

### 7.5 Limitations

- One Qdrant node and one Traefik instance (0.5 CPU) in every run. Neither was the busiest part (Qdrant at most 26% and Traefik at most 29% of its limit).
- Locust and Windows share the 12 CPUs with the containers, so the 4-replica numbers include that competition.
- One run per level. There was no earlier Locust baseline.
- The first full run was stopped at 4 replicas and 50 users when the host ran low on memory. Those two levels were rerun later; the other 13 come from the first run. No container restarts were logged in either run.
- The explanation of the 404 errors is an inference.
- A mock cannot show how Groq's limits behave under load.

### 7.6 Improvements (not tested)

- Reject excess load early with HTTP 429 instead of letting the gateway fail health checks, so overload is visible to clients.
- Give the gateway more than 0.5 CPU, since it reached its limit at 50 users with one replica.
- Cache query embeddings: embedding is the first bottleneck and repeated questions would skip it.
- Run Locust on another machine, and repeat each level to get a spread, not a single number.

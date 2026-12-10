# Load test summary

Machine: Docker saw 12 CPUs and 11.7 GiB of memory (WSL set to 12 GB; the laptop has about 16 GB). LLM: mock, fixed 1.5 s wait, no Groq calls. Locust runs on the same machine as the stack.

Method: 1, 2 and 4 replicas of gateway, retrieval, embedding and generation (2 ingestion workers in every run); 1, 10, 25, 50 and 100 users; think time 1 to 2 s; 30 s ramp, 150 s measured (statistics reset after the ramp); questions drawn at random from a pool of 55 answerable questions the system answers (none abstained). One run per level, so differences of a few percent are within noise.

Limitations:
- One Qdrant node and one Traefik instance (0.5 CPU) in every run. Neither was the busiest part (Qdrant at most 26% and Traefik at most 29% of its limit).
- Locust and Windows share the 12 CPUs with the containers.
- No earlier Locust scripts existed, so there is no earlier baseline to compare with.
- The first full matrix run was stopped at 4 replicas / 50 users when the host ran low on memory. The 4 replica / 50 and 100 user levels were rerun later (see `run_log.txt`). The other 13 levels come from the first run. No container restarts were logged in either run.
- Latency and error figures include failed requests. A failed request (HTTP 404) comes back in milliseconds, so "Throughput" below counts successful requests only, and the all-requests rate is shown next to it.

## Results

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

Reading it:
- Up to 25 users the replica count makes no difference: about 1.6 s per request (1.5 s of that is the mock wait) and throughput equal to users / (think time + latency).
- At 50 users, 2 replicas give 1.4 times the successful throughput of 1 replica (13.8 against 10.0 req/s) and cut P95 from 5.0 s to 3.0 s. 4 replicas give no further gain (13.1 req/s, P95 3.3 s).
- At 100 users, successful throughput is 9.5, 15.7 and 19.2 req/s for 1, 2 and 4 replicas: 1.65 and 2.0 times the single replica, not the ideal 2 and 4 times. Only 4 replicas ran with no errors.
- Errors at 100 users: 1,014 of 2,443 requests (1 replica) and 585 of 2,928 (2 replicas) returned HTTP 404 and nothing else; the 1-replica errors began about 70 seconds into the level and ran to its end. Traefik's access log shows these as requests with no matching router, answered in 0 ms. This is consistent with Traefik dropping the overloaded gateway container from its pool after failed health checks (3 s timeout, 5 retries). That is an inference from the logs, not something the test measured directly.
- P99 in the Grafana latency panel is capped at 10 s (the top histogram bucket). Use the Locust figures above for exact values.

## Resources

Peak per service: CPU as % of the container's limit / memory in MiB, busiest container of each service, highest 5-second sample. Embedding has a 4 CPU limit per container, gateway 0.5. A sample can read slightly above 100% because of the sampling interval.

| Replicas | Users | traefik | gateway | retrieval | embedding | generation | qdrant |
|---|---|---|---|---|---|---|---|
| 1 | 1 | 1% / 20 | 47% / 61 | 44% / 87 | 45% / 930 | 2% / 41 | 4% / 32 |
| 1 | 10 | 10% / 22 | 61% / 72 | 47% / 98 | 105% / 953 | 36% / 44 | 11% / 32 |
| 1 | 25 | 5% / 27 | 71% / 80 | 30% / 97 | 96% / 943 | 32% / 46 | 13% / 33 |
| 1 | 50 | 19% / 36 | 102% / 103 | 41% / 104 | 104% / 1023 | 39% / 62 | 14% / 33 |
| 1 | 100 | 16% / 54 | 78% / 106 | 58% / 118 | 106% / 1040 | 53% / 53 | 10% / 34 |
| 2 | 1 | 1% / 52 | 57% / 94 | 30% / 111 | 52% / 1024 | 26% / 51 | 6% / 32 |
| 2 | 10 | 2% / 25 | 42% / 98 | 36% / 116 | 82% / 1024 | 27% / 54 | 8% / 35 |
| 2 | 25 | 10% / 30 | 117% / 114 | 88% / 104 | 132% / 1027 | 44% / 51 | 17% / 34 |
| 2 | 50 | 18% / 38 | 98% / 106 | 101% / 117 | 120% / 1039 | 83% / 64 | 20% / 34 |
| 2 | 100 | 23% / 68 | 104% / 104 | 100% / 116 | 108% / 1040 | 65% / 57 | 26% / 35 |
| 4 | 1 | 3% / 38 | 55% / 98 | 20% / 104 | 45% / 1025 | 21% / 57 | 4% / 123 |
| 4 | 10 | 3% / 26 | 77% / 111 | 36% / 104 | 83% / 1025 | 28% / 54 | 7% / 124 |
| 4 | 25 | 4% / 30 | 98% / 117 | 54% / 114 | 94% / 1038 | 40% / 62 | 9% / 137 |
| 4 | 50 | 16% / 70 | 103% / 82 | 84% / 105 | 95% / 1153 | 76% / 64 | 22% / 34 |
| 4 | 100 | 29% / 90 | 107% / 96 | 86% / 110 | 83% / 1199 | 59% / 54 | 25% / 35 |

Average over the steady part of the 100-user runs (container CPU as % of its limit): embedding 89% (1 replica), 91% (2) and 54% (4); gateway 36%, 50% and 28%. All containers together used 4.2, 9.1 and 10.7 CPU cores of the 12 available.

## Request spread

Share of requests each replica handled at 100 users, busiest first (equal shares = even spread):

| Replicas | gateway | retrieval | embedding | generation |
|---|---|---|---|---|
| 1 | 100 | 100 | 100 | 100 |
| 2 | 56/44 | 51/49 | 51/49 | 52/48 |
| 4 | 25/25/25/24 | 28/25/24/23 | 29/29/21/20 | 27/25/25/24 |

The spread is even for gateway (Traefik) and close to even for the other services. Embedding at 4 replicas is the least even (29/29/21/20).

## Bottleneck per replica count

- **1 replica: embedding.** It ran at 100% of its 4 CPU limit from 10 users on (105% peak at 10 users, 89 to 100% average at 50 and 100 users). Throughput stops rising at about 10 req/s (8.0 at 25 users, 10.0 at 50) and P95 jumps from 1.8 s to 5.0 s between 25 and 50 users. The gateway (0.5 CPU limit) also touched 102% at 50 users, and at 100 users the single gateway started failing (41.5% errors).
- **2 replicas: embedding again, with the gateways close behind.** Both embedding containers averaged 91 to 94% of their limit at 50 and 100 users, and the busiest gateway peaked at 98 to 117%. Throughput rose to 13.8 req/s at 50 users and 15.7 at 100 users, with 20% errors at 100 users.
- **4 replicas: the host's 12 CPUs, not any one container.** No container's average CPU reached its limit (embedding 54 to 61%, gateway 28 to 30%), but all containers together used 10.7 to 11.2 of the 12 cores, and Locust and Windows use the rest. Four embedding replicas can each use up to 4 cores, so they compete with each other for the same cores. Throughput (19.2 req/s at 100 users) is therefore well short of 4 times the single replica, and at 50 users 4 replicas did no better than 2. Single-sample gateway peaks (103 to 107%) show brief spikes only.

What this shows about scaling on one laptop: extra replicas helped until the machine's CPUs ran out. They also removed the errors at 100 users. With the mock, the wait itself is not CPU work, so the CPU limit is set almost entirely by embedding.

## Live run (separate from the above)

5 real questions (Q01 to Q05, simple factual) through the real LLM (`openai/gpt-oss-120b` on Groq), one at a time, 65 s apart, 1 replica of each service. Not comparable with the mock runs above: it measures a single user, not load.

- All 5 returned HTTP 200 and none abstained. No rate-limit errors (HTTP 429) occurred.
- End-to-end time 1.0 to 1.5 s per question (average 1.3 s). The LLM call took 0.8 to 1.4 s of that; embedding plus search took 0.07 to 0.4 s (the first question was slowest at 0.36 s for embedding, while the model warmed up).
- Tokens: 5,315 to 6,127 per answer, 28,610 in total (about 14% of the team's 200,000 a day). Details in `live_run.json`.
- Groq console token counts before and after: not recorded here.

## Screenshots

Grafana views of the three 100-user runs are in `screenshots/`: one Overview and one Resources and Qdrant image per replica count (`replica-1-grafana-overview.png`, `replica-1-grafana-resources.png`, and the same pair for 2 and 4 replicas). Each shows the measured period in local time on 10 Dec 2026:

| Replicas | Time range |
|---|---|
| 1 | 11:49:30 to 11:52:00 |
| 2 | 12:07:40 to 12:10:10 |
| 4 | 18:42:30 to 18:45:00 |

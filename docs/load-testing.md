# Load testing (Phase 7)

Owner: Naimah (WP10). This page holds the rules every load run must follow.

## Constraint: the Groq daily token budget

The free plan for `openai/gpt-oss-120b` allows **200,000 tokens per day**, and **8,000 tokens per minute** and 30 requests per minute on the whole API key.

- One real answer uses about 5,200 tokens (about 4,700 for the prompt, about 500 for the answer).
- The daily budget therefore covers roughly **38 real answers a day** for the whole team.
- The per-minute settings (`LLM_TOKENS_PER_MINUTE`, `LLM_REQUESTS_PER_MINUTE`) only control speed. They do not raise the daily cap. When the daily cap is used up, Groq refuses requests until the day resets, and the service returns errors.

**Rule:** load tests must not call Groq. Use mock mode (below).

## Mock mode (required for load tests)

Load tests run with `LLM_MODE=mock`. In this mode the generation service does not call Groq. It waits a fixed time (`LLM_MOCK_LATENCY_SECONDS`, default 1.5 s) and returns a fixed answer. It reports token counts estimated from the prompt, so the dashboards show realistic numbers.

Status: **implemented** in `services/generation/llm.py` (`LLM_MODE`, `LLM_MOCK_LATENCY_SECONDS`) and covered by tests in `tests/test_generation_llm.py`. When mock mode is on, the generation service logs a `llm_mock_mode` warning at start-up.

Set it in `.env` for the load run only, and remove it afterwards:

```
LLM_MODE=mock
```

Then restart generation with the scale command, so the setting reaches the replicas. Remember that `LLM_MODE` must also be listed in the generation service's `environment:` block in `docker-compose.yml`, or the container will not see it (the same mistake we had with the price settings).

## Test order (one day)

1. **Before the run:** check the Groq budget on the console, so no live question is sent by accident during the load test.
2. **Mock run:** set `LLM_MODE=mock`, run the load profiles (1, 10, 25, 50, 100 users; 1, 2, 4 replicas) against `http://localhost:8080`.
3. **Live run (small):** switch to the real LLM for a few questions only, to confirm the real path still works. Stay well under 38 answers.
4. **After the run:** set `LLM_MODE` back to live, and restart generation.

## Evaluation (Phase 6) and the daily budget

The 50-question evaluation needs about 260,000 tokens, which is more than one day allows. Run it over at least two days, or reduce the tokens per question first (lower `TOP_K`, or send fewer or shorter chunks). Do not run the evaluation on the same day as a live demo.

## Settings to record in the report

- Mock latency used (`LLM_MOCK_LATENCY_SECONDS`).
- Per-replica rate limits used (`LLM_TOKENS_PER_MINUTE`, `LLM_REQUESTS_PER_MINUTE`), and the plan limits they came from.
- Groq daily tokens used before and after the live runs.

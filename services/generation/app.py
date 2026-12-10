import logging
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from prometheus_client import Counter
from pydantic import BaseModel, Field

from common.config import env_float
from common.logs import log
from common.web import STAGE_SECONDS, create_app, elapsed_ms
from services.generation.citations import clean_citations
from services.generation.llm import LLM_MODE, MODEL, LLMError, call_llm
from services.generation.prompt import (ABSTAIN_ANSWER, build_messages,
                                        has_enough_evidence, is_abstention,
                                        to_source)

MIN_SCORE = env_float("MIN_SCORE", 0.55)
LLM_TOKENS = Counter("llm_tokens_total", "Tokens used by LLM calls (Groq-reported)", ["type"])
LLM_COST = Counter("llm_cost_usd_estimate_total", "Estimated LLM cost in USD (not billed amount)")
PRICE_INPUT_PER_MTOK = env_float("LLM_PRICE_INPUT_PER_MTOK", 0)
PRICE_OUTPUT_PER_MTOK = env_float("LLM_PRICE_OUTPUT_PER_MTOK", 0)


class GenerateRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    chunks: list[dict]


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http = httpx.Client(timeout=env_float("LLM_TIMEOUT_SECONDS", 30))
    yield
    app.state.http.close()


app = create_app("generation", lifespan=lifespan)
if LLM_MODE == "mock":
    log("llm_mock_mode", logging.WARNING, note="answers are fake, for load tests only")


def abstain(reason: str, usage: dict | None = None) -> dict:
    log("abstained", reason=reason)
    return {"answer": ABSTAIN_ANSWER, "abstained": True,
            "sources": [], "usage": usage or {}, "model": MODEL}


def ask_llm(client: httpx.Client, body: GenerateRequest) -> tuple[str, dict]:
    started = time.perf_counter()
    try:
        answer, usage = call_llm(client, build_messages(body.question, body.chunks))
    except LLMError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    input_tokens = usage.get("prompt_tokens") or 0
    output_tokens = usage.get("completion_tokens") or 0
    llm_seconds = time.perf_counter() - started
    STAGE_SECONDS.labels("llm").observe(llm_seconds)
    LLM_TOKENS.labels("input").inc(input_tokens)
    LLM_TOKENS.labels("output").inc(output_tokens)
    # Estimate only: prices come from the Groq pricing page via env vars (default 0 = not priced).
    LLM_COST.inc(input_tokens * PRICE_INPUT_PER_MTOK / 1_000_000
                 + output_tokens * PRICE_OUTPUT_PER_MTOK / 1_000_000)
    log("llm_answered", llm_ms=round(llm_seconds * 1000, 1),
        input_tokens=input_tokens, output_tokens=output_tokens)
    return answer, usage


@app.post("/generate")
def generate(body: GenerateRequest, request: Request) -> dict:
    if not has_enough_evidence(body.chunks, MIN_SCORE):
        return abstain("low_retrieval_score")  # saves an LLM call
    answer, usage = ask_llm(request.app.state.http, body)
    if is_abstention(answer):
        return abstain("llm_found_no_answer", usage)
    cleaned = clean_citations(answer, body.chunks)
    if cleaned.dropped:
        log("citations_dropped", logging.WARNING, citations=cleaned.dropped)
    if not cleaned.cited:
        log("answer_without_citations", logging.WARNING)
    return {"answer": cleaned.answer, "abstained": False,
            "sources": [to_source(c) for c in cleaned.sources],
            "usage": usage, "model": MODEL}

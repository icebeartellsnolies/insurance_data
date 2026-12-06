"""Call an OpenAI-compatible chat API (Groq)."""
import logging
import time

import httpx

from common.config import env_float, env_int, env_str
from common.logs import log

BASE_URL = env_str("LLM_BASE_URL", "https://api.groq.com/openai/v1")
MODEL = env_str("LLM_MODEL", "openai/gpt-oss-120b")
API_KEY = env_str("GROQ_API_KEY")
MAX_TOKENS = env_int("LLM_MAX_TOKENS", 1500)
REASONING_EFFORT = env_str("LLM_REASONING_EFFORT")  # only for reasoning models
MAX_ATTEMPTS = env_int("LLM_MAX_ATTEMPTS", 3)
RETRY_BASE_SECONDS = env_float("LLM_RETRY_BASE_SECONDS", 2)
RETRY_MAX_SECONDS = env_float("LLM_RETRY_MAX_SECONDS", 15)
TOTAL_BUDGET_SECONDS = env_float("LLM_TOTAL_BUDGET_SECONDS", 45)  # gateway waits 60


class LLMError(Exception):
    def __init__(self, status: int, message: str, retryable: bool = False,
                 retry_after: float | None = None):
        super().__init__(message)
        self.status = status
        self.retryable = retryable
        self.retry_after = retry_after


def build_payload(messages: list[dict]) -> dict:
    payload = {"model": MODEL, "messages": messages,
               "temperature": 0, "max_completion_tokens": MAX_TOKENS}
    if REASONING_EFFORT:
        payload["reasoning_effort"] = REASONING_EFFORT
    return payload


def send(client: httpx.Client, payload: dict) -> httpx.Response:
    try:
        return client.post(f"{BASE_URL}/chat/completions", json=payload,
                           headers={"Authorization": f"Bearer {API_KEY}"})
    except httpx.TimeoutException as exc:
        log("llm_api_timeout", logging.ERROR, error=repr(exc))
        raise LLMError(504, "The LLM API timed out", retryable=True) from exc
    except httpx.HTTPError as exc:
        log("llm_api_unreachable", logging.ERROR, error=repr(exc))
        raise LLMError(502, "The LLM API is unreachable", retryable=True) from exc


def check(response: httpx.Response) -> None:
    if not response.is_error:
        return
    log("llm_api_error", logging.ERROR, status=response.status_code,
        body=response.text[:300])
    if response.status_code == 429:
        raise LLMError(429, "LLM rate limit reached, try again shortly",
                       retryable=True, retry_after=parse_retry_after(response))
    raise LLMError(502, f"The LLM API returned {response.status_code}",
                   retryable=response.status_code >= 500)


def parse_retry_after(response: httpx.Response) -> float | None:
    try:
        return float(response.headers.get("retry-after", ""))
    except ValueError:
        return None


def retry_delay(attempt: int, error: LLMError) -> float:
    """Seconds to wait after a failed attempt (1-based): the server's hint, else exponential."""
    wanted = error.retry_after or RETRY_BASE_SECONDS * 2 ** (attempt - 1)
    return min(wanted, RETRY_MAX_SECONDS)


def request_once(client: httpx.Client, messages: list[dict]) -> httpx.Response:
    response = send(client, build_payload(messages))
    check(response)
    return response


def request_with_retries(client: httpx.Client, messages: list[dict]) -> httpx.Response:
    """At most MAX_ATTEMPTS tries inside TOTAL_BUDGET_SECONDS; then a clean 503."""
    started = time.monotonic()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return request_once(client, messages)
        except LLMError as exc:
            if not exc.retryable:
                raise
            delay = retry_delay(attempt, exc)
            out_of_time = time.monotonic() - started + delay > TOTAL_BUDGET_SECONDS
            if attempt == MAX_ATTEMPTS or out_of_time:
                log("llm_gave_up", logging.ERROR, attempts=attempt, error=str(exc))
                raise LLMError(503, "The LLM service is unavailable, try again shortly") from exc
            log("llm_retry", logging.WARNING, attempt=attempt, wait_s=delay, error=str(exc))
            time.sleep(delay)
    raise AssertionError("unreachable")  # MAX_ATTEMPTS is at least 1


def call_llm(client: httpx.Client, messages: list[dict]) -> tuple[str, dict]:
    """Return (answer text, token usage)."""
    if not API_KEY:
        raise LLMError(503, "GROQ_API_KEY is not set")
    data = request_with_retries(client, messages).json()
    answer = (data["choices"][0]["message"].get("content") or "").strip()
    if not answer:
        raise LLMError(502, "The LLM returned an empty answer")
    return answer, data.get("usage", {})

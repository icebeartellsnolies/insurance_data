"""Call an OpenAI-compatible chat API (Groq)."""
import logging
import re
import threading
import time
from collections import deque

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
# Per-process budget, sent before each call. Groq's limits are per API key, so with N
# generation replicas set each replica to (plan limit / N). Check the limits in the Groq console.
TOKENS_PER_MINUTE = env_int("LLM_TOKENS_PER_MINUTE", 6000)
REQUESTS_PER_MINUTE = env_int("LLM_REQUESTS_PER_MINUTE", 30)
LLM_MODE = env_str("LLM_MODE", "live")  # "mock" replaces the API call, for load tests
MOCK_LATENCY_SECONDS = env_float("LLM_MOCK_LATENCY_SECONDS", 1.5)
if LLM_MODE not in ("live", "mock"):  # a typo must not silently spend real tokens
    raise ValueError(f"LLM_MODE must be 'live' or 'mock', not {LLM_MODE!r}")


class RateLimiter:
    """Sliding 60-second window of tokens and requests. Waits instead of sending over budget."""

    def __init__(self, tokens_per_minute: int, requests_per_minute: int,
                 clock=time.monotonic, sleep=time.sleep, window: float = 60.0):
        self.tokens_per_minute = tokens_per_minute
        self.requests_per_minute = requests_per_minute
        self.clock = clock
        self.sleep = sleep
        self.window = window
        self._entries: deque[list] = deque()  # [timestamp, tokens], oldest first
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        while self._entries and now - self._entries[0][0] >= self.window:
            self._entries.popleft()

    def acquire(self, estimate: int) -> tuple[list, float]:
        """Block until the call fits. Return (entry to settle later, seconds waited)."""
        # A single request larger than the whole budget would wait forever; send it alone.
        estimate = min(estimate, self.tokens_per_minute)
        waited = 0.0
        while True:
            with self._lock:
                now = self.clock()
                self._prune(now)
                used = sum(tokens for _, tokens in self._entries)
                if len(self._entries) < self.requests_per_minute and used + estimate <= self.tokens_per_minute:
                    entry = [now, estimate]
                    self._entries.append(entry)
                    return entry, waited
                # Wait until the oldest entry leaves the window, then check again.
                wait = max(self._entries[0][0] + self.window - now, 0.05)
            self.sleep(wait)
            waited += wait

    def settle(self, entry: list, actual_tokens: int) -> None:
        """Replace the estimate with the token count Groq reported."""
        with self._lock:
            entry[1] = actual_tokens


LIMITER = RateLimiter(TOKENS_PER_MINUTE, REQUESTS_PER_MINUTE)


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


def redact(text: str) -> str:
    """Remove the API key from text before it is logged, even if the upstream echoed it."""
    if API_KEY:
        text = text.replace(API_KEY, "[redacted]")
    return re.sub(r"gsk_[A-Za-z0-9_]+", "[redacted]", text)


def check(response: httpx.Response) -> None:
    if not response.is_error:
        return
    log("llm_api_error", logging.ERROR, status=response.status_code,
        body=redact(response.text[:300]))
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


def prompt_tokens(messages: list[dict]) -> int:
    """Rough prompt size: about 4 characters a token."""
    return sum(len(str(m.get("content", ""))) for m in messages) // 4


def estimate_tokens(messages: list[dict]) -> int:
    """Prompt size plus the completion we may get back."""
    return prompt_tokens(messages) + MAX_TOKENS


def request_once(client: httpx.Client, messages: list[dict]) -> httpx.Response:
    entry, waited = LIMITER.acquire(estimate_tokens(messages))
    if waited:
        log("llm_throttled", logging.INFO, wait_s=round(waited, 2))
    response = send(client, build_payload(messages))
    check(response)
    # Keep the estimate if Groq reports no usage; otherwise replace it with the real count.
    total = response.json().get("usage", {}).get("total_tokens")
    if total:
        LIMITER.settle(entry, total)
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


FIRST_PASSAGE = re.compile(r"Passage 1 (\[[^\]]+\])")


def mock_call(messages: list[dict]) -> tuple[str, dict]:
    """Stand-in for the API in load tests: wait a fixed time, cite the first passage.

    The wait blocks a worker thread, like a real call, so the service's thread limits
    behave realistically. The citation keeps the citation cleaner on its normal path.
    """
    time.sleep(MOCK_LATENCY_SECONDS)
    context = str(messages[-1].get("content", "")) if messages else ""
    first = FIRST_PASSAGE.search(context)
    answer = "Mock answer for load testing." + (f" {first.group(1)}" if first else "")
    prompt, completion = prompt_tokens(messages), len(answer) // 4
    usage = {"prompt_tokens": prompt, "completion_tokens": completion,
             "total_tokens": prompt + completion}
    return answer, usage


def call_llm(client: httpx.Client, messages: list[dict]) -> tuple[str, dict]:
    """Return (answer text, token usage)."""
    if LLM_MODE == "mock":  # no key, no rate limiter, no network
        return mock_call(messages)
    if not API_KEY:
        raise LLMError(503, "GROQ_API_KEY is not set")
    data = request_with_retries(client, messages).json()
    answer = (data["choices"][0]["message"].get("content") or "").strip()
    if not answer:
        raise LLMError(502, "The LLM returned an empty answer")
    return answer, data.get("usage", {})

import httpx
import pytest

from services.generation import llm
from services.generation.citations import clean_citations
from services.generation.prompt import build_messages


def make_client(statuses, headers=None):
    """A client whose API replies with the given status codes in order."""
    calls = []

    def handler(request):
        calls.append(request)
        status = statuses[min(len(calls), len(statuses)) - 1]
        if status == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if status == 200:
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "Yes [Home, page 3]."}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2}})
        return httpx.Response(status, headers=headers or {}, text="error")

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


@pytest.fixture(autouse=True)
def fast_llm(monkeypatch):
    monkeypatch.setattr(llm, "API_KEY", "test-key")
    # No rate limit here: these tests check retries, not pacing (see test_llm_limiter.py).
    monkeypatch.setattr(llm, "LIMITER", llm.RateLimiter(10**9, 10**9, sleep=lambda s: None))
    monkeypatch.setattr(llm, "MAX_ATTEMPTS", 3)
    monkeypatch.setattr(llm, "TOTAL_BUDGET_SECONDS", 45)
    waits = []
    monkeypatch.setattr(llm.time, "sleep", waits.append)
    return waits


def test_rate_limit_is_retried_then_succeeds(fast_llm):
    client, calls = make_client([429, 429, 200])
    answer, usage = llm.call_llm(client, [])
    assert answer == "Yes [Home, page 3]."
    assert len(calls) == 3
    assert fast_llm == [2, 4]  # exponential backoff


def test_retry_after_header_sets_the_wait(fast_llm):
    client, _ = make_client([429, 200], headers={"retry-after": "7"})
    llm.call_llm(client, [])
    assert fast_llm == [7]


def test_wait_is_capped(fast_llm):
    client, _ = make_client([429, 200], headers={"retry-after": "600"})
    llm.call_llm(client, [])
    assert fast_llm == [llm.RETRY_MAX_SECONDS]


def test_gives_up_after_the_attempt_limit_with_503():
    client, calls = make_client([429])
    with pytest.raises(llm.LLMError) as caught:
        llm.call_llm(client, [])
    assert caught.value.status == 503
    assert len(calls) == 3


def test_timeout_and_server_errors_are_retried():
    client, calls = make_client(["timeout", 502, 200])
    assert llm.call_llm(client, [])[0].startswith("Yes")
    assert len(calls) == 3


def test_client_errors_are_not_retried():
    client, calls = make_client([401])
    with pytest.raises(llm.LLMError) as caught:
        llm.call_llm(client, [])
    assert caught.value.status == 502
    assert len(calls) == 1


def test_stops_early_when_the_time_budget_is_spent(monkeypatch):
    monkeypatch.setattr(llm, "TOTAL_BUDGET_SECONDS", 1)
    client, calls = make_client([429])
    with pytest.raises(llm.LLMError) as caught:
        llm.call_llm(client, [])
    assert caught.value.status == 503
    assert len(calls) == 1


def test_missing_key_fails_fast(monkeypatch):
    monkeypatch.setattr(llm, "API_KEY", "")
    client, calls = make_client([200])
    with pytest.raises(llm.LLMError) as caught:
        llm.call_llm(client, [])
    assert caught.value.status == 503
    assert not calls


HOME_CHUNK = {"title": "Home Insurance Policy", "page": 3, "page_end": 3,
              "section": "Any", "score": 0.9, "text": "Theft is covered."}


def forbidden_client():
    """A client that fails the test if anything uses the network."""
    def handler(request):
        raise AssertionError("mock mode must not make an HTTP call")
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def mock_mode(monkeypatch):
    monkeypatch.setattr(llm, "LLM_MODE", "mock")
    monkeypatch.setattr(llm, "MOCK_LATENCY_SECONDS", 1.5)
    monkeypatch.setattr(llm, "API_KEY", "")  # mock needs no key
    monkeypatch.setattr(llm, "LIMITER", None)  # mock must not touch the limiter


def test_mock_mode_makes_no_http_call_and_waits(mock_mode, fast_llm):
    answer, usage = llm.call_llm(forbidden_client(), build_messages("Is theft covered?", [HOME_CHUNK]))
    assert fast_llm == [1.5]
    assert answer.startswith("Mock answer")
    assert usage["prompt_tokens"] > 0
    assert usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"]


def test_mock_answer_cites_the_first_passage_and_survives_the_citation_cleaner(mock_mode):
    answer, _ = llm.call_llm(forbidden_client(), build_messages("Is theft covered?", [HOME_CHUNK]))
    assert "[Home Insurance Policy, page 3]" in answer
    cleaned = clean_citations(answer, [HOME_CHUNK])
    assert cleaned.cited and not cleaned.dropped


def test_mock_mode_without_passages_still_answers(mock_mode):
    answer, _ = llm.call_llm(forbidden_client(), [])
    assert answer.startswith("Mock answer")

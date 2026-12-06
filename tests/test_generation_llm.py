import httpx
import pytest

from services.generation import llm, prompt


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


def test_full_width_brackets_become_square():
    text = "Covered 【Home Policy, page 3】 and excluded 【Home Policy, page 9】."
    assert prompt.normalise_citations(text) == (
        "Covered [Home Policy, page 3] and excluded [Home Policy, page 9].")

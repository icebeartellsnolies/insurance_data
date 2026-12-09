"""The Groq API key must never appear in log output, including on error paths."""
import io
import logging

import httpx
import pytest

from common.logs import JsonFormatter
from services.generation import llm

SECRET = "gsk_test_SECRET_do_not_log_1234567890"


@pytest.fixture
def captured(monkeypatch):
    """Capture exactly what the service writes: the JSON lines from JsonFormatter."""
    monkeypatch.setattr(llm, "API_KEY", SECRET)
    monkeypatch.setattr(llm, "LIMITER", llm.RateLimiter(10**9, 10**9, sleep=lambda s: None))
    monkeypatch.setattr(llm, "MAX_ATTEMPTS", 2)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(JsonFormatter("test"))
    root = logging.getLogger()
    root.addHandler(handler)
    yield buffer
    root.removeHandler(handler)


def run_call(handler_fn):
    client = httpx.Client(transport=httpx.MockTransport(handler_fn))
    return llm.call_llm(client, [{"role": "user", "content": "q"}])


def test_key_not_logged_when_upstream_echoes_it(captured):
    # Some upstream errors echo the request back. The logged body must not carry the key.
    def handler(request):
        return httpx.Response(500, text=f"internal error for {request.headers.get('authorization')}")

    with pytest.raises(llm.LLMError):
        run_call(handler)
    text = captured.getvalue()
    assert "llm_api_error" in text  # sanity: we really captured the error log
    assert SECRET not in text


def test_key_not_logged_on_timeout(captured):
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(llm.LLMError):
        run_call(handler)
    text = captured.getvalue()
    assert "llm_api_timeout" in text
    assert SECRET not in text


def test_key_not_logged_on_rejected_key(captured):
    def handler(request):
        return httpx.Response(401, json={"error": {"message": "Invalid API Key"}})

    with pytest.raises(llm.LLMError):
        run_call(handler)
    text = captured.getvalue()
    assert "llm_api_error" in text
    assert SECRET not in text

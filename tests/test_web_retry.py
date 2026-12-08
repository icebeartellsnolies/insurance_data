"""Bounded retries in common.web.call_service."""
import httpx
import pytest
from fastapi import HTTPException

from common import web


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch):
    monkeypatch.setattr(web, "RETRY_BACKOFF_SECONDS", 0)


def client_with(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_retry_recovers_after_one_timeout():
    attempts = []

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            raise httpx.ReadTimeout("slow replica", request=request)
        return httpx.Response(200, json={"vectors": [[0.1]]})

    result = web.post_service(client_with(handler), "http://embedding/embed",
                              json={"texts": ["q"]}, retries=1)
    assert result == {"vectors": [[0.1]]}
    assert len(attempts) == 2


def test_gives_up_after_the_retry_limit_with_504():
    attempts = []

    def handler(request):
        attempts.append(request)
        raise httpx.ReadTimeout("always slow", request=request)

    with pytest.raises(HTTPException) as caught:
        web.post_service(client_with(handler), "http://embedding/embed",
                         json={"texts": ["q"]}, retries=2)
    assert caught.value.status_code == 504
    assert len(attempts) == 3  # first try plus two retries


def test_no_retry_by_default():
    attempts = []

    def handler(request):
        attempts.append(request)
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(HTTPException) as caught:
        web.post_service(client_with(handler), "http://embedding/embed",
                         json={"texts": ["q"]})
    assert caught.value.status_code == 504
    assert len(attempts) == 1

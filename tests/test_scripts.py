import httpx
import pytest

from scripts import ask, ingest
from services.retrieval import routing


def fake_gateway(*responses: httpx.Response) -> httpx.Client:
    queue = list(responses)
    return httpx.Client(transport=httpx.MockTransport(lambda request: queue.pop(0)))


def test_every_upload_title_is_one_the_router_knows():
    known = {routing.DOMESTIC, routing.INTERNATIONAL, routing.HOME,
             routing.MOTOR, routing.ACCIDENT}
    assert set(ingest.TITLES.values()) == known


def test_find_files_reports_missing_pdfs(tmp_path):
    with pytest.raises(FileNotFoundError, match="Home-Insurance"):
        ingest.find_files(tmp_path)


def test_ask_retries_a_rate_limit_then_succeeds():
    client = fake_gateway(httpx.Response(429, text="slow down"),
                          httpx.Response(200, json={"answer": "ok"}))
    assert ask.ask(client, "http://gateway", "q", wait=0) == {"answer": "ok"}


def test_ask_gives_up_after_the_retry_limit():
    client = fake_gateway(*[httpx.Response(429, text="slow")] * 3)
    with pytest.raises(RuntimeError, match="429"):
        ask.ask(client, "http://gateway", "q", retries=2, wait=0)


def test_ask_does_not_retry_a_bad_request():
    client = fake_gateway(httpx.Response(422, text="too short"))
    with pytest.raises(RuntimeError, match="422"):
        ask.ask(client, "http://gateway", "q", wait=0)


def test_format_source_shows_a_page_range_only_when_it_spans_pages():
    one = {"title": "Home", "page": 4, "page_end": 4, "score": 0.5}
    many = {"title": "Home", "page": 4, "page_end": 5, "score": 0.5}
    assert "page 4 " in ask.format_source(one)
    assert "page 4-5" in ask.format_source(many)

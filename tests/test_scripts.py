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


def accepted(status: str) -> httpx.Response:
    return httpx.Response(202 if status == "queued" else 200,
                          json={"job_id": "j1", "doc_id": "j1", "status": status})


def job_status(status: str, **extra) -> httpx.Response:
    return httpx.Response(200, json={"job_id": "j1", "status": status, **extra})


def run_ingest(tmp_path, *responses: httpx.Response) -> int:
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    return ingest.run(fake_gateway(*responses), "http://gateway", [(pdf, "Home")],
                      timeout=60, interval=0)


def test_ingest_polls_until_the_job_is_done(tmp_path, capsys):
    summary = {"pages": 3, "ocr_pages": 1, "chunks": 7}
    code = run_ingest(tmp_path, accepted("queued"), job_status("queued"),
                      job_status("running"), job_status("done", summary=summary))

    assert code == 0
    assert "OK      Home: 3 pages (1 OCR), 7 chunks" in capsys.readouterr().out


def test_ingest_skips_a_document_that_is_already_indexed(tmp_path, capsys):
    code = run_ingest(tmp_path, accepted("already_indexed"))

    assert code == 0
    assert "SKIP    Home: already indexed" in capsys.readouterr().out


def test_ingest_exits_1_when_a_job_fails(tmp_path, capsys):
    code = run_ingest(tmp_path, accepted("queued"),
                      job_status("failed", error="Could not read this PDF"))

    assert code == 1
    assert "FAILED  Home: Could not read this PDF" in capsys.readouterr().err


def test_ingest_exits_1_when_the_upload_is_rejected(tmp_path, capsys):
    code = run_ingest(tmp_path, httpx.Response(413, text="too large"))

    assert code == 1
    assert "FAILED  Home" in capsys.readouterr().err


def test_ingest_gives_up_on_a_job_that_never_finishes(tmp_path, capsys):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: accepted("queued") if request.method == "POST"
        else job_status("running")))

    code = ingest.run(client, "http://gateway", [(pdf, "Home")], timeout=0, interval=0)

    assert code == 1
    assert "timed out" in capsys.readouterr().err

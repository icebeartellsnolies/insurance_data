import json
import re

import httpx
import pymupdf
import pytest
from fakeredis import FakeServer, FakeStrictRedis
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from rq import Queue, SimpleWorker
from rq.job import JobStatus

from common import config
from services.ingestion import app as ingestion_app
from services.ingestion import jobs, queueing
from services.ingestion.chunking import Chunk
from services.ingestion.indexing import build_points, is_indexed, store_points

attempts: list[str] = []


def always_fails():
    attempts.append("run")
    raise RuntimeError("embedding service is down")


def succeeds():
    attempts.append("run")
    return {"pages": 1, "ocr_pages": 0, "chunks": 2}


def words(text: str) -> list[tuple[int, int]]:
    return [match.span() for match in re.finditer(r"\S+", text)]


def make_pdf(text: str) -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), text)
    return document.tobytes()


def run_worker(queue: Queue) -> None:
    SimpleWorker([queue], connection=queue.connection).work(burst=True)


@pytest.fixture(autouse=True)
def reset_attempts():
    attempts.clear()


@pytest.fixture
def queue():
    return Queue("test", connection=FakeStrictRedis(server=FakeServer()))


@pytest.fixture
def qdrant():
    return QdrantClient(":memory:")


@pytest.fixture
def no_waiting(monkeypatch):
    monkeypatch.setattr(queueing, "RETRY_INTERVALS", [0, 0])


def index_fake_document(qdrant, doc_id: str) -> None:
    chunk = Chunk(index=0, text="text", page=1, page_end=1, section="S")
    points = build_points(doc_id, "Title", [chunk], [[0.1, 0.2, 0.3, 0.4]])
    store_points(qdrant, config.collection_name(), points)


def submit(queue, qdrant, tmp_path, data=b"%PDF-1.4 junk"):
    return queueing.submit(queue, qdrant, data, "Title", tmp_path)


# --- duplicate detection ---------------------------------------------------

def test_is_indexed_is_false_when_the_collection_does_not_exist(qdrant):
    assert not is_indexed(qdrant, "missing", "abc")


def test_is_indexed_matches_only_the_same_document(qdrant):
    index_fake_document(qdrant, "abc")
    assert is_indexed(qdrant, config.collection_name(), "abc")
    assert not is_indexed(qdrant, config.collection_name(), "other")


def test_an_already_indexed_file_is_not_queued(queue, qdrant, tmp_path):
    data = b"already here"
    index_fake_document(qdrant, queueing.document_id(data))

    result = submit(queue, qdrant, tmp_path, data)

    assert result["status"] == "already_indexed"
    assert queue.count == 0
    assert list(tmp_path.iterdir()) == []


def test_the_same_file_submitted_twice_while_queued_makes_one_job(queue, qdrant, tmp_path):
    first = submit(queue, qdrant, tmp_path)
    second = submit(queue, qdrant, tmp_path)

    assert first["job_id"] == second["job_id"] == first["doc_id"]
    assert second["status"] == "queued"
    assert queue.count == 1


def test_a_failed_job_is_queued_again_when_the_file_is_uploaded_again(
        queue, qdrant, tmp_path):
    submit(queue, qdrant, tmp_path)
    run_worker(queue)
    assert queue.failed_job_registry.count == 1

    again = submit(queue, qdrant, tmp_path)

    assert again["status"] == "queued"
    assert queue.count == 1
    assert queue.failed_job_registry.count == 0


# --- retries ---------------------------------------------------------------

def test_the_retry_policy_means_three_attempts_with_backoff():
    policy = queueing.retry_policy()
    assert policy.max == 2  # two retries after the first attempt
    assert policy.intervals == [10, 30]


def test_a_failing_job_runs_three_times_then_stays_failed(queue, no_waiting):
    job = queue.enqueue(always_fails, retry=queueing.retry_policy())

    run_worker(queue)

    assert len(attempts) == 3
    assert queue.failed_job_registry.count == 1
    assert job.id in queue.failed_job_registry.get_job_ids()


def test_a_corrupt_pdf_runs_once_and_the_worker_moves_on(
        queue, qdrant, tmp_path, no_waiting, monkeypatch):
    parse_calls = []
    real_parse = jobs.parse_pdf
    monkeypatch.setattr(jobs, "parse_pdf",
                        lambda data: parse_calls.append(1) or real_parse(data))
    bad = submit(queue, qdrant, tmp_path)
    good = queue.enqueue(succeeds)

    run_worker(queue)

    assert len(parse_calls) == 1
    failed = queueing.describe(queue.fetch_job(bad["job_id"]))
    assert failed["status"] == "failed"
    assert failed["error"] == "Could not read this PDF"
    assert (tmp_path / f"{bad['doc_id']}.pdf").exists()  # kept for inspection
    assert queueing.describe(good)["status"] == "done"


def test_an_empty_file_is_a_permanent_error(tmp_path):
    empty = tmp_path / "empty.pdf"
    empty.write_bytes(b"")
    with pytest.raises(jobs.PermanentError, match="empty"):
        jobs.index_document(empty, "id", "Title")


# --- the whole job, without network -----------------------------------------

def test_index_document_stores_the_chunks_and_removes_the_file(
        monkeypatch, qdrant, tmp_path):
    def embed(request: httpx.Request) -> httpx.Response:
        texts = json.loads(request.content)["texts"]
        return httpx.Response(200, json={"vectors": [[0.1, 0.2, 0.3, 0.4]] * len(texts)})

    monkeypatch.setattr(jobs, "get_qdrant", lambda: qdrant)
    monkeypatch.setattr(jobs, "get_tokenize", lambda: words)
    monkeypatch.setattr(jobs, "get_http",
                        lambda: httpx.Client(transport=httpx.MockTransport(embed)))
    path = tmp_path / "doc.pdf"
    path.write_bytes(make_pdf("Section 1 Cover. This policy covers theft of the insured car."))

    summary = jobs.index_document(path, "doc1", "Motor")

    assert summary["pages"] == 1 and summary["chunks"] >= 1
    assert is_indexed(qdrant, config.collection_name(), "doc1")
    assert not path.exists()


# --- status ----------------------------------------------------------------

@pytest.mark.parametrize("rq_status, expected", [
    ("queued", "queued"), ("deferred", "queued"), ("scheduled", "queued"),
    ("started", "running"), ("finished", "done"),
    ("failed", "failed"), ("stopped", "failed"), ("canceled", "failed"),
])
def test_status_of_maps_every_rq_status(rq_status, expected):
    assert queueing.status_of(rq_status) == expected


def test_describe_reports_each_stage(queue, no_waiting):
    job = queue.enqueue(succeeds)
    assert queueing.describe(job) == {"job_id": job.id, "status": "queued"}

    job.set_status(JobStatus.SCHEDULED)
    assert queueing.describe(job)["status"] == "queued"
    job.set_status(JobStatus.STARTED)
    assert queueing.describe(job)["status"] == "running"

    job.set_status(JobStatus.QUEUED)
    run_worker(queue)
    done = queueing.describe(queue.fetch_job(job.id))
    assert done["status"] == "done" and done["summary"]["chunks"] == 2


def test_describe_gives_a_short_error_not_a_traceback(queue, no_waiting):
    job = queue.enqueue(always_fails)
    run_worker(queue)

    failed = queueing.describe(queue.fetch_job(job.id))

    assert failed == {"job_id": job.id, "status": "failed",
                      "error": "embedding service is down"}


# --- the HTTP endpoints ------------------------------------------------------

@pytest.fixture
def api(queue, qdrant, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "UPLOAD_DIR", str(tmp_path))
    ingestion_app.app.state.queue = queue
    ingestion_app.app.state.qdrant = qdrant
    return TestClient(ingestion_app.app)


def test_upload_returns_202_then_the_job_can_be_polled(api):
    response = api.post("/documents", files={"file": ("a.pdf", b"%PDF-1.4 junk")})

    assert response.status_code == 202
    job_id = response.json()["job_id"]
    assert api.get(f"/documents/{job_id}").json()["status"] == "queued"


def test_upload_of_an_indexed_file_returns_200(api, qdrant):
    data = b"already here"
    index_fake_document(qdrant, queueing.document_id(data))

    response = api.post("/documents", files={"file": ("a.pdf", data)})

    assert response.status_code == 200
    assert response.json()["status"] == "already_indexed"


def test_an_empty_upload_is_rejected(api):
    assert api.post("/documents", files={"file": ("a.pdf", b"")}).status_code == 400


def test_an_unknown_job_is_404(api):
    assert api.get("/documents/nope").status_code == 404

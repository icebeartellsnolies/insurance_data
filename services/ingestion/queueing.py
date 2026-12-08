"""Hand uploads to the workers and report on their jobs."""
import uuid
from functools import lru_cache
from pathlib import Path

from qdrant_client import QdrantClient
from redis import Redis
from rq import Queue, Retry
from rq.job import Job, JobStatus

from common import config
from services.ingestion.indexing import document_id, is_indexed
from services.ingestion.jobs import index_document

QUEUE_NAME = "ingestion"
RETRY_INTERVALS = [10, 30]  # seconds between attempts, so 3 attempts in all
RESULT_TTL_SECONDS = 24 * 3600  # how long a finished job stays visible
ERROR_MAX_CHARS = 200

STATUS_NAMES = {
    JobStatus.QUEUED: "queued",
    JobStatus.DEFERRED: "queued",
    JobStatus.SCHEDULED: "queued",
    JobStatus.STARTED: "running",
    JobStatus.FINISHED: "done",
    JobStatus.FAILED: "failed",
    JobStatus.STOPPED: "failed",
    JobStatus.CANCELED: "failed",
}
ACTIVE = {"queued", "running"}


@lru_cache(maxsize=1)
def get_queue() -> Queue:
    redis = Redis.from_url(config.REDIS_URL, socket_connect_timeout=2)
    return Queue(QUEUE_NAME, connection=redis)


def retry_policy() -> Retry:
    """Retry(max=N) means N extra tries, so two retries make three attempts."""
    return Retry(max=len(RETRY_INTERVALS), interval=RETRY_INTERVALS)


def status_of(rq_status: str) -> str:
    return STATUS_NAMES[JobStatus(rq_status)]


def short_error(job: Job) -> str:
    """The last line of the traceback, without the exception's module path."""
    result = job.latest_result()
    lines = (result.exc_string or "").strip().splitlines() if result else []
    message = lines[-1].split(": ", 1)[-1] if lines else "The job failed"
    return message[:ERROR_MAX_CHARS]


def describe(job: Job) -> dict:
    status = status_of(job.get_status())
    body = {"job_id": job.id, "status": status}
    if status == "done":
        body["summary"] = job.return_value()
    if status == "failed":
        body["error"] = short_error(job)
    return body


def save_upload(data: bytes, doc_id: str, upload_dir: Path) -> Path:
    """Name the file by its hash. Write aside and rename, so no one reads half a file."""
    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / f"{doc_id}.pdf"
    temp = upload_dir / f"{doc_id}.{uuid.uuid4().hex}.tmp"
    temp.write_bytes(data)
    temp.replace(path)
    return path


def find_active_job(queue: Queue, doc_id: str) -> Job | None:
    """A waiting or running job for this document. An old finished or failed one is
    deleted, so the new upload can reuse the job ID."""
    job = queue.fetch_job(doc_id)
    if job is None:
        return None
    if status_of(job.get_status()) in ACTIVE:
        return job
    job.delete()
    return None


def enqueue_upload(queue: Queue, path: Path, doc_id: str, title: str) -> Job:
    return queue.enqueue(
        index_document, path, doc_id, title,
        job_id=doc_id,
        retry=retry_policy(),
        job_timeout=config.JOB_TIMEOUT_SECONDS,
        result_ttl=RESULT_TTL_SECONDS,
    )


def submit(queue: Queue, qdrant: QdrantClient, data: bytes, title: str,
           upload_dir: Path) -> dict:
    doc_id = document_id(data)
    if is_indexed(qdrant, config.collection_name(), doc_id):
        return {"job_id": doc_id, "doc_id": doc_id, "status": "already_indexed"}
    job = find_active_job(queue, doc_id)
    if job is None:
        path = save_upload(data, doc_id, upload_dir)
        job = enqueue_upload(queue, path, doc_id, title)
    return {"job_id": job.id, "doc_id": doc_id, "status": status_of(job.get_status())}

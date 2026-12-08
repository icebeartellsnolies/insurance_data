"""Upload the policy PDFs through the gateway and wait for them to be indexed.

Run from the repo root:  python -m scripts.ingest [--url http://localhost:8080]

The titles must match services/retrieval/routing.py, which uses them to search
only the policy a question names. All files are submitted first, so the workers
run in parallel; then each job is polled until it is done or failed. A file that
is already indexed is skipped, because the document ID comes from its contents.
"""
import argparse
import sys
import time
from pathlib import Path

import httpx

from services.retrieval import routing

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
POLL_SECONDS = 2
TIMEOUT_SECONDS = 30 * 60

TITLES = {
    "Domestic-Air-Travel-Policy-Wording.pdf": routing.DOMESTIC,
    "Policy-Wording-ScheduleEx.-Countries.pdf": routing.INTERNATIONAL,
    "Home-Insurance-Policy-Wording.pdf": routing.HOME,
    "Motor-Insurance-Policy-Wording.pdf": routing.MOTOR,
    "Personal-Accident-Insurance-Policy-Wording.pdf": routing.ACCIDENT,
}


def find_files(data_dir: Path) -> list[tuple[Path, str]]:
    """(path, title) for every known PDF. Raises if one is missing."""
    missing = [name for name in TITLES if not (data_dir / name).is_file()]
    if missing:
        raise FileNotFoundError(f"Missing in {data_dir}: {', '.join(missing)}")
    return [(data_dir / name, title) for name, title in TITLES.items()]


def upload(client: httpx.Client, url: str, path: Path, title: str) -> dict:
    with path.open("rb") as handle:
        response = client.post(f"{url}/documents", data={"title": title},
                               files={"file": (path.name, handle, "application/pdf")})
    response.raise_for_status()
    return response.json()


def fetch_status(client: httpx.Client, url: str, job_id: str) -> dict:
    response = client.get(f"{url}/documents/{job_id}")
    response.raise_for_status()
    return response.json()


def wait_for_job(client: httpx.Client, url: str, job_id: str,
                 deadline: float, interval: float) -> dict:
    """Poll until the job is done or failed. A job past the deadline counts as failed."""
    while True:
        status = fetch_status(client, url, job_id)
        if status["status"] in ("done", "failed"):
            return status
        if time.monotonic() > deadline:
            return {"status": "failed", "error": "timed out waiting for the job"}
        time.sleep(interval)


def report(title: str, status: dict, seconds: float) -> bool:
    """Print one line for the document. Returns True unless it failed."""
    if status["status"] == "failed":
        print(f"FAILED  {title}: {status['error']}", file=sys.stderr)
        return False
    if status["status"] == "already_indexed":
        print(f"SKIP    {title}: already indexed")
        return True
    summary = status["summary"]
    print(f"OK      {title}: {summary['pages']} pages "
          f"({summary['ocr_pages']} OCR), {summary['chunks']} chunks, {seconds:.0f}s")
    return True


def submit_all(client: httpx.Client, url: str,
               files: list[tuple[Path, str]]) -> tuple[dict[str, dict], int]:
    """Upload every file. Returns {title: server reply} and the number that failed."""
    accepted, failed = {}, 0
    for path, title in files:
        try:
            accepted[title] = upload(client, url, path, title)
        except httpx.HTTPError as exc:
            failed += 1
            print(f"FAILED  {title}: {exc}", file=sys.stderr)
    return accepted, failed


def run(client: httpx.Client, url: str, files: list[tuple[Path, str]],
        timeout: float = TIMEOUT_SECONDS, interval: float = POLL_SECONDS) -> int:
    """Returns the process exit code: 1 if any document failed."""
    started = time.monotonic()
    accepted, failed = submit_all(client, url, files)
    for title, reply in accepted.items():
        try:
            if reply["status"] != "already_indexed":
                reply = wait_for_job(client, url, reply["job_id"],
                                     started + timeout, interval)
        except httpx.HTTPError as exc:
            reply = {"status": "failed", "error": str(exc)}
        if not report(title, reply, time.monotonic() - started):
            failed += 1
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8080", help="gateway URL")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    args = parser.parse_args(argv)

    try:
        files = find_files(args.data_dir)
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 1
    with httpx.Client(timeout=60) as client:
        return run(client, args.url, files)


if __name__ == "__main__":
    sys.exit(main())

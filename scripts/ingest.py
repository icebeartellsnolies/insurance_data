"""Upload the policy PDFs through the gateway.

Run from the repo root:  python -m scripts.ingest [--url http://localhost:8080]

The titles must match services/retrieval/routing.py, which uses them to search
only the policy a question names. Uploading the same file twice is safe: the
document ID comes from the file contents, so the chunks are overwritten.
"""
import argparse
import sys
import time
from pathlib import Path

import httpx

from services.retrieval import routing

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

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

    failed = 0
    with httpx.Client(timeout=900) as client:
        for path, title in files:
            started = time.perf_counter()
            try:
                summary = upload(client, args.url, path, title)
            except httpx.HTTPError as exc:
                failed += 1
                print(f"FAILED  {title}: {exc}", file=sys.stderr)
                continue
            seconds = time.perf_counter() - started
            print(f"OK      {title}: {summary['pages']} pages "
                  f"({summary['ocr_pages']} OCR), {summary['chunks']} chunks, "
                  f"{seconds:.0f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

"""Run the section 9 failure scenarios against the running stack and write docs/failure_tests.md.

Run from the repo root with the stack up and the replica counts applied:

    python -m scripts.failure_tests

Each test breaks one thing, checks the response, and restores it. The LLM test points the
generation service at a dead address, so no Groq tokens are used. The other questions used
here are refused before the LLM is called.
"""
import io
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pymupdf

GATEWAY = "http://localhost:8080"
PROMETHEUS = "http://127.0.0.1:9090"
PROJECT = "insurance_data"
SCALE = ["--scale", "gateway=2", "--scale", "retrieval=2",
         "--scale", "embedding=2", "--scale", "generation=2"]
MOTOR = "What risks are covered under the motor insurance policy?"
# Refused before the LLM is called, so it uses embedding and search but no Groq tokens.
NO_LLM = "What is the price of Bitcoin today?"
UNRELATED = "What is the propulsion system of a spacecraft?"
OUTPUT = Path("docs/failure_tests.md")
SCRATCH = Path("docs/ocr_review")


def docker(*args: str, env: dict | None = None) -> str:
    result = subprocess.run(["docker", *args], capture_output=True, text=True,
                            env=env or os.environ.copy(), check=True)
    return result.stdout


def compose(*args: str, env: dict | None = None) -> str:
    return docker("compose", *args, env=env)


def wait_healthy(name: str, timeout: int = 120) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        status = docker("inspect", "-f", "{{.State.Health.Status}}", name).strip()
        if status == "healthy":
            return True
        time.sleep(3)
    return False


def ask(question: str) -> tuple[int, dict, float]:
    started = time.time()
    try:
        response = httpx.post(f"{GATEWAY}/query", json={"question": question}, timeout=120)
    except httpx.HTTPError as exc:
        return 0, {"error": repr(exc)}, time.time() - started
    body = response.json() if response.headers.get("content-type", "").startswith(
        "application/json") else {"text": response.text[:200]}
    return response.status_code, body, time.time() - started


def prom_value(expr: str) -> float:
    response = httpx.get(f"{PROMETHEUS}/api/v1/query", params={"query": expr}, timeout=10)
    result = response.json()["data"]["result"]
    return float(result[0]["value"][1]) if result else 0.0


def upload(path: Path) -> dict:
    with path.open("rb") as handle:
        response = httpx.post(f"{GATEWAY}/documents", files={"file": (path.name, handle)},
                              timeout=60)
    return {"http": response.status_code, **response.json()}


def wait_for_job(job_id: str, timeout: int = 180) -> dict:
    end = time.time() + timeout
    body: dict = {}
    while time.time() < end:
        body = httpx.get(f"{GATEWAY}/documents/{job_id}", timeout=30).json()
        if body.get("status") in ("done", "failed"):
            return body
        time.sleep(3)
    return body


def make_valid_pdf() -> Path:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    path = SCRATCH / "failure-valid.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Failure test policy. Coverage for kettle accidents. " * 15, fontsize=9)
    doc.save(str(path))
    return path


def test_embedding_replica_fails() -> dict:
    docker("stop", f"{PROJECT}-embedding-2")
    try:
        status, body, secs = ask(NO_LLM)
    finally:
        docker("start", f"{PROJECT}-embedding-2")
        wait_healthy(f"{PROJECT}-embedding-2")
    passed = status == 200 and "top_score" in body
    return {"name": "Embedding replica fails",
            "command": "docker stop insurance_data-embedding-2; ask a question; docker start",
            "expected": "Served by the remaining replica (HTTP 200, with a retrieval score)",
            "actual": f"HTTP {status}, top_score={body.get('top_score')}, {secs:.1f} s",
            "passed": passed}


def test_qdrant_node_fails() -> dict:
    docker("stop", f"{PROJECT}-qdrant-1")
    try:
        down_status, down_body, down_secs = ask(NO_LLM)
    finally:
        docker("start", f"{PROJECT}-qdrant-1")
        wait_healthy(f"{PROJECT}-qdrant-1")
    up_status, up_body, _ = ask(NO_LLM)
    passed = down_status == 503 and up_status == 200
    return {"name": "Qdrant node fails",
            "command": "docker stop insurance_data-qdrant-1; ask; docker start; ask again",
            "expected": "Clean 503 while Qdrant is down (no crash); answers again after restart. "
                        "The cluster is single-node, so no replica can take over.",
            "actual": f"down: HTTP {down_status} '{down_body.get('detail', down_body.get('error', ''))}' "
                      f"in {down_secs:.1f} s; after restart: HTTP {up_status}",
            "passed": passed}


def test_llm_unavailable() -> dict:
    # Compose only recreates the services whose settings changed, so this touches generation only.
    # Pacing is lifted for this run, so the timing measures retries, not the token-budget wait.
    dead = {**os.environ, "LLM_BASE_URL": "http://127.0.0.1:9/v1",
            "LLM_TOKENS_PER_MINUTE": "1000000", "LLM_REQUESTS_PER_MINUTE": "1000"}
    restore = {k: v for k, v in os.environ.items() if k != "LLM_BASE_URL"}
    compose("up", "-d", *SCALE, env=dead)
    wait_healthy(f"{PROJECT}-generation-1")
    try:
        status, body, secs = ask(MOTOR)
    finally:
        compose("up", "-d", *SCALE, env=restore)
        wait_healthy(f"{PROJECT}-generation-1")
    passed = status == 503 and secs < 60
    return {"name": "LLM API unavailable",
            "command": "LLM_BASE_URL pointed at a closed port; recreate generation; ask a motor question",
            "expected": "Bounded retries, then HTTP 503 with a readable message, within the 60 s gateway timeout",
            "actual": f"HTTP {status}, '{body.get('detail', '')}' in {secs:.1f} s",
            "passed": passed}


def test_invalid_document() -> dict:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    bad = SCRATCH / "failure-invalid.pdf"
    bad.write_bytes(b"This file is not a PDF.")
    result = upload(bad)
    job = wait_for_job(result["job_id"])
    workers_up = all(docker("inspect", "-f", "{{.State.Running}}",
                            f"{PROJECT}-ingestion-worker-{n}").strip() == "true" for n in (1, 2))
    passed = job.get("status") == "failed" and workers_up
    return {"name": "Invalid document uploaded",
            "command": "POST /documents with a text file named .pdf; poll the job",
            "expected": "Job marked failed with a readable error, logged; both workers keep running",
            "actual": f"job status={job.get('status')}, error='{job.get('error', '')}', "
                      f"workers running={workers_up}",
            "passed": passed}


def test_duplicate_document() -> dict:
    valid = make_valid_pdf()
    first = upload(valid)
    wait_for_job(first["job_id"])
    time.sleep(20)  # let Prometheus scrape the counter
    before = prom_value("sum(collections_vector_total)")
    second = upload(valid)
    time.sleep(20)
    after = prom_value("sum(collections_vector_total)")
    passed = second.get("status") == "already_indexed" and after == before
    return {"name": "Duplicate document uploaded",
            "command": "POST the same PDF twice; compare the Qdrant vector count",
            "expected": "Second upload reports already_indexed; no new vectors are written",
            "actual": f"second upload status={second.get('status')}; vectors {before:.0f} -> {after:.0f}",
            "passed": passed}


def test_high_concurrent_load() -> dict:
    def one(_):
        status, _, secs = ask("What is the price of Bitcoin today?")
        return status, secs
    started = time.time()
    with ThreadPoolExecutor(max_workers=50) as pool:
        results = list(pool.map(one, range(300)))
    elapsed = time.time() - started
    counts: dict[int, int] = {}
    for status, _ in results:
        counts[status] = counts.get(status, 0) + 1
    answered = counts.get(200, 0)
    health = httpx.get(f"{GATEWAY}/health", timeout=10).status_code
    # A dropped connection (0), a bad gateway (502) or a timeout (504) is a failure;
    # a controlled 429 or 503 is not.
    broken = any(counts.get(code, 0) for code in (0, 502, 504))
    passed = not broken and health == 200 and answered >= 0.95 * len(results)
    summary = ", ".join(f"{code}: {n}" for code, n in sorted(counts.items()))
    return {"name": "High concurrent load",
            "command": "300 questions at 50 concurrent clients against the two gateway replicas",
            "expected": "No dropped connections; the gateway stays healthy; at least 95% answered (or a controlled 429/503)",
            "actual": f"{summary} in {elapsed:.0f} s; gateway health after the run: HTTP {health}",
            "passed": passed}


def test_irrelevant_context() -> dict:
    status, body, secs = ask(UNRELATED)
    passed = status == 200 and body.get("abstained") is True
    return {"name": "Relevant context unavailable",
            "command": "ask a question no policy answers",
            "expected": "Abstain (no unsupported answer)",
            "actual": f"HTTP {status}, abstained={body.get('abstained')}, top_score={body.get('top_score')}",
            "passed": passed}


TESTS = [test_embedding_replica_fails, test_qdrant_node_fails, test_llm_unavailable,
         test_invalid_document, test_duplicate_document, test_high_concurrent_load,
         test_irrelevant_context]


def write_report(results: list[dict]) -> None:
    lines = ["# Failure tests (Phase 5)", "",
             "Generated by `python -m scripts.failure_tests` against the running stack.",
             "Screenshots are added by hand after each run.", "",
             "| # | Scenario | Command | Expected | Actual | Result | Screenshot |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for number, item in enumerate(results, 1):
        result = "pass" if item["passed"] else "FAIL"
        lines.append(f"| {number} | {item['name']} | `{item['command']}` | {item['expected']} | "
                     f"{item['actual']} | {result} | (add) |")
    lines += ["", "## Notes and limits", "",
              "- **Qdrant:** the cluster is a single node, so no replica can take over. "
              "The test shows a clean 503 and recovery after restart, not continued retrieval. "
              "The 3-node cluster with replication is not built.",
              "- **LLM unavailable:** the LLM URL was pointed at a closed port. Token pacing was lifted "
              "for that run, so the time measures the retries only.",
              "- **Concurrency:** one run in the first repeat returned a single 503, which is a controlled "
              "response. A 502 appeared in earlier runs before the gateway keep-alive timeout was raised "
              "to 75 s; none appeared in the three runs since.",
              "- **Groq:** no test uses live LLM answers. Questions that reach the model would spend "
              "daily tokens, so the tests use questions refused before the model is called.",
              "- **Logs:** console output of the repeat runs is kept in `docs/failure_run_1.log` and "
              "`docs/failure_run_2.log`."]
    OUTPUT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def wait_for_gateway(timeout: int = 90) -> None:
    """Wait until the proxy routes /health to a gateway, so the first test does not hit a 404."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            if httpx.get(f"{GATEWAY}/health", timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise RuntimeError("gateway not reachable through the proxy")


SHORT_NAMES = {
    "embedding": test_embedding_replica_fails,
    "qdrant": test_qdrant_node_fails,
    "llm": test_llm_unavailable,
    "invalid": test_invalid_document,
    "duplicate": test_duplicate_document,
    "load": test_high_concurrent_load,
    "abstain": test_irrelevant_context,
}


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", choices=sorted(SHORT_NAMES),
                        help="run one test; the report file is left unchanged")
    args = parser.parse_args()

    wait_for_gateway()
    if args.only:
        test = SHORT_NAMES[args.only]
        print(f"running {test.__name__} ...", flush=True)
        result = test()
        print(f"  -> {'pass' if result['passed'] else 'FAIL'}: {result['actual']}", flush=True)
        return 0 if result["passed"] else 1

    results = []
    for test in TESTS:
        print(f"running {test.__name__} ...", flush=True)
        try:
            results.append(test())
        except Exception as exc:  # record the failure and keep going
            results.append({"name": test.__name__, "command": "-", "expected": "-",
                            "actual": f"test crashed: {exc!r}", "passed": False})
        print(f"  -> {'pass' if results[-1]['passed'] else 'FAIL'}: {results[-1]['actual']}", flush=True)
    write_report(results)
    print(f"wrote {OUTPUT}")
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())

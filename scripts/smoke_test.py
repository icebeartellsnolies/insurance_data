"""One pass over the running stack: health, one answerable question, one off-topic question.

Run from the repo root, after `python -m scripts.ingest`:
  python -m scripts.smoke_test [--url http://localhost:8080]

It uses at most two LLM calls (about 5,000 Groq tokens each). The off-topic question
normally scores too low and is refused before the LLM is called.
"""
import argparse
import sys

import httpx

from scripts.ask import ask

ANSWERABLE = "Does home insurance cover theft? What conditions apply?"
OFF_TOPIC = "What is the price of Bitcoin today?"


def report(ok: bool, message: str) -> bool:
    print(f"{'PASS' if ok else 'FAIL'}  {message}")
    return ok


def run(client: httpx.Client, url: str) -> bool:
    health = client.get(f"{url}/health")
    results = [report(health.is_success, f"/health answers (HTTP {health.status_code})")]

    answer = ask(client, url, ANSWERABLE)
    results.append(report(not answer["abstained"] and bool(answer["sources"]),
                          f"answerable question: {len(answer['sources'])} cited source(s)"))

    refusal = ask(client, url, OFF_TOPIC)
    results.append(report(refusal["abstained"], "off-topic question: the system declined"))
    return all(results)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8080", help="gateway URL")
    args = parser.parse_args(argv)
    try:
        with httpx.Client(timeout=90) as client:
            return 0 if run(client, args.url.rstrip("/")) else 1
    except (httpx.HTTPError, RuntimeError) as exc:
        print(f"FAIL  {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

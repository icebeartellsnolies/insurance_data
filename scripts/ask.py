"""Send the sample questions to the gateway and print answers, sources and timings.

Run from the repo root:  python -m scripts.ask [--url http://localhost:8080]

The free Groq tier allows about 8,000 tokens a minute and each question uses
roughly 5,000, so the script pauses between questions and retries on 429.
"""
import argparse
import sys
import time

import httpx

QUESTIONS = [
    "What risks are covered under the motor insurance policy?",
    "What are the major exclusions under the home insurance policy?",
    "Does international travel insurance cover medical emergencies?",
    "What documents are required to submit a motor insurance claim?",
    "Does motor insurance cover damage caused by flooding?",
    "What is the difference between domestic and international travel insurance coverage?",
    "Under what circumstances can an insurance claim be rejected?",
    "Does home insurance cover theft? What conditions apply?",
    "Does travel insurance cover damage to a spacecraft?",
    "What is the price of Bitcoin today?",
]

RETRY_STATUSES = {429, 502, 503, 504}


def ask(client: httpx.Client, url: str, question: str,
        retries: int = 3, wait: float = 20) -> dict:
    """POST one question. Wait and retry a bounded number of times on a busy LLM."""
    for attempt in range(retries + 1):
        try:
            response = client.post(f"{url}/query", json={"question": question})
        except httpx.TransportError as exc:
            status, detail = 0, repr(exc)
        else:
            if response.is_success:
                return response.json()
            status, detail = response.status_code, response.text[:200]
        if attempt == retries or (status and status not in RETRY_STATUSES):
            raise RuntimeError(f"HTTP {status or 'error'}: {detail}")
        print(f"  ... {status or 'no response'}, retrying in {wait:.0f}s", file=sys.stderr)
        time.sleep(wait)
    raise AssertionError("unreachable")


def format_source(source: dict) -> str:
    end = source.get("page_end")
    pages = f"{source['page']}" if not end or end == source["page"] else f"{source['page']}-{end}"
    return f"{source['title']}, page {pages} (score {source['score']:.2f})"


def show(question: str, result: dict) -> None:
    print(f"\nQ: {question}")
    print(f"A: {result['answer']}")
    if result["abstained"]:
        print("   [abstained]")
    for source in result["sources"]:
        print(f"   - {format_source(source)}")
    timings = ", ".join(f"{name} {ms:.0f}ms" for name, ms in result["timings_ms"].items())
    usage = result.get("usage") or {}
    print(f"   top score {result['top_score']:.2f} | {timings} | "
          f"tokens in/out {usage.get('prompt_tokens', '-')}/{usage.get('completion_tokens', '-')} "
          f"| request {result['request_id']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8080", help="gateway URL")
    parser.add_argument("--pause", type=float, default=15, help="seconds between questions")
    parser.add_argument("--retries", type=int, default=3)
    args = parser.parse_args(argv)

    failed = 0
    with httpx.Client(timeout=90) as client:
        for index, question in enumerate(QUESTIONS):
            if index:
                time.sleep(args.pause)
            try:
                show(question, ask(client, args.url, question, args.retries))
            except RuntimeError as exc:
                failed += 1
                print(f"\nQ: {question}\nFAILED: {exc}", file=sys.stderr)
    print(f"\n{len(QUESTIONS) - failed}/{len(QUESTIONS)} questions answered")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

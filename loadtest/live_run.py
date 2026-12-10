"""A small live check: a few real questions through the real LLM, one at a time.

  python -m loadtest.live_run [--count 5] [--pause-seconds 65]

Reported on its own, never mixed with the mock load runs. One answer uses about 5,200 Groq
tokens and the whole team shares 200,000 a day, so check the budget in the Groq console
before and after. The pause keeps the generation service's per-minute token window clear.
"""
import argparse
import json
import sys
import time
from datetime import date

import httpx

from loadtest.stack import GATEWAY, RESULTS, generation_mode, log
from scripts.run_eval import load_questions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--count", type=int, default=5)
    parser.add_argument("--pause-seconds", type=int, default=65)
    args = parser.parse_args(argv)

    if generation_mode() != "live":
        raise SystemExit("generation is in mock mode. Remove LLM_MODE from .env and restart it.")
    questions = [q for q in load_questions() if q["category"] == "Simple factual"][: args.count]
    answers = []
    with httpx.Client(timeout=120) as client:
        for number, question in enumerate(questions):
            if number:
                time.sleep(args.pause_seconds)
            started = time.perf_counter()
            reply = client.post(f"{GATEWAY}/query", json={"question": question["question"]})
            row = {"id": question["id"], "status": reply.status_code,
                   "seconds": round(time.perf_counter() - started, 1)}
            if reply.is_success:
                body = reply.json()
                row |= {"abstained": body["abstained"], "model": body["model"],
                        "total_tokens": body["usage"].get("total_tokens", 0),
                        "timings_ms": body["timings_ms"]}
            else:
                row["error"] = reply.text[:200]
            answers.append(row)
            log(f"live {row}")
    record = {"date": date.today().isoformat(), "pause_seconds": args.pause_seconds,
              "total_tokens": sum(a.get("total_tokens", 0) for a in answers), "answers": answers}
    (RESULTS / "live_run.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

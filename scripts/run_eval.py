"""Evaluate the RAG system on eval/questions.md.

Steps (run in order, each one resumes where it stopped):
  python -m scripts.run_eval answers   ask every question through the gateway
  python -m scripts.run_eval judge     score answers with Groq as the judge
  python -m scripts.run_eval report    write eval/results/summary.md

Results are appended to eval/results/*.jsonl. The Groq key is read from .env
and is never printed.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "eval"
RESULTS = EVAL / "results"
ANSWERS = RESULTS / "answers.jsonl"
JUDGMENTS = RESULTS / "judgments.jsonl"
SUMMARY = RESULTS / "summary.md"

GATEWAY = "http://localhost:8080"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "qwen/qwen3.8-27b")
JUDGE_PAUSE = float(os.environ.get("JUDGE_PAUSE_SECONDS", "15"))
ANSWER_PAUSE = float(os.environ.get("ANSWER_PAUSE_SECONDS", "65"))
ABSTENTION_CATEGORIES = {"Unanswerable", "Irrelevant"}

ROW = re.compile(r"^\| (Q\d+) \| ([^|]+?) \| ([^|]+?) \| ([^|]+?) \| ([^|]+?) \|$", re.M)

FAITHFULNESS_PROMPT = """You check whether an answer is supported by the context.

Context:
{context}

Answer:
{answer}

Split the answer into short factual claims. For each claim, decide whether the context supports it.
Reply with JSON only: {{"claims": <number of claims>, "supported": <number supported by the context>}}"""

CORRECTNESS_PROMPT = """Compare a generated answer with the reference answer for an insurance policy question.

Question: {question}
Reference answer: {reference}
Generated answer: {answer}

Score 1 if the generated answer gives the same facts as the reference, 0.5 if it is partly correct, 0 if it is wrong or missing.
Reply with JSON only: {{"score": <0, 0.5 or 1>, "reason": "<one short sentence>"}}"""


class QuotaHit(Exception):
    """Groq refused the call because a limit was reached. Rerun later to resume."""


def env_value(name: str) -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"{name} is missing from .env")


def load_questions() -> list[dict]:
    text = (EVAL / "questions.md").read_text(encoding="utf-8")
    return [
        {"id": m[0], "category": m[1].strip(), "question": m[2].strip(),
         "reference": m[3].strip(), "source": m[4].strip()}
        for m in ROW.findall(text)
    ]


def read_lines(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def append(path: Path, record: dict) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_answers() -> None:
    finished = {r["id"] for r in read_lines(ANSWERS)}
    for q in load_questions():
        if q["id"] in finished:
            continue
        started = time.time()
        try:
            response = httpx.post(f"{GATEWAY}/query", json={"question": q["question"]}, timeout=300)
        except httpx.HTTPError as exc:
            print(q["id"], "gateway error:", type(exc).__name__, "- stopped; rerun to resume")
            return
        if response.status_code != 200:
            print(q["id"], "HTTP", response.status_code, response.text[:200], "- stopped; rerun to resume")
            return
        body = response.json()
        record = {"id": q["id"], "category": q["category"], "question": q["question"],
                  "answer": body["answer"], "abstained": body["abstained"],
                  "sources": body["sources"], "top_score": body["top_score"],
                  "request_id": body.get("request_id"), "seconds": round(time.time() - started, 1)}
        append(ANSWERS, record)
        state = "abstained" if body["abstained"] else "answered"
        print(q["id"], state, f"{record['seconds']}s")
        # Keep the generation service's per-minute token window clear, so its own
        # rate limiter does not make the next request wait and time out (504).
        time.sleep(ANSWER_PAUSE)


def groq_json(prompt: str) -> tuple[dict, int]:
    key = env_value("GROQ_API_KEY")
    for attempt in range(3):
        try:
            response = httpx.post(
                GROQ_URL,
                headers={"Authorization": f"Bearer {key}"},
                json={"model": JUDGE_MODEL, "temperature": 0,
                      "response_format": {"type": "json_object"},
                      "messages": [{"role": "user", "content": prompt}]},
                timeout=120,
            )
        except httpx.TransportError:
            # Network hiccup (DNS or connection). Wait and try again.
            time.sleep(20)
            continue
        if response.status_code >= 500:
            time.sleep(20)
            continue
        if response.status_code == 429:
            message = response.text[:300]
            if "day" in message.lower():
                raise QuotaHit(message)
            print("  rate limited, waiting 60 s")
            time.sleep(60)
            continue
        if response.status_code != 200:
            raise RuntimeError(f"Groq HTTP {response.status_code}: {response.text[:200]}")
        data = response.json()
        tokens = data["usage"]["total_tokens"]
        return json.loads(data["choices"][0]["message"]["content"]), tokens
    raise QuotaHit("still rate limited after 3 tries")


def judge_one(answer: dict, reference: str) -> dict:
    result = {"id": answer["id"], "category": answer["category"], "abstained": answer["abstained"],
              "faithfulness": None, "correctness": None, "reason": None,
              "correct_abstention": None, "tokens": 0}
    if answer["category"] in ABSTENTION_CATEGORIES:
        # No judge call needed: the question should have been refused.
        result["correct_abstention"] = answer["abstained"]
        return result
    if answer["abstained"]:
        result["correct_abstention"] = False
        return result

    context = "\n\n".join(s["text"] for s in answer["sources"])
    faith, tokens = groq_json(FAITHFULNESS_PROMPT.format(context=context, answer=answer["answer"]))
    time.sleep(JUDGE_PAUSE)
    claims, supported = int(faith.get("claims", 0)), int(faith.get("supported", 0))
    result["faithfulness"] = supported / claims if claims else 0.0
    result["tokens"] += tokens

    correct, tokens = groq_json(CORRECTNESS_PROMPT.format(
        question=answer["question"], reference=reference, answer=answer["answer"]))
    result["correctness"] = float(correct.get("score", 0))
    result["reason"] = str(correct.get("reason", ""))[:300]
    result["tokens"] += tokens
    return result


def run_judge() -> None:
    references = {q["id"]: q["reference"] for q in load_questions()}
    finished = {r["id"] for r in read_lines(JUDGMENTS)}
    spent = 0
    for answer in read_lines(ANSWERS):
        if answer["id"] in finished:
            continue
        try:
            result = judge_one(answer, references[answer["id"]])
        except QuotaHit as exc:
            print(answer["id"], "Groq limit reached:", str(exc)[:200])
            print(f"Stopped. Judged this run: {spent} tokens. Rerun 'judge' later to resume.")
            return
        append(JUDGMENTS, result)
        spent += result["tokens"]
        print(answer["id"], result)
        time.sleep(JUDGE_PAUSE)
    print(f"Done. Judged this run: {spent} tokens.")


def mean(values: list[float]) -> str:
    return f"{sum(values) / len(values):.2f} (n={len(values)})" if values else "n/a"


def run_report() -> None:
    answers = {a["id"]: a for a in read_lines(ANSWERS)}
    judged = read_lines(JUDGMENTS)
    total = len(load_questions())
    answered_rate = sum(1 for a in answers.values() if not a["abstained"]) / len(answers) if answers else 0

    # Answerable questions: a refusal counts as zero correctness, so it lowers the mean.
    answerable = [j for j in judged if j["category"] not in ABSTENTION_CATEGORIES]
    for j in answerable:
        if j["abstained"]:
            j["correctness"] = 0.0
    unanswerable = [j for j in judged if j["category"] == "Unanswerable"]
    irrelevant = [j for j in judged if j["category"] == "Irrelevant"]
    lines = [
        "# Evaluation summary",
        "",
        f"Questions in set: {total}. Answers recorded: {len(answers)}. Judged: {len(judged)}.",
        f"Judge model: {JUDGE_MODEL} (Groq). Answer model: from the stack's LLM_MODEL setting.",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Faithfulness (mean) | {mean([j['faithfulness'] for j in answerable if j['faithfulness'] is not None])} |",
        f"| Answer correctness (mean, 0 to 1) | {mean([j['correctness'] for j in answerable])} |",
        f"| Answered rate (all recorded questions) | {answered_rate:.0%} |",
        f"| Abstention correct, Unanswerable | {sum(bool(j['correct_abstention']) for j in unanswerable)}/{len(unanswerable)} |",
        f"| Abstention correct, Irrelevant | {sum(bool(j['correct_abstention']) for j in irrelevant)}/{len(irrelevant)} |",
        "",
        "Latency per question (seconds, from the answer run) is in answers.jsonl.",
    ]
    RESULTS.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nWritten to {SUMMARY}")


def main() -> int:
    commands = {"answers": run_answers, "judge": run_judge, "report": run_report}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        print(__doc__)
        return 2
    commands[sys.argv[1]]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

> **Status: provisional.** These scores were produced while test documents were in the index (see `manual_review.md`). Ten answers cited them. Policy-only figures are in `policy_only_summary.md`. Rerun answers and judge on the cleaned index before reporting final numbers.

# Evaluation summary

Questions in set: 50. Answers recorded: 50. Judged: 50.
Judge model: qwen/qwen3.8-27b (Groq). Answer model: from the stack's LLM_MODEL setting.

| Metric | Result |
|---|---|
| Faithfulness (mean) | 0.83 (n=38) |
| Answer correctness (mean, 0 to 1) | 0.78 (n=40) |
| Answered rate (all recorded questions) | 76% |
| Abstention correct, Unanswerable | 5/5 |
| Abstention correct, Irrelevant | 5/5 |

Latency per question (seconds, from the answer run) is in answers.jsonl.

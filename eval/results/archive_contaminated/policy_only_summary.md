# Policy-only evaluation summary

Scores recomputed from the existing answers and judgments, with no new model calls. The raw answers and judgments are unchanged.

Ten answers used test documents as sources (Q05, Q06, Q17, Q25, Q29, Q30, Q35, Q36, Q37, Q38). Those answers are excluded here. Their citation labels were not removed, because that would make content from the test files look like policy content.

Test documents: `upload-during-query`, `unique-big`, `measure-upload`, `measure-upload-2`, `measure-upload-3`, `unique-test`, `throughput-test`, `failure-valid`. They were removed from the index afterwards.

## Results

| Set | Answerable questions | Answered | Faithfulness (answered) | Answer correctness (refusals = 0) | Abstention correct |
|---|---|---|---|---|---|
| All 50 (as originally run) | 40 | 38 | 0.83 (n=38) | 0.78 | 10 / 10 |
| Policy-only (30 answerable + 10 abstention) | 30 | 28 | 0.82 (n=28) | 0.77 | 10 / 10 |
| Test-source answers only (excluded) | 10 | 10 | 0.85 (n=10) | 0.80 | not applicable |

Policy-only answerable questions: Q01–Q04, Q07–Q16, Q18–Q24, Q26–Q28, Q31–Q34, Q39, Q40. Refusals in this set: Q13 and Q22, both wrong (see `manual_review.md`).

## What these numbers mean

- The judge scores on the policy-only set are mostly from correct answers, but the manual review found five wrong answers in the full set (Q08, Q19, Q29, Q30, Q33). Q08, Q19 and Q33 are in the policy-only set, so the policy-only correctness figure still includes them.
- The judge's faithfulness and correctness scores for the test-source answers were produced with test material in the context. They should not be reported as policy results.
- A proper result needs a rerun against the cleaned index. Until then, report these as "policy-only, recomputed from the original run", with the caveats above.

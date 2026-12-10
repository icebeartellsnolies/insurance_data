# Manual review of the rerun (65 answers, 10 Dec)

Cross-check of the rerun answers against the reference answers and the policy text (`docs/ocr_review/*.txt`, which match the scans for the cited pages). Rows not listed below were read against the reference and agree with it.

The old review (`archive_contaminated/manual_review.md`) covered the earlier run and is kept for history only.

## Reference answers

All 65 references were rechecked against the policy text. One needs changing:

- **Q60 is ambiguous.** The question asks whether parents are covered when travelling abroad, but it doesn't name a policy. The reference uses the Personal Accident "Free voyage" clause (age 60, written notice a week before travel). The International policy defines "Immediate Family Member" to include parents, so the system's "yes" is correct for that policy. Fix: reword Q60 to "Under the personal accident policy, ...", then rerun Q60 and its judgment.

## Answers that are wrong

| ID | Verdict | Why |
|---|---|---|
| Q08 | Wrong | Says the country policy's maximum age is 65. The general limit is 85 (International, lines 18 and 853). 65 applies only to COVID-19 cover. |
| Q13 | Refused, should answer | International, line 106: "with a minimum of 21 days". The system abstained. |
| Q19 | Wrong | Describes only the domestic accident-related dental exclusion. Misses the International emergency dental benefit (pain, infection and removal of the affected tooth). |
| Q30 | Refused, should answer | International, lines 162 and 163: losses not reported to the police or a Police or Property Irregularity report within 24 hours are excluded. Retrieval missed this. |
| Q33 | Wrong | International, line 68, covers "Medical expenses and Hospitalization abroad". The system said there is no such benefit, and cited pages 12 to 13 instead of page 2. |
| Q55 | Wrong | Policy: not covered "unless specifically declared ... and an additional premium paid". The "standard accessory" wording applies only to the catch-all item 6, not to radios or air conditioners. |

## Answers that are partly right

| ID | Verdict | Why |
|---|---|---|
| Q12 | Partly right | Gives USD 500 and 8 hours. Does not mention the inconsistency between "at least 8 hours" (line 170) and "more than 8 hours" (line 179). |
| Q20 | Partly right | Uses the 10-day threshold, which is the repatriation benefit (line 271). The family-travel benefit (line 233) is seven days, with USD 100 a day for up to 10 days. |
| Q32 | Partly right | Correctly says the International policy has trip cancellation. Does not say the Domestic policy has none. The judge's 0 is harsh for a partial answer. |
| Q34 | Partly right | Correctly says both policies exclude pregnancy. Misses the International trip-cancellation exclusion for childbirth within two months of the due date (line 224). |
| Q35 | Partly right | Covers both policies and the strike trigger, but is not fully accurate on how the International policy handles strikes known before booking. |
| Q60 | Correct for the International policy | Answer cites the International "Immediate Family Member" definition. See the reference note above. |

## Judge scores to note

- Q32 judged 0, but the answer is partly right (see above).
- Q55 judged 0, which agrees with this review.
- Q60 judged 0, but the answer is correct for the policy it cites. The judge is comparing against a reference written for another policy.
- Q08, Q19 and Q33 are also judged 0 and agree with this review.

## Counts

- Wrong answers: 4 (Q08, Q19, Q33, Q55).
- Wrong refusals on answerable questions: 2 (Q13, Q30). Q22 is now answered correctly.
- Partly right: 6 (Q12, Q20, Q32, Q34, Q35, Q60, where Q60 is correct for the policy it cites).

## Next steps

1. Decide on the Q60 reword. If yes, change the question, rerun that one answer and its judgment, then regenerate the summary.
2. The two wrong refusals (Q13 and Q30) point to retrieval for baggage-delay and baggage-report wording. Report them as findings, not fixed.
3. The summary's correctness figure counts refusals on answerable questions as 0, so it already reflects Q13 and Q30.

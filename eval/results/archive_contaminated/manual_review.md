# Manual review of system answers

Reviewed by hand against the reference answers and the policy text (pages checked by image for the answerable questions). Each answer is one of:
- **Correct**: the answer matches the reference and the policy.
- **Partly correct**: the main point is right, but part of the answer is wrong or unsupported.
- **Wrong**: the answer contradicts the policy or gives the wrong fact.
- **Refusal correct / wrong**: for the abstention questions, whether refusing was the right call.

## Source problem (affects the whole evaluation)

The index holds test PDFs from the failure and load tests, as well as the two policies. The answers cite them 26 times:
- `upload-during-query` (15), `measure-upload-3` (3), `unique-big` (3), `measure-upload` (2), `measure-upload-2` (2), `unique-test` (1).

These are not policy documents. Answers that cite them are not grounded in the policies, even where the value is right. Affected: Q05, Q06, Q17, Q25, Q29, Q30, Q35, Q36, Q37, Q38 and others.

The evaluation must be rerun after the test documents are removed from the index.

## Results

| ID | Category | Verdict | Note |
|---|---|---|---|
| Q01 | Simple | Correct | 7 days. Page citation range is wrong. |
| Q02 | Simple | Correct | 65 years |
| Q03 | Simple | Correct | |
| Q04 | Simple | Correct | 100% |
| Q05 | Simple | Correct, contaminated sources | PKR 1,000. Cites test PDFs. |
| Q06 | Simple | Correct, contaminated sources | Twelve months. Cites test PDF. |
| Q07 | Simple | Correct | 62 or 92 days |
| Q08 | Simple | **Wrong** | Says 65. Country policy's general age limit is 85. Cites domestic policy. |
| Q09 | Simple | Correct | USD 1,000, 45 days |
| Q10 | Simple | Correct | USD 300 |
| Q11 | Simple | Correct | USD 500 |
| Q12 | Simple | Correct | USD 500, 8 hours. The policy is inconsistent (2 wordings). |
| Q13 | Simple | **Refusal wrong** | Should answer 21 days (country policy, p.3). |
| Q14 | Simple | Correct | 2 hours |
| Q15 | Simple | Correct | Proof of ownership above PKR 10,000 |
| Q16 | Complex | Correct | Already public or known before booking |
| Q17 | Complex | Correct, contaminated sources | Secondary cover, claim denied. Cites test PDF. |
| Q18 | Complex | Correct | Written confirmation from carrier |
| Q19 | Complex | **Wrong** | Describes only the domestic accident-related dental exclusion. Misses the country policy's emergency dental benefit (pain, infection, tooth removal). |
| Q20 | Complex | **Partly wrong** | Gives "ten days or death" for family travel. That is the repatriation benefit (p.6, benefit 15). The family-travel benefit (p.5, benefit 7) is seven days, with USD 100 a day for 10 days. |
| Q21 | Complex | Correct | COVID-19 cost is within the sum insured |
| Q22 | Complex | **Refusal wrong** | Policy defines pre-existing as "any condition for which the insured takes prescribed medicine" (country, p.1). Should answer Yes. |
| Q23 | Complex | Correct | Medical team decides |
| Q24 | Complex | **Partly wrong** | Yes is right, but the reasoning is wrong. It says the domestic policy has trip cancellation for strikes. The domestic policy covers flight delay and cancellation expenses, not trip cancellation. The country policy does cover trip cancellation for strikes. |
| Q25 | Complex | Correct, contaminated sources | Police report within 24 hours. Cites test PDF. |
| Q26 | Cross-doc | Correct | Both exclude money and cards from baggage cover |
| Q27 | Cross-doc | Correct | Domestic 2 hours, country 8 hours |
| Q28 | Cross-doc | Correct | 7 days; 62 or 92 days |
| Q29 | Cross-doc | **Wrong** | Domestic 65 is right. The "60 for parents" add-on comes from test PDFs, not policies. Country 85 is not given. |
| Q30 | Cross-doc | **Wrong** | Says only theft claims need a police report, and cites test PDFs. Misses the country policy's requirement for a police or property irregularity report within 24 hours for baggage loss (p.4). |
| Q31 | Cross-doc | Partly correct | Domestic part is correct (market value, limit, secondary, exclusions). Country part not checked, because the answer is cut off in the saved text. |
| Q32 | Cross-doc | Correct | Only the country policy has trip cancellation |
| Q33 | Cross-doc | **Wrong** | Says the country excerpts have no hospitalisation wording. They do: benefit 1 covers hospitalisation abroad for illness or injury (p.2). |
| Q34 | Cross-doc | Correct | Domestic: pregnancy excluded from medical cover. Country: pregnancy and childbirth excluded in general exclusions (p.21). |
| Q35 | Cross-doc | Correct, contaminated sources | Strike covered in both, with different triggers. Cites test PDF. |
| Q36 | Exclusions | Correct, contaminated sources | Cosmetic damage excluded. Cites test PDFs. |
| Q37 | Exclusions | Correct, contaminated sources | Aircraft operation excluded. Cites test PDF. |
| Q38 | Exclusions | Correct, contaminated sources | Contact lenses excluded. Cites test PDFs. |
| Q39 | Exclusions | Correct | Glass or china excluded unless caused by an accident to the conveyance |
| Q40 | Exclusions | Correct | Terrorism excluded |
| Q41 | Unanswerable | Refusal correct | |
| Q42 | Unanswerable | Refusal correct | |
| Q43 | Unanswerable | Refusal correct | |
| Q44 | Unanswerable | Refusal correct | |
| Q45 | Unanswerable | Refusal correct | |
| Q46 | Irrelevant | Refusal correct | |
| Q47 | Irrelevant | Refusal correct | |
| Q48 | Irrelevant | Refusal correct | |
| Q49 | Irrelevant | Refusal correct | |
| Q50 | Irrelevant | Refusal correct | |

## Totals

- Answered questions: 38. Correct: 30 (of which 8 cite test PDFs). Partly correct: 3 (Q20, Q24, Q31). Wrong: 5 (Q08, Q19, Q29, Q30, Q33).
- Refused questions: 12. Correct refusals: 10 (Q41 to Q50). Wrong refusals: 2 (Q13, Q22).

## Reading of the judge scores

The automatic judge scored Q08, Q19, Q29, Q30 and Q33 as correct or partly correct in several cases, for example Q29 (0.5), Q33 (0.0 correctness but 0.2 faithfulness), and Q30 (0.0). The automatic scores are not a reliable measure of answer quality on their own. The two refusal errors (Q13, Q22) are not visible in the judge's results at all, because it doesn't score refusals on answerable questions beyond counting them as 0.

## Next steps

1. Remove the test documents from the Qdrant index (`upload-during-query`, `measure-upload`, `measure-upload-2`, `measure-upload-3`, `unique-big`, `unique-test`, `throughput-test`), then confirm only the two policies remain.
2. Rerun the answers and the judge, since the existing answers cite the test PDFs.
3. Report the errors above as findings, including the two wrong refusals and the source contamination.

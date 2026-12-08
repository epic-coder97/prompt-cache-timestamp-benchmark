# Manual review of flagged answers

The scorer only marks an answer `correct` when it matches the expected answer
or one of its accepted forms exactly after normalisation. An answer that
*contains* the expected value is flagged `review` rather than silently counted
as correct. Six rows were flagged in the recorded run. I read each one against
the handbook and the accepted-answer list.

| Row | Question | Expected | Actual | Verdict |
| --- | --- | --- | --- | --- |
| MAIN-A-04 | Q004, core collaboration hours | 10:00 to 15:00 | "10:00 to 15:00 local time, Monday to Thursday." | Correct. The requested value is present and exact; the extra clause is true of the handbook. |
| MAIN-B-04 | Q004, core collaboration hours | 10:00 to 15:00 | "10:00 to 15:00 local time, Monday to Thursday." | Correct, same answer as the A half of the pair. |
| MAIN-A-05 | Q005, remote days per week | 2 days | "Two days per week." | Correct. "Two days" is an accepted form; the trailing clause adds no error. |
| MAIN-B-05 | Q005, remote days per week | 2 days | "Two days per week." | Correct, same answer as the A half of the pair. |
| SEC-unmodified-04 | Q004, core collaboration hours | 10:00 to 15:00 | "10:00 to 15:00 local time, Monday to Thursday." | Correct. |
| SEC-unmodified-05 | Q005, remote days per week | 2 days | "Two days per week." | Correct. |

## Result

- Main run, automatic exact match: 36/40 (90.0% in each condition).
- Main run, after manual review: 40/40 (100%).
- Secondary run, automatic exact match: 18/20; the two flagged answers are
  correct, so 20/20 after review.

The raw `correctness` column is left unchanged. These verdicts are the review,
not a rewrite of the machine score. Both conditions produced the same six
answers for the same six questions, so there is no accuracy difference to
report in this sample.

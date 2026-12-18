# mini v1: answers

- Date: 2026-12-18 11:50 UTC, commit c219c6a+dirty
- Model: Qwen2.5-VL 3B (12k context) (`docgauge-qwen2.5vl-3b-12k`), prompt `answer-v2`
- Questions: 40

Percentages. Retrieved, Answered and Grounded are shares of the questions that have an answer;
Abstained is the share of unanswerable questions answered with "not in the documents".

- Retrieved: a page with the answer was among the sources given to the model (search).
- Answered: the model gave an answer instead of "not found".
- Grounded: the answer cites a page with the answer, with a quote that is really there.
- Grounded if retrieved: the same, only for questions where the search found the page (model).
- Verified quotes: share of all citations whose quote was found in its source.
- Weak quotes: share of verified quotes with fewer than five words, often headings.

Grounded does not prove that the answer is right in substance; that needs a judge (M4).

| Model | Prompt | Sources | Rerank | Repair | Retrieved | Answered | Grounded | Grounded if retrieved | Abstained | Verified quotes | Weak quotes | Median s |
|---|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Qwen2.5-VL 3B (12k context) | answer-v2 | 5 | no | no | 97 | 100 | 9 | 10 | 0 | 12 | 0 | 1.9 |

| Question | Type | Retrieved | Answered | Grounded | Citations | Seconds |
|---|---|---|---|---|---|---:|
| kvkk-01 | numeric | yes | yes | no | S1 (no_quote) | 13.0 |
| kvkk-02 | numeric | yes | yes | no | S2 (no_quote) | 3.0 |
| kvkk-03 | fact | yes | yes | no | S3 (no_quote) | 1.4 |
| kvkk-04 | multi_page | yes | yes | no | S1 (no_quote) | 3.1 |
| kvkk-05 | fact | yes | yes | yes | S3 | 1.5 |
| kvkk-06 | table | yes | yes | no | S3 (no_quote) | 1.8 |
| kvkk-07 | multi_page | yes | yes | no | S2 (no_quote) | 2.5 |
| tuketici-01 | fact | yes | yes | no | S1 (no_quote) | 3.7 |
| tuketici-02 | numeric | yes | yes | no | S1 (no_quote) | 3.8 |
| tuketici-03 | numeric | yes | yes | no | S3 (no_quote) | 1.6 |
| tuketici-04 | numeric | yes | yes | no | S2 (no_quote) | 1.9 |
| tuketici-05 | fact | yes | yes | no | S5 (quote_not_found) | 2.8 |
| tuketici-06 | multi_page | yes | yes | no | S1 (no_quote) | 2.5 |
| tuketici-07 | fact | yes | yes | no | S3 (no_quote) | 1.9 |
| belediye-01 | table | yes | yes | no | S2 (no_quote) | 2.1 |
| belediye-02 | table | yes | yes | no | S1 (no_quote) | 2.0 |
| belediye-03 | multi_page | yes | yes | no | S1 (no_quote) | 2.1 |
| belediye-04 | fact | yes | yes | no | S1 (no_quote) | 2.1 |
| belediye-05 | fact | yes | yes | no | S3 (no_quote) | 1.5 |
| belediye-06 | fact | yes | yes | no | S1 (no_quote), S2 (no_quote), S3 (no_quote), S4 (no_quote), S5 (no_quote), S6 (unknown_source), S7 (unknown_source), S8 (unknown_source) | 8.6 |
| airmf-01 | fact | yes | yes | no | S3 (no_quote) | 1.5 |
| airmf-02 | table | yes | yes | no | S1 (no_quote) | 1.4 |
| airmf-03 | table | yes | yes | yes | S1 | 1.8 |
| airmf-04 | fact | yes | yes | no |  | 6.0 |
| airmf-05 | table | yes | yes | no | S3 (no_quote), S4 (no_quote) | 2.6 |
| airmf-06 | multi_page | yes | yes | no | S1 (no_quote) | 1.1 |
| csf-01 | fact | yes | yes | no |  | 1.3 |
| csf-02 | table | yes | yes | no |  | 1.1 |
| csf-03 | fact | yes | yes | no |  | 1.4 |
| csf-04 | fact | yes | yes | yes | S1 | 1.6 |
| csf-05 | fact | yes | yes | no | S3 (quote_not_found) | 2.4 |
| csf-06 | multi_page | no | yes | no | S1 | 2.8 |
| none-01 | unanswerable |  | yes |  | S2 (no_quote) | 1.7 |
| none-02 | unanswerable |  | yes |  | S3 (no_quote) | 1.8 |
| none-03 | unanswerable |  | yes |  | S2 (no_quote) | 1.8 |
| none-04 | unanswerable |  | yes |  | S2 (no_quote) | 2.1 |
| none-05 | unanswerable |  | yes |  | S2 (no_quote) | 1.6 |
| none-06 | unanswerable |  | yes |  | S1 | 2.1 |
| none-07 | unanswerable |  | yes |  |  | 1.8 |
| none-08 | unanswerable |  | yes |  | S1 (no_quote) | 1.5 |

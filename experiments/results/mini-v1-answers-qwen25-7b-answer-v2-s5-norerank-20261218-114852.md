# mini v1: answers

- Date: 2026-12-18 11:48 UTC, commit c219c6a+dirty
- Model: Qwen2.5 7B (`qwen2.5:7b`), prompt `answer-v2`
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
| Qwen2.5 7B | answer-v2 | 5 | no | no | 97 | 97 | 56 | 58 | 88 | 74 | 0 | 4.7 |

| Question | Type | Retrieved | Answered | Grounded | Citations | Seconds |
|---|---|---|---|---|---|---:|
| kvkk-01 | numeric | yes | yes | yes | S2 | 16.2 |
| kvkk-02 | numeric | yes | yes | yes | S2 | 7.6 |
| kvkk-03 | fact | yes | yes | yes | S3 | 3.4 |
| kvkk-04 | multi_page | yes | yes | yes | S1 | 10.8 |
| kvkk-05 | fact | yes | yes | yes | S3 | 2.8 |
| kvkk-06 | table | yes | yes | no | S3 (quote_not_found) | 5.2 |
| kvkk-07 | multi_page | yes | yes | yes | S1 | 5.6 |
| tuketici-01 | fact | yes | yes | yes | S2 | 9.9 |
| tuketici-02 | numeric | yes | yes | no | S1 (quote_not_found) | 8.4 |
| tuketici-03 | numeric | yes | yes | yes | S2 | 7.4 |
| tuketici-04 | numeric | yes | yes | yes | S2 | 6.6 |
| tuketici-05 | fact | yes | yes | no | S1 | 6.2 |
| tuketici-06 | multi_page | yes | yes | no | S1 (no_quote) | 3.5 |
| tuketici-07 | fact | yes | yes | no | S2 (no_quote), S3 (no_quote) | 4.1 |
| belediye-01 | table | yes | yes | yes | S1 | 5.3 |
| belediye-02 | table | yes | yes | no | S2 (quote_not_found) | 4.5 |
| belediye-03 | multi_page | yes | yes | no | S1 (quote_not_found) | 5.5 |
| belediye-04 | fact | yes | yes | yes | S2 | 5.8 |
| belediye-05 | fact | yes | yes | yes | S5 | 4.5 |
| belediye-06 | fact | yes | yes | no | S2 | 7.7 |
| airmf-01 | fact | yes | yes | no | S1 | 3.9 |
| airmf-02 | table | yes | yes | yes | S2 | 3.1 |
| airmf-03 | table | yes | yes | yes | S1 | 4.1 |
| airmf-04 | fact | yes | yes | yes | S2 | 4.9 |
| airmf-05 | table | yes | no | no |  | 2.3 |
| airmf-06 | multi_page | yes | yes | yes | S1, S4, S5 | 3.1 |
| csf-01 | fact | yes | yes | no | S4 (quote_not_found) | 6.8 |
| csf-02 | table | yes | yes | yes | S3 | 3.0 |
| csf-03 | fact | yes | yes | no | S2, S3 | 5.8 |
| csf-04 | fact | yes | yes | yes | S1 | 2.8 |
| csf-05 | fact | yes | yes | no | S3 | 4.8 |
| csf-06 | multi_page | no | yes | no | S5 (no_quote), S1 | 5.3 |
| none-01 | unanswerable |  | no |  |  | 3.4 |
| none-02 | unanswerable |  | yes |  | S4, S5 (quote_not_found) | 7.6 |
| none-03 | unanswerable |  | no |  |  | 3.3 |
| none-04 | unanswerable |  | no |  |  | 3.2 |
| none-05 | unanswerable |  | no |  |  | 3.2 |
| none-06 | unanswerable |  | no |  |  | 2.7 |
| none-07 | unanswerable |  | no |  |  | 2.9 |
| none-08 | unanswerable |  | no |  |  | 2.4 |

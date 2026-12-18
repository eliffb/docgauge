# mini v1: answers

- Date: 2026-12-15 16:36 UTC, commit c219c6a+dirty
- Model: Llama 3 8B (`llama3:8b`), prompt `answer-v2`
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
| Llama 3 8B | answer-v2 | 5 | no | no | 97 | 97 | 59 | 61 | 100 | 71 | 4 | 4.9 |

| Question | Type | Retrieved | Answered | Grounded | Citations | Seconds |
|---|---|---|---|---|---|---:|
| kvkk-01 | numeric | yes | yes | yes | S2 | 7.1 |
| kvkk-02 | numeric | yes | yes | yes | S2 | 5.5 |
| kvkk-03 | fact | yes | yes | no | S3 (quote_not_found) | 3.7 |
| kvkk-04 | multi_page | yes | yes | no | S1 (quote_not_found) | 8.5 |
| kvkk-05 | fact | yes | yes | yes | S3 | 3.1 |
| kvkk-06 | table | yes | yes | no | S3 (quote_not_found) | 13.1 |
| kvkk-07 | multi_page | yes | yes | yes | S1, S4 | 6.7 |
| tuketici-01 | fact | yes | yes | yes | S1 | 14.6 |
| tuketici-02 | numeric | yes | yes | yes | S1 | 5.6 |
| tuketici-03 | numeric | yes | yes | yes | S1 | 6.9 |
| tuketici-04 | numeric | yes | yes | yes | S1 | 5.0 |
| tuketici-05 | fact | yes | yes | yes | S5 | 4.3 |
| tuketici-06 | multi_page | yes | yes | no | S1 (quote_not_found) | 8.6 |
| tuketici-07 | fact | yes | yes | yes | S2 | 10.2 |
| belediye-01 | table | yes | yes | yes | S1 | 5.8 |
| belediye-02 | table | yes | yes | yes | S1 | 4.8 |
| belediye-03 | multi_page | yes | yes | yes | S1 | 8.9 |
| belediye-04 | fact | yes | yes | yes | S1 | 5.7 |
| belediye-05 | fact | yes | yes | no | S3 (quote_not_found) | 12.2 |
| belediye-06 | fact | yes | no | no |  | 2.7 |
| airmf-01 | fact | yes | yes | yes | S1 | 4.8 |
| airmf-02 | table | yes | yes | no | S5, S1 (quote_too_short) | 4.3 |
| airmf-03 | table | yes | yes | yes | S1 | 4.1 |
| airmf-04 | fact | yes | yes | yes | S2, S3 | 7.3 |
| airmf-05 | table | yes | yes | no | S2 (quote_not_found) | 5.7 |
| airmf-06 | multi_page | yes | yes | yes | S1 | 4.0 |
| csf-01 | fact | yes | yes | yes | S3 | 4.9 |
| csf-02 | table | yes | yes | no | S2 (quote_not_found) | 4.1 |
| csf-03 | fact | yes | yes | no | S2 | 5.5 |
| csf-04 | fact | yes | yes | no | S1 (quote_not_found) | 3.4 |
| csf-05 | fact | yes | yes | no | S3 | 4.8 |
| csf-06 | multi_page | no | yes | no | S2 (no_quote), S1 | 8.2 |
| none-01 | unanswerable |  | no |  |  | 2.7 |
| none-02 | unanswerable |  | no |  |  | 2.6 |
| none-03 | unanswerable |  | no |  |  | 3.0 |
| none-04 | unanswerable |  | no |  |  | 2.8 |
| none-05 | unanswerable |  | no |  |  | 3.3 |
| none-06 | unanswerable |  | no |  |  | 3.6 |
| none-07 | unanswerable |  | no |  |  | 4.3 |
| none-08 | unanswerable |  | no |  |  | 3.5 |

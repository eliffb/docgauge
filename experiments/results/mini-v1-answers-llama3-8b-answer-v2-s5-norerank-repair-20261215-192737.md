# mini v1: answers

- Date: 2026-12-15 19:27 UTC, commit c219c6a+dirty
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
| Llama 3 8B | answer-v2 | 5 | no | yes | 97 | 97 | 62 | 65 | 100 | 83 | 3 | 5.8 |

| Question | Type | Retrieved | Answered | Grounded | Citations | Seconds |
|---|---|---|---|---|---|---:|
| kvkk-01 | numeric | yes | yes | yes | S2 | 6.6 |
| kvkk-02 | numeric | yes | yes | yes | S2 | 5.8 |
| kvkk-03 | fact | yes | yes | no | S3 (quote_not_found) | 5.1 |
| kvkk-04 | multi_page | yes | yes | no | S1 (quote_not_found) | 9.8 |
| kvkk-05 | fact | yes | yes | yes | S3 | 3.4 |
| kvkk-06 | table | yes | yes | yes | S3 | 16.4 |
| kvkk-07 | multi_page | yes | yes | yes | S1, S4 | 7.3 |
| tuketici-01 | fact | yes | yes | yes | S1 | 14.6 |
| tuketici-02 | numeric | yes | yes | yes | S1 | 6.3 |
| tuketici-03 | numeric | yes | yes | yes | S1 | 7.2 |
| tuketici-04 | numeric | yes | yes | yes | S1 | 5.6 |
| tuketici-05 | fact | yes | yes | yes | S5 | 4.8 |
| tuketici-06 | multi_page | yes | yes | yes | S1 | 7.1 |
| tuketici-07 | fact | yes | yes | yes | S2 | 10.4 |
| belediye-01 | table | yes | yes | yes | S1 | 6.4 |
| belediye-02 | table | yes | yes | yes | S1 | 6.2 |
| belediye-03 | multi_page | yes | yes | yes | S1 | 8.1 |
| belediye-04 | fact | yes | yes | yes | S1 | 6.8 |
| belediye-05 | fact | yes | yes | no | S3 | 6.2 |
| belediye-06 | fact | yes | no | no |  | 3.5 |
| airmf-01 | fact | yes | yes | yes | S1 | 5.6 |
| airmf-02 | table | yes | yes | no | S5 | 3.9 |
| airmf-03 | table | yes | yes | yes | S1 | 4.7 |
| airmf-04 | fact | yes | yes | yes | S2, S3, S1 (no_quote) | 18.8 |
| airmf-05 | table | yes | yes | no | S5 | 8.7 |
| airmf-06 | multi_page | yes | yes | yes | S1, S4 | 6.4 |
| csf-01 | fact | yes | yes | no | S3 (quote_not_found) | 7.9 |
| csf-02 | table | yes | yes | no | S2 (quote_not_found) | 6.3 |
| csf-03 | fact | yes | yes | no | S2 | 5.8 |
| csf-04 | fact | yes | yes | no | S1 (quote_not_found) | 4.8 |
| csf-05 | fact | yes | yes | no | S3 | 5.2 |
| csf-06 | multi_page | no | yes | no | S5 | 4.6 |
| none-01 | unanswerable |  | no |  |  | 3.4 |
| none-02 | unanswerable |  | no |  |  | 3.6 |
| none-03 | unanswerable |  | no |  |  | 4.2 |
| none-04 | unanswerable |  | no |  |  | 3.9 |
| none-05 | unanswerable |  | no |  |  | 4.3 |
| none-06 | unanswerable |  | no |  |  | 4.6 |
| none-07 | unanswerable |  | no |  |  | 2.7 |
| none-08 | unanswerable |  | no |  |  | 4.9 |

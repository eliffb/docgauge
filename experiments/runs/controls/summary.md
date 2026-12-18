# Experiment controls

answer-v1 with Llama 3 8B, with the search, with the pages of the answer, and without documents.

Dataset mini v2. Percentages with their 95% bootstrap interval; errors count as wrong. Compare two runs with `dataset compare`.

| Run | Done | Supported | Correct | Grounded | Abstained | Errors | Median s |
|---|---:|---:|---:|---:|---:|---:|---:|
| llama3-8b-answer-v1-s5-norerank | 40/40 | 31 (16-47) | 78 (62-91) | 44 (28-59) | 100 (100-100) | 0 | 4.5 |
| llama3-8b-answer-v1-oracle | 40/40 | 69 (53-84) | 88 (75-97) | 78 (62-91) | 100 (100-100) | 0 | 3.1 |
| llama3-8b-closed-book-v1-closedbook | 40/40 | 0 (0-0) | 12 (3-25) | 0 (0-0) | 50 (12-88) | 0 | 0.7 |

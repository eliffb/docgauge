# mini v1: answers of every setting

Percentages. Retrieved, Answered and Grounded are shares of the questions that have an answer;
Abstained is the share of unanswerable questions answered with "not in the documents".

- Retrieved: a page with the answer was among the sources given to the model (search).
- Answered: the model gave an answer instead of "not found".
- Grounded: the answer cites a page with the answer, with a quote that is really there.
- Grounded if retrieved: the same, only for questions where the search found the page (model).
- Verified quotes: share of all citations whose quote was found in its source.
- Weak quotes: share of verified quotes with fewer than five words, often headings.

Grounded does not prove that the answer is right in substance; that needs a judge (M4).

| Model | Prompt | Sources | Rerank | Repair | Retrieved | Answered | Grounded | Grounded if retrieved | Abstained | Verified quotes | Weak quotes | Median s | Report |
|---|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Llama 3 8B | answer-v1 | 5 | no | no | 97 | 100 | 47 | 48 | 100 | 64 | 4 | 4.8 | [report](mini-v1-answers-llama3-8b-answer-v1-s5-norerank-20261215-163237.md) |
| Llama 3 8B | answer-v2 | 5 | no | no | 97 | 97 | 59 | 61 | 100 | 71 | 4 | 4.9 | [report](mini-v1-answers-llama3-8b-answer-v2-s5-norerank-20261215-163635.md) |
| Llama 3 8B | answer-v2 | 8 | no | no | 97 | 97 | 59 | 61 | 100 | 69 | 4 | 4.7 | [report](mini-v1-answers-llama3-8b-answer-v2-s8-norerank-20261215-192301.md) |
| Llama 3 8B | answer-v2 | 5 | no | yes | 97 | 97 | 62 | 65 | 100 | 83 | 3 | 5.8 | [report](mini-v1-answers-llama3-8b-answer-v2-s5-norerank-repair-20261215-192737.md) |
| Qwen2.5 7B | answer-v2 | 5 | no | no | 97 | 97 | 56 | 58 | 88 | 74 | 0 | 4.7 | [report](mini-v1-answers-qwen25-7b-answer-v2-s5-norerank-20261218-114852.md) |
| Qwen2.5-VL 3B (12k context) | answer-v2 | 5 | no | no | 97 | 100 | 9 | 10 | 0 | 12 | 0 | 1.9 | [report](mini-v1-answers-qwen25vl-3b-answer-v2-s5-norerank-20261218-115039.md) |

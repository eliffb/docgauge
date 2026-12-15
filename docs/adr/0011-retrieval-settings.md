# ADR 11: Retrieval settings chosen on the evaluation set

**Status:** accepted, December 2026. Changes parts of ADR 8 (word ranking) and ADR 9 (reranker
only on request).

## Context

ADR 8 and ADR 9 left three questions open until there was data: which embedding model, how to rank
by words, and whether reranking is worth its cost. The `mini` dataset (ADR 10) now has 32
questions with an answer on 5 documents in Turkish and English.

## Measured

`dataset evaluate` on an RTX 3060 Laptop GPU. Recall in percent; one question is 3.1 points.
Reports: [bge-m3](../../experiments/results/mini-v1-bge-m3-20261215-112923.md),
[Qwen3-Embedding](../../experiments/results/mini-v1-qwen3-embedding-0.6b-20261215-113019.md).

| Search (bge-m3) | Recall@1 | Recall@5 | MRR@10 | Median ms |
|---|---:|---:|---:|---:|
| dense | 65.6 | 92.2 | 0.771 | 35 |
| sparse, `ts_rank_cd` | 42.2 | 78.1 | 0.631 | 10 |
| sparse, `ts_rank` | 57.8 | 85.9 | 0.728 | 8 |
| sparse, BM25 | 57.8 | 90.6 | 0.748 | 113 |
| hybrid, `ts_rank_cd` | 60.9 | 98.4 | 0.781 | 57 |
| hybrid, `ts_rank` | 68.8 | 96.9 | 0.806 | 40 |
| hybrid, BM25 | 65.6 | 96.9 | 0.782 | 173 |
| hybrid, `ts_rank`, reranked | **87.5** | **100.0** | **0.943** | 428 |

| Dense search | Recall@1 | Recall@5 | Question in the other language (5) |
|---|---:|---:|---:|
| `BAAI/bge-m3` | 65.6 | 92.2 | 4 found |
| `Qwen/Qwen3-Embedding-0.6B`, with its query instruction | 57.8 | 87.5 | 3 found |

Running the same evaluation twice gave the same numbers.

## Decision

- **Embedding model stays `bge-m3`.** Qwen3-Embedding was not better on any measure, also not on
  questions in the other language. The difference is two or three questions: enough to keep the
  model, not enough to call Qwen worse in general.
- **Word search ranks with `ts_rank` instead of `ts_rank_cd`.** `ts_rank_cd` rewards words that
  stand close together; the words of a question are rarely next to each other in the answer.
  `ts_rank` was better alone (a page with the answer first for 20 questions instead of 15) and in
  hybrid search (23 instead of 21; Recall@5 −1.5, one page of a multi-page question). It costs the
  same and changes no stored data, so no document has to be processed again.
- **BM25 stays an evaluation option.** Best word search on its own, but no better in hybrid
  search, and it reads every word of every chunk in scope: three times slower here, much more in
  large workspaces.
- **Hybrid search stays the default.** Recall@5 96.9 against 92.2 for dense alone: the language
  model will read the first five results.
- **Reranking is on by default where it is set up.** It was the largest gain: a page with the
  answer first for 29 of 32 questions instead of 23, and in the first five for all. The web app
  checks the box when the server has a reranker. A server without a GPU still has none (ADR 9).

## Consequences

- 32 questions are few. Differences of one or two questions are noise; only the reranker gain and
  `ts_rank_cd` being last are clear. M4 brings 150 questions and confidence intervals.
- All questions are `dev`: these settings were tuned on them. Results to be reported need the
  `test` split.
- Recall@1 cannot reach 100 for `multi_page` questions unless one chunk covers both pages.
- The query instruction of Qwen3-Embedding needed a change of the inference API: `/embed` now
  says whether a text is a query or a document. Models without such prompts ignore it.

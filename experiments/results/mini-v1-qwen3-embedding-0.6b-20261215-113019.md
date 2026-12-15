# mini v1: retrieval

- Date: 2026-12-15 11:30 UTC, commit be096e6-dirty (uncommitted changes of day 21)
- Embedding model: `Qwen/Qwen3-Embedding-0.6B@97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`
- Reranker: `BAAI/bge-reranker-v2-m3@953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`
- Parser: pdfium, device: cuda

32 questions with an answer; unanswerable ones are left out. Recall in percent; for multi_page questions, the share of their pages.

| Search | Recall@1 | Recall@5 | MRR@10 | Median ms |
|---|---:|---:|---:|---:|
| dense | 57.8 | 87.5 | 0.711 | 54 |
| sparse (ts_rank_cd) | 42.2 | 78.1 | 0.631 | 9 |
| sparse (ts_rank) | 57.8 | 85.9 | 0.728 | 7 |
| sparse (BM25) | 57.8 | 90.6 | 0.748 | 131 |
| hybrid (ts_rank_cd) | 54.7 | 90.6 | 0.752 | 63 |
| hybrid (ts_rank) | 67.2 | 85.9 | 0.808 | 59 |
| hybrid (BM25) | 64.1 | 85.9 | 0.773 | 190 |
| hybrid (ts_rank) + rerank | 87.5 | 100.0 | 0.943 | 480 |

Recall@5 by type:

| Search | fact (14) | multi_page (6) | numeric (5) | table (7) |
|---|---:|---:|---:|---:|
| dense | 85.7 | 83.3 | 100.0 | 85.7 |
| sparse (ts_rank_cd) | 71.4 | 66.7 | 100.0 | 85.7 |
| sparse (ts_rank) | 78.6 | 91.7 | 100.0 | 85.7 |
| sparse (BM25) | 85.7 | 83.3 | 100.0 | 100.0 |
| hybrid (ts_rank_cd) | 85.7 | 83.3 | 100.0 | 100.0 |
| hybrid (ts_rank) | 85.7 | 75.0 | 100.0 | 85.7 |
| hybrid (BM25) | 85.7 | 75.0 | 100.0 | 85.7 |
| hybrid (ts_rank) + rerank | 100.0 | 100.0 | 100.0 | 100.0 |

Recall@5 by question language:

| Search | en (13) | tr (19) |
|---|---:|---:|
| dense | 76.9 | 94.7 |
| sparse (ts_rank_cd) | 69.2 | 84.2 |
| sparse (ts_rank) | 73.1 | 94.7 |
| sparse (BM25) | 76.9 | 100.0 |
| hybrid (ts_rank_cd) | 80.8 | 97.4 |
| hybrid (ts_rank) | 76.9 | 92.1 |
| hybrid (BM25) | 76.9 | 92.1 |
| hybrid (ts_rank) + rerank | 100.0 | 100.0 |

Recall@5 by document language:

| Search | other language (5) | same language (27) |
|---|---:|---:|
| dense | 60.0 | 92.6 |
| sparse (ts_rank_cd) | 20.0 | 88.9 |
| sparse (ts_rank) | 20.0 | 98.1 |
| sparse (BM25) | 60.0 | 96.3 |
| hybrid (ts_rank_cd) | 60.0 | 96.3 |
| hybrid (ts_rank) | 60.0 | 90.7 |
| hybrid (BM25) | 40.0 | 94.4 |
| hybrid (ts_rank) + rerank | 100.0 | 100.0 |

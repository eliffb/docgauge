# ADR 9: The reranker is optional and runs on a GPU

**Status:** accepted, December 2026. Partly replaced by [ADR 11](0011-retrieval-settings.md).

## Context

The search compares vectors that were made without knowing the question. A reranker
(`bge-reranker-v2-m3`, Apache-2.0) reads the question together with each candidate. That is usually
more accurate, but it is work for every question instead of once per document.

## Measured

28-page document, 14 questions, 30 candidates of about 300 tokens each:

| | i7-11800H | RTX 3060 Laptop |
|---|---|---|
| Reranking 30 candidates (median) | 21.6 s | 0.56 s |
| Embedding chunks | 1.5 per second | 50 per second |
| GPU memory for both models | | 2.4 GB |

Reranking put the right page into the first five for 14 of 14 questions instead of 13, but did not
bring it to the first place more often (11 of 14 both times). That is too little data for a verdict.

## Decision

- **Off by default.** `docker-compose.gpu.yml` runs both models on an NVIDIA card and turns the
  reranker on. Without it, the second model is neither downloaded nor loaded.
- **Only on request** (`rerank: true`), until the evaluation set shows that it helps.
- **30 candidates, at most 1024 tokens** for question and text together, so no chunk is cut.
- **An installation without a reranker answers `400`** instead of ignoring the option. A benchmark
  must never believe that it measured reranking when it did not.
- The device is not part of the configuration hash: the vectors of both are practically the same
  (similarity of at least 0.9997), so documents do not have to be processed again.

## Alternatives

- **Fewer candidates on a CPU:** 10 candidates would still take about 7 seconds.
- **A smaller reranker:** faster, but many of them are made for English only.

## Consequences

- The GPU image has 9.6 GB instead of 2.1 GB.
- Both models use 16-bit numbers on the GPU, which leaves about 3.5 GB of a 6 GB card for a local
  language model.

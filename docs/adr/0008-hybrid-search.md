# ADR 8: Hybrid search inside PostgreSQL

**Status:** accepted, December 2026. Partly replaced by [ADR 11](0011-retrieval-settings.md), which confirms the default mode by measurement.

## Context

Search by meaning misses exact terms such as codes and names. Search by words misses other wordings
and other languages. Documents are in Turkish, English or a mix.

## Decision

Both searches run in PostgreSQL, 30 candidates each, and are joined with Reciprocal Rank Fusion
(`k = 60`). Every hit says which search found it, at which rank and with which score.

- **Access is part of every query.** The workspace filter is in the same SQL as the ranking, never
  a step afterwards.
- **Only vectors of the current configuration are searched.** The answer counts the documents that
  were left out.
- **Turkish needs two extra steps.** PostgreSQL turns `I` into `i`, so `IŞIK` would never match
  `ışık`: letters are lowered the Turkish way first. After stemming, `ş` becomes `s` and so on,
  because people often type `sube` for `şube`.
- **One language per document**, from its most frequent function words. It only selects the stemmer.
- **One matching word is enough.** The query functions of PostgreSQL demand all words, which hardly
  any text fulfils for a question in natural language.
- **No fallback when the embedding model is down.** The API answers `503` rather than returning
  worse results without saying so.

## Alternatives

- **Elasticsearch or OpenSearch:** real BM25, but another system to run, and access rules and
  deletions would have to be kept in step with PostgreSQL.
- **Adding up the scores:** cosine similarity and `ts_rank_cd` have different scales. Ranks do not.

## Consequences

- `ts_rank_cd` is not BM25: it does not know that a rare word says more than a common one.
- A first try with 14 questions on one document put dense search slightly ahead of hybrid search,
  and BM25 did not change that. This is too little data for a decision. The evaluation set of M2
  compares the modes and the ranking functions.

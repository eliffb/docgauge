# ADR 10: Datasets point to public PDFs and keep evidence as page and quote

**Status:** accepted, December 2026

## Context

Retrieval settings (dense, sparse, hybrid, reranking, the embedding model) are to be chosen by
measurement. That needs questions with known answers, and the measurement must stay comparable
while chunking, parsers and models change.

## Decision

- **Evidence is a page number and a short quote**, never a chunk id. Chunks change with every
  chunking setting; pages stay. A search result counts as a hit if its pages contain an evidence
  page.
- **Quotes are checked against the text the worker extracts**, OCR included (`dataset check`).
  A quote that only a human can see on the page would test the reader, not the search.
- **PDFs are not committed.** The dataset lists the URL, the SHA-256 checksum and the licence.
  A changed source file stops the download instead of silently shifting pages.
- **Only documents whose reuse is clearly allowed:** officially published Turkish legislation
  (article 31 of Law No. 5846) and works of the U.S. federal government.
- **JSON and JSON Lines**, readable without extra libraries and easy to review line by line.
- **Every question has a status.** Questions drafted with a language model stay `draft` until a
  person checks them against the document.
- **About one in five questions has no answer** in the documents, so that later the QA part can
  be measured on refusing as well as on answering.

## Consequences

- The scanned document ties a few quotes to Tesseract's output. A new Tesseract version can make
  them fail; the check then shows which ones.
- `check` needs the backend image because of Tesseract. Structure and references are tested
  without it in the normal test run.
- Consolidated legislation on mevzuat.gov.tr changes when a law is amended. The checksum makes
  this visible; the questions then need a review before the new file is accepted.

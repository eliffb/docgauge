# ADR 19: Closed-book and oracle runs tell where a wrong answer comes from

## Context

A score with the search mixes three things: whether the search found the page, whether the
model read it well, and whether the model knew the answer anyway. ADR 17 found answer-v1 right
on 78% of the questions of `mini`, but not why the other 22% were wrong, nor whether the 78%
came from the documents.

## Decision

- A run has a `context`: `retrieval` (the search results, as before), `oracle` (the pages of the
  question's evidence, whole, instead of the search results) or `closed_book` (no sources, with
  its own prompt `closed-book-v1` that asks for an answer from memory or `NOT_FOUND`).
- Oracle gives whole pages, in the order of the evidence, still trimmed to the context window.
  An unanswerable question has no evidence pages, so oracle searches for it as usual: abstaining
  is measured the same way in both.
- Closed book has no pages and no repair. Its score is Correct only; Grounded means nothing
  without sources.
- `dataset attribute` compares a run with its oracle on each question with answer keys:
  - right with the search;
  - **search missed**: wrong, right with the oracle, and the page was not among the sources;
  - **search noise**: wrong, right with the oracle, but the page was among the sources: the
    other sources or the cut into chunks misled the model;
  - **model**: wrong even with the pages of the answer.
  With `--closed-book`, it also says which questions the model answers without documents.
- The runs of an experiment keep their earlier key and fingerprint when `context` is
  `retrieval`, so experiments started before this continue.
- The cost ceiling follows the context: nothing to read for closed book, whole pages (8,000
  characters each) for oracle.

## Results (mini v2, Llama 3 8B, answer-v1, no rerank)

[experiments/configs/controls.yaml](../../experiments/configs/controls.yaml), 120 answers, no
errors. Percentages of the 32 answerable questions with their 95% bootstrap interval; Abstained
of the 8 unanswerable ones.

| Context | Correct | Supported | Grounded | Abstained |
|---|---:|---:|---:|---:|
| retrieval (search, 5 sources) | 78 (62-91) | 31 (16-47) | 44 (28-59) | 100 |
| oracle (pages of the answer) | 88 (75-97) | 69 (53-84) | 78 (62-91) | 100 |
| closed book (no documents) | 12 (3-25) | 0 | 0 | 50 |

Paired, retrieval → oracle: Grounded +34 points (+9 to +59) and Supported +38 (+16 to +59) are
decided; Correct +9 (−9 to +28) is not.

`dataset attribute` on the 7 wrong answers with the search:

| Cause | Questions |
|---|---|
| search missed the page | 1: csf-06 |
| search noise: the page was there, right only with it alone | 5: kvkk-02, kvkk-06, belediye-03, airmf-05, airmf-06 |
| model: wrong even with the right pages | 1: tuketici-03 |

- **The search mostly costs grounding, not correctness.** With the pages of the answer the model
  cites the right page far more often; whether the answer itself is right changes less.
- **Most search errors are noise, not misses.** The page with the answer was among the five
  sources in 5 of 6 cases. Fewer or better ordered sources (the reranker, ADR 9) are the next
  thing to try, before a better embedding model.
- **The questions measure reading, not memory.** Without documents the model is right on 4
  questions (12%): kvkk-05 (Ankara), tuketici-04 (14 days), tuketici-05 and belediye-06, facts a
  model can know. They stay in `mini` but are listed here. Without documents it also answers 4 of
  the 8 unanswerable questions instead of saying it does not know.
- Oracle is not better everywhere: it is wrong on 3 questions the search got right (kvkk-03,
  tuketici-06, tuketici-07), which is one reason the Correct difference is not decided.

## Consequences

- Oracle is an upper bound for the search, not for the system: whole pages are more context than
  chunks, so the model may do better with them than with a perfect search of chunks.
- A high closed-book score means that the questions measure memory, not reading. Questions the
  model answers by heart should be replaced, or reported apart.
- "Search noise" is a lower bound of what reranking or fewer sources could win.

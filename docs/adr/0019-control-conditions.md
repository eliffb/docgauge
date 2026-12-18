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

## Results

Not measured yet: [experiments/configs/controls.yaml](../../experiments/configs/controls.yaml)
runs the three settings with Llama 3 8B on `mini`.

## Consequences

- Oracle is an upper bound for the search, not for the system: whole pages are more context than
  chunks, so the model may do better with them than with a perfect search of chunks.
- A high closed-book score means that the questions measure memory, not reading. Questions the
  model answers by heart should be replaced, or reported apart.
- "Search noise" is a lower bound of what reranking or fewer sources could win.

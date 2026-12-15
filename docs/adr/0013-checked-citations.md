# ADR 13: Answers quote their sources, and the server checks each quote

**Status:** accepted, December 2026.

## Context

A model that is given document parts can still answer from memory, invent a page or put words in
a document's mouth. A source link alone shows where an answer claims to come from, not that the
document says it. The check has to work for small local models that follow instructions loosely.

## Decision

- **The model sees numbered sources, not ids.** The first five search results (ADR 11) go into
  the prompt as `<source id="S1" document="..." pages="...">`. A document cannot close its own
  source: `<source` and `</source` in its text are changed before the prompt is built.
- **The model cites with a marker and a quote.** After each statement it writes `[S1]`. After a
  line with three dashes it writes one line per source with a short quote copied from it.
  Without an answer in the sources it writes only `NOT_FOUND`.
- **The server checks every source the answer names.** Each gets one of: verified,
  `unknown_source` (not one it was given), `no_quote`, `quote_too_short` (under 8 characters,
  which would be found almost anywhere) or `quote_not_found`. Unverified sources are kept and
  shown with the reason, not hidden: hiding them would make the answers look better than they
  are, and the counts become a metric in M4.
- **Quotes are compared the way a reader would**, with the normalization of the dataset check
  (ADR 10): line breaks, case, Turkish `I`, quote marks, dashes, hyphens left in or between words
  by the PDF, and `...` for left-out words. Words themselves must match: `Ankara'dır` is not
  `Ankara'dadır`, and a translated quote is not a quote.
- **A verified quote is placed on its page.** For a source of several pages, the page texts are
  read to find the one with the quote.
- **Without search results the model is not asked.** It could only answer from memory.
- **Prompts are files with a version** (`answer-v1.txt`). Every answer keeps the version and the
  SHA-256 of the text. A test holds the hash of each published version, so a change needs a new
  file.

## Consequences

- A verified quote proves that the words are in the document, not that they support the answer.
  That needs the evaluation of M4.
- The format is plain text, not JSON, so the answer can be shown while it is written (day 24).
  The parser accepts common deviations: typographic quote marks, a colon or dash after the
  marker, `[S1, S2]`, quote lines without the separator line, and lines such as
  `[S2] "NOT_FOUND"` for sources the answer does not use, which are left out.
- A first try with Llama 3 8B on seven questions of the `mini` set: both questions without an
  answer got `NOT_FOUND`; the others got the right facts, but often in English for Turkish
  questions and with quotes that were translated or not in the format. Choosing a local model
  that follows the format is day 26.

# ADR 15: Multimodal mode gives a vision model the found pages as images

**Status:** accepted, December 2026.

## Context

Text extraction loses what a page says through its layout: which cell of a table belongs to
which row and column, a chart, a stamp, a scanned form. In the `mini` set, 7 of 40 questions
have their answer in a table. A model that can read images can read the page itself.

Images are expensive. A page at 1280 pixels costs about 1500 tokens for Claude and for
Qwen2.5-VL, about as much as the five text sources together. A local model has a small context
(Ollama: 4096 tokens unless set otherwise), and it cuts a prompt that is too long from the start
without an error, so the system prompt would be lost first.

## Decision

- **A mode, chosen per question.** `POST /workspaces/{id}/chat` takes `mode: "text" | "pages"`.
  Only a model with `"vision": true` in `DOCGAUGE_LLM_MODELS` accepts `pages`; other models get
  `400 model_cannot_see`. The web app shows "Show the pages" only for such a model.
- **Images in addition to the text, not instead of it.** The model still gets the text of each
  source, and quotes are still checked against that text (ADR 13). Images cannot be checked
  that way, so they help the model read, but they are never the evidence.
- **The best pages first, at most four.** Pages are taken in the order of the sources; a page
  that two sources share is sent once. Each page is rendered with PDFium to a JPEG with a long
  edge of 1280 pixels. A page that cannot be rendered is left out; the text is still there.
- **Its own prompt version,** `answer-pages-v1`: the rules of `answer-v2` and one more, that
  images are for tables and layout and quotes come from the text.
- **Every source records which of its pages went as images** (`image_pages`), so an answer
  stays traceable, and the screen says "2 pages as images".
- **The context is checked before the request.** A model can have `context_tokens`. The prompt
  is estimated (characters / 3, and 1600 tokens per image), and the least relevant sources are
  left out until it fits with the output limit. A warning is logged. This also protects text
  mode: 8 sources do not fit into 4096 tokens with 1024 for the answer.

## Consequences

- Whether pages help is measured, not assumed: `dataset answer --pages` compares a vision model
  with and without them on the same questions. On the development laptop (6 GB GPU) this could
  not be done: Qwen2.5-VL 3B needed 42 seconds for one small page image, and a question with four
  pages ran past the five-minute timeout. Without images it grounded 9 percent of the answers
  (ADR 16), too weak to compare. The measurement waits for a stronger GPU or a hosted vision
  model.
- Pillow encodes the JPEGs and is now a direct dependency. The tests ran with it because another
  package brought it along; the API image did not have it, and the first measurement with pages
  failed on that.
- Pages mode is slower and costs more with a hosted model. It is off by default.
- For a local vision model with Ollama, the context has to be raised on the server or in a
  model file (`PARAMETER num_ctx`), and `context_tokens` set to the same value.

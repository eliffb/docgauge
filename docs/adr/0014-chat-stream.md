# ADR 14: Chat answers stream as events, each question on its own

**Status:** accepted, December 2026.

## Context

A local model needs several seconds for an answer, so the answer has to appear while it is
written. The model's output also contains things the user must not see: the quote lines after
the separator, and `NOT_FOUND`. Answers have to be kept, together with what they were made
from, so that a conversation can be read again and an answer can be traced. The benchmark of M4
must measure the same pipeline that the chat uses.

## Decision

- **Server-Sent Events over `POST /workspaces/{id}/chat`.** The question is in the body, not in
  the URL, because URLs end up in logs. The browser's `EventSource` only makes GET requests, so
  the web app reads the stream with `fetch`. Each event is one JSON object with a `type` field:
  `retrieval`, `token` (any number), `citations`, `done`, or `error` in place of the last two.
  The event types are in the OpenAPI schema, so the web app gets them as TypeScript types.
- **Everything that can fail with an HTTP status happens before the stream.** An unknown model
  (`404`), a model whose API key is missing (`503`), a conversation of someone else (`404`),
  and a search that fails (`503`). After the first byte the status is already `200`, so a
  failing model is reported with an `error` event.
- **The question is saved after the search and before the model is asked.** A failed search
  leaves nothing behind, and a user who reloads the page during the answer still sees the
  question.
- **The answer is always saved**, also when it does not complete: `failed` with an error code
  when the model fails, `stopped` with the text written so far when the user leaves. The save
  is shielded from the cancellation that closing the connection causes.
- **Quote lines and `NOT_FOUND` never reach the screen.** A line is held back until it is clear
  that it belongs to the answer, usually after its first characters. The `citations` event
  carries the checked answer, which replaces the streamed pieces. A test feeds outputs to the
  filter in every way of cutting them and compares the result with the parser of ADR 13.
- **The provider's error message is not sent.** It may contain addresses or parts of the
  prompt. The user gets a fixed code and message (`rate_limited`, `model_unavailable`,
  `context_too_long`, `model_rejected_request`, `answer_failed`); the log gets the error type.
- **Each question is answered on its own.** The model does not see the earlier questions of the
  conversation. Follow-up questions that depend on earlier ones ("and the second one?") are
  not understood. In return, a chat answer is exactly what the benchmark measures.
- **A conversation belongs to one user** and stays private from the other members of the
  workspace. Its documents are fixed when it starts.
- **An answer keeps its trace:** the sources it was given (without their texts), the checked
  citations, the model, the prompt version and hash, tokens and times.

## Consequences

- Follow-up questions need a question rewriting step (the question is rewritten with the
  conversation before the search). That changes what is measured, so it waits until the
  benchmark exists and can show whether it helps.
- Chat does not use the reranker yet. Day 26 measures whether it is worth the time.
- An answer that streams lines starting with `[S1]` shows them a moment later than other lines.
- A server that dies in the middle of an answer leaves the question without an answer. The
  conversation shows that as a question without a reply.

## Update: the screen shows the answer whole

Tried in the browser, the streamed text looked unfinished: the answer grew word by word, its
`[S1]` markers could not be clicked yet, and the sources and their checks arrived only at the
end. A sentence read before its quote is checked also looks more certain than it is. The web
app therefore no longer shows the text while it comes. It uses the events to show the steps
(searching, reading N parts, writing and checking), keeps "Stop" working, and shows the answer
together with its checked sources when `done` arrives. The API is unchanged: another client
can still show the tokens.

# ADR 12: Two adapters for language models, tested with recorded responses

**Status:** accepted, December 2026.

## Context

Answers and the benchmark (M4) must run the same pipeline on local models (Ollama, perhaps vLLM)
and hosted ones (Claude), and compare them. Changing the model must be a change of settings, not
of code. CI must not call paid APIs.

## Decision

- **One interface** (`app/modules/providers/llm/base.py`): `generate`, `stream` and
  `health_check`. A request is a list of messages made of text and image parts. A result says
  which model the API ran, why the answer ended (`stop`, `length`, `refusal`, `other`), the
  token counts, the latency and, when streamed, the time to the first token.
- **Two adapters.** `openai_compatible` speaks the Chat Completions API. OpenAI, Ollama and vLLM
  all serve it, so one adapter covers them; it uses `httpx2`, like the rest of the backend.
  `anthropic` uses Anthropic's official SDK, which is built on `httpx2` too. The two APIs differ
  in where the system prompt goes, how images are sent, the stream events and the errors. That
  is what tests whether the interface is general.
- **Same errors for all providers:** `RateLimitedError`, `ProviderUnavailableError`,
  `ContextTooLongError`, `InvalidRequestError`. Only the first two say they are worth trying
  again. The adapters do not retry themselves, and the SDK's own retries are off: whether and
  when to try again is decided in one place, by the caller.
- **Settings refuse what a provider refuses.** The API version of the current Anthropic SDK
  rejects `temperature` on every model, so a Claude model with a temperature fails at startup,
  not on each question. Provider-specific fields such as `output_config.effort` go in `extra`.
- **Models come from the server's settings** (`DOCGAUGE_LLM_MODELS`), never from a request, so
  a user cannot make the server call an address of their choice (SSRF). A key is named by its
  environment variable (`api_key_env`); the key itself is in no setting, log or response.
  Anthropic models count as hosted: document text leaves the server, and the web app will say so.
- **Contract tests with recorded responses** (`tests/unit/test_llm_providers.py`). The same tests
  run against both adapters and the fake: text, model, tokens, streaming, cut-off answers, every
  error type, an unreachable server, health checks. The Ollama responses were recorded from a
  real server. The Anthropic responses follow the documented format, because there was no key;
  they should be replaced by recorded ones.

## Consequences

- Another provider with its own API (Gemini, for example) needs a third adapter and passes the
  same tests. One that copies the Chat Completions API needs only settings.
- Tool use is not in the interface. The pipeline does not need it, and the plan gives the model
  no tools (prompt injection from documents).
- Ollama cuts a prompt that does not fit its context silently, without an error. The pipeline
  has to check the length itself before sending (day 26).

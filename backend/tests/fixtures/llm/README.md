# Recorded provider responses

The same contract tests run against each provider with these responses
(`tests/unit/test_llm_providers.py`). No test calls a real API.

| Folder | Source |
|---|---|
| `openai_compatible/` | `answer*.json`, `stream*.sse`, `models.json` and `not_found.json` were recorded from Ollama 0.12 with `qwen2.5:0.5b`. `rate_limited.json`, `unavailable.json` and `context_too_long.json` follow the OpenAI error format; Ollama does not produce them. |
| `anthropic/` | Written after the documented Messages API format, not recorded: there was no API key. Replace them with recorded ones when there is. |

# ADR 16: Answer settings are chosen by measurement

**Status:** accepted, December 2026.

## Context

The first answers of a local model (Day 23) looked weak: quotes that were headings, quotes that
were not in the source, answers in the wrong language. There were many ideas to improve them: a
new prompt, more sources, another model, a second request to fix the quotes. Judged by one
question, each idea looks like it helps. The plan's rule is to decide on the `mini` set.

`dataset answer` asks all 40 questions with one setting and scores search and model apart:

- **Retrieved:** a page with the answer was among the sources (search).
- **Grounded:** the answer cites such a page with a quote that is really in the source (model).
- **Abstained:** an unanswerable question was answered with "not in the documents".

Grounded is not correctness: an answer can cite the right page and still be wrong. A judge for
that comes with the benchmark (M4); until then the reports contain every answer to be read.

## Results

`mini` v1, 32 answerable and 8 unanswerable questions, hybrid search without the reranker (it is
not set up in the measured stack), Ollama 0.12.3 on a 6 GB laptop GPU, temperature 0.
Percentages; the full table is [experiments/results/answers.md](../../experiments/results/answers.md).

| Model | Prompt | Sources | Repair | Grounded | Abstained | Verified quotes | Median s |
|---|---|---:|---|---:|---:|---:|---:|
| Llama 3 8B | answer-v1 | 5 | no | 47 | 100 | 64 | 4.8 |
| Llama 3 8B | answer-v2 | 5 | no | **59** | 100 | 71 | 4.9 |
| Llama 3 8B | answer-v2 | 8 | no | 59 | 100 | 69 | 4.7 |
| Llama 3 8B | answer-v2 | 5 | yes | 62 | 100 | 83 | 5.8 |
| Qwen2.5 7B | answer-v2 | 5 | no | 56 | 88 | 74 | 4.7 |
| Qwen2.5-VL 3B | answer-v2 | 5 | no | 9 | 0 | 12 | 1.9 |

The search found a page with the answer for 31 of 32 questions in every run, so the losses are
the model's.

## Decision

- **`answer-v2` is the default prompt.** It asks for the answer in the first sentence, a whole
  sentence of at least six words as the quote, never a heading, and shows one example (about an
  invented document, so that it cannot leak an answer of the dataset). Grounded rose from 47 to
  59 percent.
- **Llama 3 8B stays the local model.** Qwen2.5 7B grounds nearly as often, but it answered one
  unanswerable question from its own knowledge; Llama said "not in the documents" every time.
- **5 sources.** 8 did not ground more, cost more time and do not fit into Ollama's default
  context with 1024 tokens for the answer (see below).
- **No repair request in the chat.** It grounded one more question of 32 and verified more
  quotes, for about a second more. One question is within the noise of this set. It stays an
  option of `dataset answer --repair` to measure again on a larger set.
- **A quote found in another source that the model was given counts for that source**
  (`found_in`). Models mix up the numbers of neighbouring sources; the quote then still proves
  the statement, and the screen opens the page where it is. Before this, such quotes counted as
  not found, which made Qwen look much worse than it is (34 instead of 56 percent).
- **Short quotes that are not sentences, and quotes in capitals, are weak evidence.** They are
  verified but shown as "only a few words": usually headings or table headers.
- **The prompt is checked against the model's context.** A model has `context_tokens`; sources
  are left out from the end until the prompt fits (ADR 15). Ollama would otherwise cut the prompt
  from the start without an error.

## Consequences

- The numbers come from 32 questions that were also used to choose these settings, so they are
  not a final result. The benchmark (M4) measures on a larger set with a test split.
- The reranker was not part of these runs. With it, the search finds the answer's page first more
  often (ADR 11); whether that changes the answers is measured when it is set up.
- A Claude run as an upper bound needs the user's approval, because it costs money.

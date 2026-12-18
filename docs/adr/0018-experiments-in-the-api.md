# ADR 18: Experiments run in the worker, within a budget checked before each question

## Context

Until Day 30 an experiment ran from the command line, with its files in the repository. The
web app (Day 35) needs to start one, follow it and read its answers. Hosted models cost money
per token, so an experiment must not be able to spend more than its owner allowed.

## Decision

- **Tables:** `datasets` (versioned, `draft` or `published`), `evaluation_cases` (a question
  as the dataset format has it, in JSONB, checked by the same Pydantic model as
  `questions.jsonl`), `benchmark_experiments`, `benchmark_runs` (one per setting, with its meta)
  and `benchmark_results` (one per question and run, with the raw record).
- **A published dataset never changes.** `publish` checks the dataset as a whole and stores the
  SHA-256 of its questions as canonical JSON lines. A change is a new version. An experiment can
  only use a published dataset, and the dataset cannot be deleted while experiments use it.
- **Import is all or nothing.** A bad line rejects the file with its line number; a question
  with an existing id replaces it.
- **Documents are found by SHA-256.** The dataset lists its PDFs with their checksum; the
  experiment uses the ready documents of the workspace with the same checksum, or is refused.
- **Every setting is checked before anything is saved:** the model exists, the API key is set,
  the prompt exists, pages only with vision, rerank only with a reranker, and a hosted model has
  prices (`input_usd_per_mtok`, `output_usd_per_mtok`).
- **The cost is estimated as a ceiling:** every source as long as a chunk over two pages, every
  answer as long as `max_output_tokens`, twice with repair, inside the context window. `dry_run`
  returns it without saving anything. `budget_usd` is required as soon as the estimate is not
  zero.
- **The budget is checked before each question:** a question whose ceiling would take the
  experiment over the budget is not started, and the experiment ends as `over_budget`. Spent is
  counted from the tokens the provider reports; where it reports none (an error, a time-out), the
  question counts as its ceiling, since a call that failed late may still be billed.
- **The worker runs slices of 45 minutes** on its own queue, `experiments`. Each answer is
  committed on its own; a slice that runs out of time queues the next one, which skips the
  answered questions. A PostgreSQL advisory lock, on a connection of its own, lets one worker at
  a time run an experiment; a sweep every five minutes queues again experiments that were not
  dispatched or whose worker stopped.

## Results (mini v2, 40 questions, Llama 3 8B, through the API and the worker)

The prompt experiment of Day 30 again, started with `POST /experiments` and run by the worker:
80 answers in 6 minutes 47 seconds, no errors, $0 (a local model; `dry_run` said the same).
Percentages with their 95% bootstrap interval, on the 32 answerable questions.

| Setting | Correct | Supported | Grounded | Abstained (8) |
|---|---:|---:|---:|---:|
| answer-v1, command line (ADR 17) | 78 (62-91) | 34 (19-50) | 47 (31-62) | |
| answer-v1, API | 78 (62-91) | 31 (16-47) | 44 (28-62) | 100 |
| answer-v2, command line (ADR 17) | 66 (50-81) | 38 (22-53) | 59 (41-75) | |
| answer-v2, API | 66 (50-81) | 34 (19-50) | 56 (38-72) | 100 |

- Correct is the same; Supported and Grounded are one question lower in both runs. With
  temperature 0, the same model digest and the same prompt, the answers are almost, not exactly,
  the same: this is why the configuration is what is reproduced, not the answers.
- The finding of ADR 17 stands: answer-v1 is more often correct, answer-v2 more often grounded.
- The runs had no commit in their meta: the worker did not get `GIT_SHA`. Compose now passes it.

## Alternatives

- **An average instead of a ceiling:** closer to the real cost, but an average can be exceeded,
  and a budget that can be exceeded is no budget.
- **Checking the budget after each question only:** simple, but the last question could cost
  any amount above it.
- **One long task:** Celery stops a task after 60 minutes and Redis hands out a task again
  after 90; slices avoid both, and a stopped worker loses one question at most.
- **Questions in their own columns:** queries by split and type use the columns that exist; the
  rest stays in JSONB, so the dataset format has one definition, its Pydantic model.

## Consequences

- The ceiling is far above the real cost (often ten times), so a budget stops an experiment
  earlier than needed. The estimate says so; the real spending is shown next to it.
- The budget holds as long as no question goes over its ceiling. A provider that counts tokens
  differently from three characters per token could go over by a small part of one question.
- The command line keeps its files: the hash of `questions.jsonl` there is of the file bytes,
  here of the canonical JSON lines, so the two do not match.

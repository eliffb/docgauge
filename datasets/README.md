# Evaluation datasets

Questions about public documents, each with the page where the answer is. They measure how
well DocGauge finds and answers things, and they decide settings instead of guesses.

The PDFs are not part of the repository. Each dataset lists where to download them and their
SHA-256 checksum, so everybody gets exactly the same files.

## `mini`

The first, small set: 5 documents (186 pages), 40 questions, all in the `dev` split. It is used to
choose the retrieval settings, so it must not be used to report final results.

| Document | Language | Pages | Why it is here |
|---|---|---|---|
| Personal Data Protection Law, Official Gazette 2016 | Turkish | 19 | Scanned, every page needs OCR; a scanned table |
| Consumer Protection Law | Turkish | 53 | Long legal text, footnotes about amendments |
| Municipal Revenue Law | Turkish | 34 | Tariff tables with amounts |
| NIST AI Risk Management Framework 1.0 | English | 48 | Tables that run over several pages |
| NIST Cybersecurity Framework 2.0 | English | 32 | Tables of identifiers |

| Question type | Count | |
|---|---|---|
| `fact` | 14 | One statement on one page |
| `numeric` | 5 | A number, a period or an amount |
| `table` | 7 | The answer is in a table |
| `multi_page` | 6 | The answer needs two pages |
| `unanswerable` | 8 | None of the documents answers it; a good system says so |

Five questions are asked in the other language than their document (Turkish about English and
the other way round), because the embedding model is meant to handle that.

**How the questions were made:** drafted with the help of a language model from the page texts
that DocGauge extracts, then checked by `dataset check` (every quote is on its page). Their status
is `draft` until a person has compared them with the documents; such a review changes it to
`verified`.

## `bench`

The benchmark: 15 documents (571 pages), 160 questions. Results are reported on its `test`
split only; settings and prompts are chosen on `dev`.

- **dev, 50 questions:** the 40 questions of `mini`, on which the settings were already chosen,
  and one new question for each new document.
- **test, 110 questions:** eleven new questions for each of the ten new documents, two of them
  unanswerable. No setting has seen them.
- The 5 documents of `mini` and 10 new ones: five Turkish laws (e-commerce, internet
  publications, occupational health and safety, misdemeanours, stamp tax with its rate tables)
  and five NIST publications (zero trust, Privacy Framework, SSDF, the Generative AI Profile,
  incident response). Eight documents are Turkish, seven English.

| | dev | test |
|---|---:|---:|
| `fact` | 20 | 45 |
| `numeric` | 6 | 15 |
| `table` | 9 | 16 |
| `multi_page` | 7 | 14 |
| `unanswerable` | 8 | 20 |

One question per new document is asked in the other language than the document.

**How the questions were made:** drafted by a language model (Claude) from the page texts that
`dataset pages` writes. A script found the page of every quote, refused quotes found on more than
one page, and `dataset check` confirmed each quote on its page as the worker reads it. That checks
that the evidence exists; it does not check that the expected answer is the best reading of the
law. All 160 questions are `draft` until a person has read them against the documents.

Many Turkish documents are consolidated texts from mevzuat.gov.tr: when a law is amended the
file changes, its checksum fails on purpose, and the questions must be checked again.

### Licences

- Turkish legislation published officially may be reproduced freely (article 31 of Law No. 5846
  on Intellectual and Artistic Works).
- NIST publications are works of the U.S. federal government and not subject to copyright in the
  United States (17 U.S.C. 105).

The quotes in the questions are short excerpts of these documents.

## Format

A dataset is a directory with two files.

`documents.json`: the name, the version and the documents.

```json
{
  "id": "tr-tuketici",
  "language": "tr",
  "url": "https://www.mevzuat.gov.tr/MevzuatMetin/1.5.6502.pdf",
  "sha256": "943f70aa…",
  "pages": 53,
  "license": "…"
}
```

`questions.jsonl`: one question per line.

```json
{"id": "tuketici-04", "split": "dev", "language": "tr", "type": "numeric",
 "question": "Tüketici, tüketici kredisi sözleşmesinden kaç gün içinde cayabilir?",
 "answer": "On dört gün içinde, gerekçe göstermeden ve cezai şart ödemeden.",
 "answer_format": "number",
 "evidence": [{"document": "tr-tuketici", "page": 10,
               "quote": "cezai şart ödemeksizin tüketici kredisi sözleşmesinden cayma hakkına sahiptir"}],
 "status": "draft"}
```

Rules, checked when a dataset is loaded:

- Evidence is a page and a quote, not a chunk. Chunks change with the settings; pages do not.
- For `multi_page`, every evidence page holds a part of the answer. For the other types, each
  evidence page answers the question on its own.
- Unanswerable questions have no answer and no evidence. All others have both.
- Unknown fields are errors, so that a typo does not silently drop a field.

## Commands

From `backend/`:

```bash
uv run python -m app.cli dataset download ../datasets/mini   # download and compare checksums
```

`check` and `pages` read the pages exactly like the worker does, OCR included. Tesseract is part
of the backend image, so they run there. From the repository root:

```bash
docker compose run --rm --no-deps -v ./datasets:/datasets worker \
  python -m app.cli dataset check /datasets/mini
```

- `dataset check`: is every quote on its page? Prints the number of questions per type, language
  and status. Fails when a quote is missing.
- `dataset pages`: writes the text of every page to `datasets/.cache/<name>/pages/`, to write and
  review questions against.

Downloads and page texts are kept in `datasets/.cache/`, which git ignores. In Git Bash on
Windows, put `MSYS_NO_PATHCONV=1` before the command. On Linux, add `--user "$(id -u)"` so that
the container may write to the folder.

### Measuring the search

`dataset evaluate` needs the running stack (database, worker, inference service). It uploads the
documents into a workspace "Evaluation: mini v1" of the given account, waits until the worker has
processed them with the current settings, and asks every question with each search setting:

```bash
docker compose run --rm -v ./datasets:/datasets -v ./experiments:/experiments api \
  python -m app.cli dataset evaluate /datasets/mini --owner you@example.com
```

It prints Recall@1, Recall@5, MRR@10 and the median time per setting, broken down by question
type and language, and writes the same as Markdown and every single result as JSON to
`experiments/results/`. Running it again reuses the processed documents; after a change of
settings (for example another embedding model) it processes them again first. The documents stay
in the workspace, so the searches can be repeated in the web app.

### Answer keys

Each answerable question has `answer_keys`: the parts that a right answer cannot leave out, for
example `["30", "60"]` or `["onar|repair"]`. `|` separates alternatives; a word is a stem
(`onar` matches `onarılması`), and numbers are compared by value (`otuz` = `30`). A dataset does
not load if the expected answer lacks one of its own keys. Version 2 of `mini` added the keys;
its questions and evidence are those of version 1. See
[ADR 17](../docs/adr/0017-answer-correctness.md).

### Measuring the answers

`dataset answer` uses the same workspace and asks every question, also the unanswerable ones,
with one model from `DOCGAUGE_LLM_MODELS`:

```bash
docker compose run --rm -v ./datasets:/datasets -v ./experiments:/experiments api \
  python -m app.cli dataset answer /datasets/mini --owner you@example.com --model local
```

Options: `--prompt answer-v1`, `--sources 8`, `--no-rerank`, `--repair` (ask once more when a
quote is not found), `--pages` (multimodal, for a model with `"vision": true`) and `--limit 5` to
try a setting on the first questions. For each question it records whether a page with the answer
was among the sources (search) and whether the answer cites such a page with a verified quote
(model), and whether unanswerable questions were declined. Every answer is in the JSON report.
A full run adds a line to `experiments/results/answers-<dataset>-v<version>.md`, so that settings are compared on the
same questions; a run with `--limit` does not.

If a source changes its file, `download` stops with "the file at the source has changed". The
questions were written for the old file; check them against the new one before replacing the
checksum.

Saved reports keep every answer, so they can be scored again, and two of them compared question
by question with a 95% paired bootstrap interval:

```bash
python -m app.cli dataset score ../datasets/mini ../experiments/results/<report>.json
python -m app.cli dataset compare ../datasets/mini <first>.json <second>.json
```

## Experiments

An experiment file names a dataset and several settings, measured on the same questions:
[experiments/configs/prompts.yaml](../experiments/configs/prompts.yaml).

```bash
python -m app.cli dataset experiment ../experiments/configs/prompts.yaml --owner you@example.com
```

Each setting writes one line per answer to `experiments/runs/<experiment>/<setting>.jsonl` and
its configuration (dataset hash, prompt hash, Ollama model digest, commits) to `.meta.json`.
Run the same command again after a stop: answered questions are skipped, and a setting only
continues with the same configuration. Errors are saved, counted as wrong and shown as their own
column; after three in a row the run stops, and `--retry-errors` asks them again. `summary.md`
gets every setting with 95% intervals; `dataset compare` takes two `.jsonl` files.


## Experiments through the API

The same, without a shell: the web app (Day 35) uses these endpoints, and the worker runs the
experiment on its own queue. See [ADR 18](../docs/adr/0018-experiments-in-the-api.md).

1. `POST /api/v1/workspaces/{id}/datasets` with `name`, `version` and the `documents` of
   `documents.json`. The PDFs must be uploaded to the same workspace and ready; they are found by
   their SHA-256.
2. `POST /api/v1/datasets/{id}/cases:import` with `questions.jsonl` as the body
   (`Content-Type: application/x-ndjson`). All lines or none; an existing id is replaced.
3. `POST /api/v1/datasets/{id}/publish`. From now on the dataset never changes.
4. `POST /api/v1/workspaces/{id}/experiments` with `dataset_id`, `name`, `runs` (as in the
   YAML files), optionally `split` and `limit`, and `"dry_run": true` first: the answer is the
   most the experiment can cost. A hosted model needs `input_usd_per_mtok` and
   `output_usd_per_mtok` in `DOCGAUGE_LLM_MODELS`, and the experiment needs `budget_usd`.
5. The same without `dry_run` queues it. `GET /api/v1/experiments/{id}` shows progress, spending
   and the scores so far, `GET /api/v1/experiments/{id}/results` the answers,
   `POST /api/v1/experiments/{id}/cancel` stops it before its next question.

A question whose ceiling would take the experiment over its budget is not started; the
experiment then ends as `over_budget`.

## Controls: closed book and oracle

A run's `context` says what the model is given: `retrieval` (the default), `oracle` (the pages
of the question's evidence instead of the search results) or `closed_book` (nothing, with the
prompt `closed-book-v1`). [experiments/configs/controls.yaml](../experiments/configs/controls.yaml)
runs all three; then:

```bash
python -m app.cli dataset attribute ../datasets/mini \
  ../experiments/runs/controls/llama3-8b-answer-v1-s5-norerank.jsonl \
  ../experiments/runs/controls/llama3-8b-answer-v1-oracle.jsonl \
  --closed-book ../experiments/runs/controls/llama3-8b-closed-book-v1-closedbook.jsonl
```

It puts each wrong answer down to the search (the page was missing, or it was there among other
sources) or to the model (wrong even with the right pages), and says which questions the model
answers without documents. See [ADR 19](../docs/adr/0019-control-conditions.md).

## The judge and its calibration

A model can grade answers against the reference answer: `correct`, `partial` or `incorrect`
(prompt `judge-v1` for the content; code then caps a right answer in another language than the
question at `partial`, `--no-language` turns that off). It is trusted only as far as it agrees with a person. See
[ADR 20](../docs/adr/0020-llm-judge.md).

```bash
# 50 answers for a person to grade; fill in every "human" field, without looking at the judge.
python -m app.cli dataset labels ../datasets/mini <run>.jsonl <run>.jsonl --out ../experiments/labels/<name>.jsonl
# The judge grades the same sheet, and any run.
python -m app.cli dataset judge ../datasets/mini ../experiments/labels/<name>.jsonl --model <judge>
# Agreement and Cohen's kappa.
python -m app.cli dataset calibrate ../experiments/labels/<name>.jsonl ../experiments/labels/<name>.judge-v1-lang-<judge>.jsonl
```

The judge becomes a main metric only if the whole 95% interval of kappa is above 0.6.

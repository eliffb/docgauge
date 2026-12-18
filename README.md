# DocGauge

Evidence-grounded document question answering and systematic AI model evaluation.

Most document QA demos answer a question and hope for the best. DocGauge is built to show *where*
an answer comes from and to *measure* how good it is, for different models and retrieval settings.

> **Status:** v0.3. Documents can be uploaded, processed, read, searched and asked about in the
> browser, and both the search and the answers are measured on a first evaluation set. A larger
> benchmark is next; see the [implementation plan](docs/IMPLEMENTATION_PLAN.md) (Turkish).

![A scanned Turkish page next to the text that OCR found](docs/images/document.png)

## What works today

- Upload PDFs (checked by content, size-limited, stored once per workspace even when uploaded
  twice at the same moment).
- Background extraction of page texts. Scanned pages are read with Tesseract OCR in Turkish and
  English; each page says whether its text is native or from OCR.
- Optional [Docling](https://github.com/docling-project/docling) parser that turns tables and
  headings into Markdown.
- Web app: upload by drag and drop, follow the progress page by page, compare each page with
  its text. Tables are shown as tables.
- Hybrid search: by meaning with [bge-m3](https://huggingface.co/BAAI/bge-m3) embeddings, also
  across Turkish and English, and by words with PostgreSQL full-text search. Every hit links to
  its page and shows where each of the two searches ranked it. With an NVIDIA card, a
  [reranker](https://huggingface.co/BAAI/bge-reranker-v2-m3) reads the best 30 hits again.
- An evaluation set of 40 Turkish and English questions on 5 public documents, each with the
  page of its answer ([datasets](datasets/README.md)). A command checks every quote against the
  extracted text, OCR included.
- One command measures every search setting on that set and writes a report with the commit,
  models and dataset checksum ([results](experiments/results/)).
- Chat with a local model (Ollama) or Claude. The answer appears together with its sources,
  after they are checked; while it is written, the screen shows each step. Each source it names
  is checked (the quote must be in that part of the document) and opens its
  PDF page with the quote marked. A hosted model asks before document text leaves the machine.
  Conversations are saved with what each answer was made from.
- Multimodal mode: a model that reads images also gets the found pages as pictures, for tables
  and layout. Quotes are still checked against the text.
- One command answers every question of the evaluation set with one model and prompt, and scores
  the search and the model apart.
- An experiments page: each run of an experiment with its scores and their 95% intervals, two
  runs compared metric by metric (is the difference more than chance?) and question by question,
  with both answers side by side ([screenshot](docs/images/experiments.png)).
- Clear failures, with a specific error code for corrupted, encrypted or
  oversized documents.
- Processing survives a killed worker, a Redis outage and repeated messages. CI does all three to
  a running stack on every push.
- Sign-in with argon2 password hashes and a limit on failed attempts.
- Workspaces are isolated. A test reads the list of endpoints from the application and checks
  each one with another user's token.

## Measured

How often a page with the answer is among the first results, on the 32 questions that have one
([ADR 11](docs/adr/0011-retrieval-settings.md)). All questions were used to choose the settings,
so these numbers are not a final result.

| Search | Recall@1 | Recall@5 | MRR@10 | Median ms (GPU) |
|---|---:|---:|---:|---:|
| by meaning (bge-m3) | 65.6 | 92.2 | 0.771 | 35 |
| by words (Postgres FTS, `ts_rank`) | 57.8 | 85.9 | 0.728 | 8 |
| hybrid | 68.8 | 96.9 | 0.806 | 40 |
| hybrid, reranked | 87.5 | 100.0 | 0.943 | 428 |


How often the answer cites a page with the answer, with a quote that is really in the source
("grounded"), on the same 32 questions, without the reranker
([ADR 16](docs/adr/0016-answer-settings.md), [all runs](experiments/results/answers.md)).
Grounded is not correctness, which needs a judge (next milestone).

| Local model (Ollama) | Prompt | Grounded | Unanswerable ones declined | Median s (6 GB GPU) |
|---|---|---:|---:|---:|
| Llama 3 8B | answer-v1 | 47 | 8 of 8 | 4.8 |
| Llama 3 8B | answer-v2 | 59 | 8 of 8 | 4.9 |
| Qwen2.5 7B | answer-v2 | 56 | 7 of 8 | 4.7 |

## Architecture

```mermaid
flowchart LR
    browser([Browser]) -->|session cookie| web[Web<br>Next.js]
    web -->|HTTP + JWT| api[API<br>FastAPI]
    api -->|documents, jobs| db[(PostgreSQL<br>source of truth)]
    api -->|original PDF| files[(File storage)]
    api -.->|job id| redis[(Redis<br>queue)]
    redis -.->|job id| worker[Worker<br>Celery]
    worker -->|claim job, save pages| db
    worker -->|read PDF| files
    worker -->|texts| inference[Inference<br>bge-m3]
    api -->|questions| inference
    beat[Beat] -.->|every 30 s:<br>recover stuck jobs| redis
```

A queue message only says "look at this job". The job itself is a PostgreSQL row that a worker
claims with a lease, so lost or repeated messages do no harm. Decisions and their trade-offs:

- [ADR 1: Modular monolith](docs/adr/0001-modular-monolith.md)
- [ADR 2: Jobs live in PostgreSQL, not in the queue](docs/adr/0002-jobs-in-postgresql.md)
- [ADR 3: pypdfium2 for PDF text](docs/adr/0003-pypdfium2.md)
- [ADR 4: Tesseract for scanned pages](docs/adr/0004-tesseract-ocr.md)
- [ADR 5: The browser talks only to the web server](docs/adr/0005-backend-for-frontend.md)
- [ADR 6: Docling as an optional second parser](docs/adr/0006-docling-optional.md)
- [ADR 7: Embeddings come from a separate service](docs/adr/0007-inference-service.md)
- [ADR 8: Hybrid search inside PostgreSQL](docs/adr/0008-hybrid-search.md)
- [ADR 9: The reranker is optional and runs on a GPU](docs/adr/0009-optional-reranker.md)
- [ADR 10: Datasets point to public PDFs and keep evidence as page and quote](docs/adr/0010-evaluation-datasets.md)
- [ADR 11: Retrieval settings chosen on the evaluation set](docs/adr/0011-retrieval-settings.md)
- [ADR 12: Two adapters for language models, tested with recorded responses](docs/adr/0012-llm-providers.md)
- [ADR 13: Answers quote their sources, and the server checks each quote](docs/adr/0013-checked-citations.md)
- [ADR 14: Chat answers stream as events, each question on its own](docs/adr/0014-chat-stream.md)
- [ADR 15: Multimodal mode gives a vision model the found pages as images](docs/adr/0015-pages-as-images.md)
- [ADR 16: Answer settings are chosen by measurement](docs/adr/0016-answer-settings.md)
- [ADR 17: Answers are checked with answer keys](docs/adr/0017-answer-correctness.md)

## Run it

Requires Docker.

```
docker compose up --build
```

The first start downloads the embedding model (2.3 GB). Until that is done, uploaded documents
wait. Watch it with `docker compose logs -f inference`.

- Web app: http://127.0.0.1:3000
- API docs: http://127.0.0.1:8000/docs
- Readiness: http://127.0.0.1:8000/api/v1/health/ready

Create a development account with a workspace. The command prints the email and
password for the web app, and a token for the API:

```
docker compose exec api python -m app.cli seed-dev
```

In the API docs, click **Authorize** and paste the token. Or use a terminal (Bash; in Windows
PowerShell the syntax for variables differs and the command is `curl.exe`):

```bash
API=http://127.0.0.1:8000/api/v1
AUTH="Authorization: Bearer <token>"

curl -H "$AUTH" -F "file=@report.pdf" $API/workspaces/<workspace>/documents
curl -H "$AUTH" $API/documents/<document id>          # status: uploaded, processing, ready, failed
curl -H "$AUTH" "$API/documents/<document id>/pages?from_page=1&limit=20"
curl -H "$AUTH" -H "Content-Type: application/json" $API/workspaces/<workspace>/search \
  -d '{"query": "How much does the cloud cost?", "limit": 5}'
```

| Endpoint (under `/api/v1`) | |
|---|---|
| `POST /auth/login` | Email and password for an access token |
| `POST /workspaces/{id}/documents` | Upload a PDF: `202`, or `200` if the workspace already has it |
| `GET /workspaces/{id}/documents` | List, newest first; filter by `status` |
| `POST /workspaces/{id}/search` | Parts of the documents that fit a question, with page numbers |
| `GET /documents/{id}` | Details with the latest job |
| `GET /documents/{id}/pages` | Page texts |
| `GET /documents/{id}/file` | Original PDF, with `Range` support |
| `POST /documents/{id}/process` | Process a failed document again, or one made with older settings |
| `DELETE /documents/{id}` | Delete the document and its file |
| `GET /jobs/{id}` | State, attempts and error of a job |
| `GET /models` | Language models of this installation, and whether they send text to another company |
| `POST /models/{id}/health` | Whether a model answers, without using tokens |
| `POST /workspaces/{id}/chat` | Answer a question with checked sources, streamed as Server-Sent Events; `mode: "pages"` also shows a vision model the pages |
| `GET /workspaces/{id}/conversations` | Your conversations, newest first |
| `GET /conversations/{id}` | A conversation with its questions and answers |
| `DELETE /conversations/{id}` | Delete a conversation |

Create an account with your own password (there is no public registration):

```
docker compose exec api python -m app.cli create-user you@example.com
```

Ask a question with a language model from `DOCGAUGE_LLM_MODELS` (see `.env.example`; Ollama on
the same machine works). The answer lists each source with its quote and whether it was found:

```
docker compose exec api python -m app.cli ask "How much does the cloud cost?" --email you@example.com
```

To use the Docling parser (an image of about 4 GB, and much slower processing):

```
docker compose -f docker-compose.yml -f docker-compose.docling.yml up --build
```

With an NVIDIA card, the models run about 35 times faster, and searches can use the reranker
(`"rerank": true`, or the checkbox on the search page). The image has about 10 GB, and the first
start downloads a second model of 2.3 GB:

```
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build
```

Both files can be combined: `-f docker-compose.yml -f docker-compose.docling.yml -f docker-compose.gpu.yml`.

## Develop

Requires Docker, [uv](https://docs.astral.sh/uv/) and Node.js 24. From the repository root, in PowerShell:

```powershell
Copy-Item .env.example .env
docker compose up -d --build postgres redis worker beat inference
cd backend
uv sync
uv run python -m app.cli seed-dev
uv run uvicorn app.main:app --reload
```

The web app, in a second terminal:

```powershell
cd frontend
npm ci
npm run dev       # http://localhost:3000
npm run generate  # after changing the API: updates the schema and the TypeScript types
```

If port 8000 is taken by the containerised API, stop it with `docker compose stop api`.

The worker runs only in Docker, because Celery does not support Windows. Rebuild it after code
changes: `docker compose up -d --build worker beat`.

Checks, from `backend/`:

```powershell
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run lint-imports
uv run pytest                       # needs postgres and redis running
uv run pytest -m "not integration"  # no services needed
```

From `inference/`: the same commands without `lint-imports`. To include the tests of the real model,
set `INFERENCE_URL` to `http://127.0.0.1:8100` first.

From `frontend/`: `npm run lint`, `npm test`, `npm run typecheck`, `npm run build`.

### End-to-end tests

They stop and kill containers, so they use a separate Compose project with its own data
(`docgauge-e2e`, API on port 18000, web app on 13000). From the repository root:

```powershell
$files = "-f", "docker-compose.yml", "-f", "docker-compose.e2e.yml"
docker compose @files up -d --build
cd backend
uv run pytest e2e
cd ../frontend
npx playwright install chromium   # once
npm run e2e
cd ..
docker compose @files down -v   # removes only the docgauge-e2e containers and data
```

## License

[Apache-2.0](LICENSE)

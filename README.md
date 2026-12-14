# DocGauge

Evidence-grounded document question answering and systematic AI model evaluation.

Most document QA demos answer a question and hope for the best. DocGauge is built to show *where*
an answer comes from and to *measure* how good it is, for different models and retrieval settings.

> **Status:** early development. The ingestion pipeline below works and is tested end to end.
> Search, question answering, evaluation and the UI are planned; see the
> [implementation plan](docs/IMPLEMENTATION_PLAN.md) (Turkish).

## What works today

- Upload PDFs (checked by content, size-limited, stored once per workspace even when uploaded
  twice at the same moment).
- Background extraction of page texts. Scanned pages are read with Tesseract OCR in Turkish and
  English; each page says whether its text is native or from OCR.
- Clear failures, with a specific error code for corrupted, encrypted or
  oversized documents.
- Processing survives a killed worker, a Redis outage and repeated messages. CI does all three to
  a running stack on every push.
- Sign-in with argon2 password hashes and a limit on failed attempts.
- Workspaces are isolated. A test reads the list of endpoints from the application and checks
  each one with another user's token.

## Architecture

```mermaid
flowchart LR
    client([Client]) -->|HTTP + JWT| api[API<br>FastAPI]
    api -->|documents, jobs| db[(PostgreSQL<br>source of truth)]
    api -->|original PDF| files[(File storage)]
    api -.->|job id| redis[(Redis<br>queue)]
    redis -.->|job id| worker[Worker<br>Celery]
    worker -->|claim job, save pages| db
    worker -->|read PDF| files
    beat[Beat] -.->|every 30 s:<br>recover stuck jobs| redis
```

A queue message only says "look at this job". The job itself is a PostgreSQL row that a worker
claims with a lease, so lost or repeated messages do no harm. Decisions and their trade-offs:

- [ADR 1: Modular monolith](docs/adr/0001-modular-monolith.md)
- [ADR 2: Jobs live in PostgreSQL, not in the queue](docs/adr/0002-jobs-in-postgresql.md)
- [ADR 3: pypdfium2 for PDF text](docs/adr/0003-pypdfium2.md)
- [ADR 4: Tesseract for scanned pages](docs/adr/0004-tesseract-ocr.md)

## Run it

Requires Docker.

```
docker compose up --build
```

- API docs: http://127.0.0.1:8000/docs
- Readiness: http://127.0.0.1:8000/api/v1/health/ready

Create a development account with a workspace. The command prints its password and a token:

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
```

| Endpoint (under `/api/v1`) | |
|---|---|
| `POST /auth/login` | Email and password for an access token |
| `POST /workspaces/{id}/documents` | Upload a PDF: `202`, or `200` if the workspace already has it |
| `GET /workspaces/{id}/documents` | List, newest first; filter by `status` |
| `GET /documents/{id}` | Details with the latest job |
| `GET /documents/{id}/pages` | Page texts |
| `GET /documents/{id}/file` | Original PDF, with `Range` support |
| `POST /documents/{id}/process` | Try a failed document again |
| `DELETE /documents/{id}` | Delete the document and its file |
| `GET /jobs/{id}` | State, attempts and error of a job |

Create an account with your own password (there is no public registration):

```
docker compose exec api python -m app.cli create-user you@example.com
```

## Develop

Requires Docker and [uv](https://docs.astral.sh/uv/). From the repository root, in PowerShell:

```powershell
Copy-Item .env.example .env
docker compose up -d --build postgres redis worker beat
cd backend
uv sync
uv run python -m app.cli seed-dev
uv run uvicorn app.main:app --reload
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

### End-to-end tests

They stop and kill containers, so they use a separate Compose project with its own data
(`docgauge-e2e`, API on port 18000). From the repository root:

```powershell
$files = "-f", "docker-compose.yml", "-f", "docker-compose.e2e.yml"
docker compose @files up -d --build
cd backend
uv run pytest e2e
cd ..
docker compose @files down -v   # removes only the docgauge-e2e containers and data
```

## License

[Apache-2.0](LICENSE)

# DocGauge

Evidence-grounded document question answering and systematic AI model evaluation.

> **Status:** early development. PDFs can be uploaded and are processed in the background into page texts; OCR, search and the UI are next.
> See the [implementation plan](docs/IMPLEMENTATION_PLAN.md) (Turkish) for the roadmap.

## Run it

Requires Docker.

```
docker compose up --build
```

- API docs: http://127.0.0.1:8000/docs
- Readiness: http://127.0.0.1:8000/api/v1/health/ready

Create a development user, workspace and access token:

```
docker compose exec api python -m app.cli seed-dev
```

In the API docs, click **Authorize**, paste the token, and call `GET /api/v1/me`. With the
workspace id, upload a PDF to `POST /api/v1/workspaces/{workspace_id}/documents` and follow it with
`GET /api/v1/documents/{document_id}`.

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

## License

[Apache-2.0](LICENSE)

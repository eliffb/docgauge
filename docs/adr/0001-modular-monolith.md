# ADR 1: Modular monolith

**Status:** accepted, December 2026

## Context

DocGauge ingests documents, answers questions and runs evaluations. One person develops it and it
runs on one machine. The parts share the same data: an evaluation needs documents, pages and
answers together.

## Decision

One codebase and one image. It runs as separate processes (API, worker, beat) that share a
database. Inside, business logic in `app/modules` does not import FastAPI or Celery. `import-linter`
checks this in CI.

## Alternatives

- **Microservices:** independent scaling and deployment, which nobody needs here. The price would
  be network calls, versioned contracts and no transactions across services.
- **One process without a worker:** simpler, but a large PDF would block requests, and a crash
  would lose work in progress.

## Consequences

- A change across modules is one commit, one test run and one transaction.
- API and worker can still be scaled separately, because they are separate processes.
- All processes get the same dependencies. Model inference (M2) would make the image several
  gigabytes larger, so it is planned as a separate container.

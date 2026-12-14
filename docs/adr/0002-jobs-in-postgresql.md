# ADR 2: Jobs live in PostgreSQL, not in the queue

**Status:** accepted, December 2026

## Context

Processing runs in the background through Celery and Redis. An upload has to write to both
PostgreSQL and Redis, and no transaction covers both. Workers can die at any point, and Redis may
lose a message or deliver it twice.

## Decision

Each job is a row in `processing_jobs`, created in the same transaction as the document. A queue
message contains only the job id and means "look at this job".

- A worker **claims** a job with one conditional `UPDATE`, so only one worker can win.
- The claim is a **lease** of 120 seconds, renewed while the worker makes progress.
- The attempt number is a **fencing token**: every later write names it, so a worker that lost its
  lease cannot overwrite newer results.
- Pages and job status are saved in one transaction.
- A **sweeper** runs every 30 seconds. It puts back jobs with an expired lease and sends messages
  that were never sent or seem lost.

## Alternatives

- **Trust Celery and Redis:** less code, but an upload during a Redis outage fails or is never
  processed, and the state of a job cannot be queried reliably.
- **PostgreSQL as the only queue (`SKIP LOCKED`):** one service less. A reasonable choice; Celery
  was kept for its process pool, time limits and scheduler.
- **Temporal or similar:** solves this and more, but is a large system to operate for one job type.

## Consequences

- Uploads succeed while Redis is down.
- Work can run more than once, so every step must be safe to repeat.
- Recovery is not immediate: up to 120 s of lease plus 30 s until the next sweep.
- `backend/e2e/test_pipeline.py` kills a worker, stops Redis and repeats messages to check this.

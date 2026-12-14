# ADR 7: Embeddings come from a separate service

**Status:** accepted, December 2026

## Context

Search by meaning needs an embedding model. The worker uses it for documents, the API for
questions. `bge-m3` (MIT licence, 1024 dimensions) handles Turkish and English in one vector
space, but it is a 2.3 GB download and needs PyTorch.

## Decision

A small FastAPI service in `/inference` holds the model. The API and the worker call it over HTTP.

- **The model is identified by name and commit.** The service returns that id with every answer and
  the client refuses any other. Vectors of two models look alike but cannot be compared.
- **The id is part of the configuration hash**, so a new model makes documents outdated instead of
  mixing vectors.
- **The model lives in a volume, not in the image.** It is downloaded once, on the first start.
- **Short interruptions are retried inside the job** (about 30 seconds), because starting the job
  again would repeat the OCR. Longer ones use the normal retries of the job.
- **A fake model** (`EMBEDDING_MODEL=fake`) keeps the end-to-end tests fast. A separate workflow
  tests the real one.

## Measured

Intel i7-11800H, 8 threads, 71 chunks of a real Turkish document:

| | |
|---|---|
| One chunk at a time | 46 s (0.6 s per chunk) |
| Batches of 8 | 70 s: on a CPU, padding costs more than batching saves |
| One question, idle | 0.2 s |
| One question while a document is processed | up to 2.3 s, with 4 chunks per request |

## Alternatives

- **PyTorch in the API and the worker:** no extra service, but two large images and the model in
  memory once per process.
- **A hosted embedding API:** fast and no model to run, but every document would leave the machine.
- **int8 quantisation:** 2.4 times faster, but the vectors change (similarity to the originals down
  to 0.93). Worth testing once the evaluation set can show what that does to search.

## Consequences

- Processing on a CPU is slow: about 13 minutes for a document of 1300 chunks (500 pages). A GPU
  build is the obvious next step if that becomes a problem.
- The service has no authentication and must not be reachable from outside.

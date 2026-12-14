# ADR 6: Docling as an optional second parser

**Status:** accepted, December 2026

## Context

PDFium returns the cells of a table as loose lines, so it is no longer clear which number belongs
to which row. Docling finds tables, headings and reading order with machine learning models and
returns Markdown. It needs PyTorch and about 2 GB of memory per process.

## Decision

Both parsers implement the same interface, and `DOCGAUGE_PARSER` selects one. PDFium stays the
default. Docling is an optional dependency in its own worker image, with its models included.

- It converts one page at a time, so that page numbers are certain and the job lease can be renewed.
- PDFium still checks the file first and decides which pages need OCR.
- A page that Docling cannot read is read with PDFium instead of failing the document.
- The parser is part of the configuration hash. Documents made with another parser are shown as
  outdated and can be processed again.

## Alternatives

- **Docling only:** one path, but every installation would need the large image.
- **Docling as a separate HTTP service:** keeps the worker small, but adds a service with its own
  failures. Worth another look when the `inference` container arrives in M2.

## Consequences

- The worker image grows from about 0.6 GB to 4.2 GB.
- A table that continues on the next page becomes two tables.
- Whether the better structure leads to better answers is not known yet. Experiment E2 in M4
  measures it.

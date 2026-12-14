# ADR 3: pypdfium2 for PDF text

**Status:** accepted, December 2026

## Context

Every later step depends on correct page texts with correct page numbers. The project is published
under Apache-2.0. Uploaded files are untrusted.

## Decision

Use pypdfium2, the Python binding of PDFium, the PDF engine of Chrome. It sits behind the
`DocumentParser` interface.

## Alternatives

- **PyMuPDF:** fast and rich in features, but AGPL or commercial. AGPL obligations do not fit an
  Apache-2.0 project that others should be able to reuse freely.
- **pypdf:** pure Python and permissively licensed. Usually slower, which matters for documents of
  up to 500 pages.
- **Docling:** understands headings and tables, but loads machine learning models. Planned as a
  second parser behind the same interface, not as a replacement.

## Consequences

- Permissive licence (BSD-3-Clause / Apache-2.0), and the engine is maintained against hostile files.
- PDFium is native code: a crash takes the process down instead of raising an exception. It
  therefore runs only in the worker, where ADR 2 handles the loss.
- It returns plain text without structure, and nothing for scanned pages. Those go
  through OCR ([ADR 4](0004-tesseract-ocr.md)).

# ADR 4: Tesseract for scanned pages

**Status:** accepted, December 2026

## Context

Scanned pages contain only an image. The main languages are Turkish and English. Processing must
work on a CPU and without sending documents to another company.

## Decision

Tesseract 5 with the `tur+eng` language data, installed in the backend image and started as a
separate process per page. A page goes through OCR when it has no text, or when it has fewer than
20 characters and contains an image. Text from OCR is marked as such on the page.

## Alternatives

- **Deep learning OCR (EasyOCR, PaddleOCR, Surya):** often better on photos and difficult layouts,
  but adds a machine learning runtime to the worker and is slow without a GPU.
- **Cloud OCR:** high quality, but costs money per page and sends documents to a third party.
- **OCR for every page:** one simple path, but slower and less exact than text that is already in
  the file.

## Consequences

- The image grows from 566 MB to 719 MB.
- A dense, clean A4 page took about 1.8 s on the development machine, so the task time limit is one
  hour. A page that needs more than 60 s stays empty and is logged.
- Only clean, generated scans are tested so far. Quality on real scans (tilted, noisy, with tables)
  is not measured yet.
- Changing the OCR settings changes the configuration hash.

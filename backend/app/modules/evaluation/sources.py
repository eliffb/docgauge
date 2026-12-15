"""Downloads the PDFs of a dataset and reads their pages like the worker does."""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import httpx2

from app.modules.documents.parsers.base import DocumentParser
from app.modules.evaluation.dataset import SourceDocument

MAX_BYTES = 100 * 1024 * 1024
TIMEOUT_SECONDS = 60
# Some servers refuse clients without a name. No contact details: see the project's privacy rules.
USER_AGENT = "DocGauge-dataset-download/1"


class SourceError(Exception):
    pass


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def pdf_path(cache: Path, document: SourceDocument) -> Path:
    return cache / f"{document.id}.pdf"


def download(
    document: SourceDocument, cache: Path, *, transport: httpx2.BaseTransport | None = None
) -> Path:
    """Returns the PDF, downloaded only if it is not there yet. Refuses a changed file."""
    target = pdf_path(cache, document)
    if target.exists() and sha256_of(target) == document.sha256:
        return target
    cache.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    digest, size = hashlib.sha256(), 0
    headers = {"User-Agent": USER_AGENT}
    try:
        with (
            httpx2.Client(
                timeout=TIMEOUT_SECONDS, follow_redirects=True, transport=transport
            ) as client,
            client.stream("GET", document.url, headers=headers) as response,
        ):
            response.raise_for_status()
            with partial.open("wb") as file:
                for block in response.iter_bytes():
                    size += len(block)
                    if size > MAX_BYTES:
                        raise SourceError(f"{document.id}: larger than {MAX_BYTES} bytes")
                    digest.update(block)
                    file.write(block)
    except httpx2.HTTPError as exc:
        partial.unlink(missing_ok=True)
        raise SourceError(f"{document.id}: download failed: {exc}") from exc
    except SourceError:
        partial.unlink(missing_ok=True)
        raise
    if digest.hexdigest() != document.sha256:
        partial.unlink()
        # The questions were written for the old file. Its pages may have moved.
        raise SourceError(
            f"{document.id}: the file at the source has changed (sha256 {digest.hexdigest()}). "
            "Check the questions against the new file before updating the checksum."
        )
    partial.replace(target)
    return target


def read_pages(
    document: SourceDocument,
    cache: Path,
    parser: DocumentParser,
    parser_key: str,
    *,
    on_page: Callable[[int], None] = lambda _: None,
) -> list[str]:
    """The text of each page as the worker would store it. OCR is slow, so it is cached."""
    stored = cache / f"{document.id}.{document.sha256[:12]}.{parser_key[:12]}.pages.json"
    if stored.exists():
        pages: list[str] = json.loads(stored.read_text(encoding="utf-8"))
        return pages
    pages = []
    for page in parser.parse(pdf_path(cache, document)):
        pages.append(page.text)
        on_page(page.page_number)
    stored.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
    return pages

import hashlib
import json
from typing import Any

from app.config import get_settings
from app.modules.documents import chunker
from app.modules.documents.parsers.docling import DoclingParser
from app.modules.documents.parsers.ocr import TesseractOcr
from app.modules.documents.parsers.pdfium import OCR_BELOW_CHARS, OCR_DPI, PdfiumParser


def pipeline_config() -> dict[str, Any]:
    """Everything that decides which pages and chunks a document gets."""
    parser = DoclingParser if get_settings().parser == "docling" else PdfiumParser
    return {
        "parser": {"name": parser.name, "version": parser.version},
        "ocr": {
            "name": TesseractOcr.name,
            "version": TesseractOcr.version,
            "languages": TesseractOcr.languages,
            "dpi": OCR_DPI,
            "below_chars": OCR_BELOW_CHARS,
        },
        "chunker": {
            "name": chunker.NAME,
            "version": chunker.VERSION,
            "max_chars": chunker.MAX_CHARS,
            "min_chars": chunker.MIN_CHARS,
            "overlap_chars": chunker.OVERLAP_CHARS,
        },
    }


def hash_config(config: dict[str, Any]) -> str:
    canonical = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def config_hash() -> str:
    """Identifies how documents are processed. Same document + same hash = same result."""
    return hash_config(pipeline_config())

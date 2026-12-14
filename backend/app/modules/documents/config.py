import hashlib
import json

from app.config import get_settings
from app.modules.documents.parsers.docling import DoclingParser
from app.modules.documents.parsers.ocr import TesseractOcr
from app.modules.documents.parsers.pdfium import OCR_BELOW_CHARS, OCR_DPI, PdfiumParser


def config_hash() -> str:
    """Identifies how documents are processed. Same document + same hash = same result."""
    parser = DoclingParser if get_settings().parser == "docling" else PdfiumParser
    config = {
        "parser": {"name": parser.name, "version": parser.version},
        "ocr": {
            "name": TesseractOcr.name,
            "version": TesseractOcr.version,
            "languages": TesseractOcr.languages,
            "dpi": OCR_DPI,
            "below_chars": OCR_BELOW_CHARS,
        },
    }
    canonical = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()

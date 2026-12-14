import hashlib
import json

from app.modules.documents.parsers.pdfium import PdfiumParser


def config_hash() -> str:
    """Identifies how documents are processed. Same document + same hash = same result."""
    config = {"parser": {"name": PdfiumParser.name, "version": PdfiumParser.version}}
    canonical = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()

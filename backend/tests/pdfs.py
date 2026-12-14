"""Small PDFs built in memory, so no binary files are needed in the repository."""

from io import BytesIO
from pathlib import Path

import reportlab
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

_FONT = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"


def text_pdf(*pages: str, password: str | None = None) -> bytes:
    """One page per argument. An empty string gives a blank page."""
    pdfmetrics.registerFont(TTFont("Vera", str(_FONT)))
    buffer = BytesIO()
    canvas = Canvas(buffer, encrypt=password)
    for text in pages:
        canvas.setFont("Vera", 12)
        for number, line in enumerate(text.splitlines()):
            canvas.drawString(72, 720 - 20 * number, line)
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def scanned_pdf() -> bytes:
    """A page that is only an image, as a scanner produces it."""
    buffer = BytesIO()
    canvas = Canvas(buffer)
    canvas.drawImage(ImageReader(Image.new("RGB", (200, 200), "gray")), 72, 400)
    canvas.showPage()
    canvas.save()
    return buffer.getvalue()


CORRUPTED_PDF = b"%PDF-1.7\nthis is not really a PDF\n%%EOF"

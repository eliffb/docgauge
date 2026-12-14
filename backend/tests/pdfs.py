"""Small PDFs built in memory, so no binary files are needed in the repository."""

from io import BytesIO
from pathlib import Path

import reportlab
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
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


def scanned_pdf(text: str = "", *, stamp: str = "") -> bytes:
    """An A4 page that is only an image, as a scanner produces it. The stamp is real text."""
    image = Image.new("L", (1240, 1754), 235)  # 150 DPI, slightly gray paper
    ImageDraw.Draw(image).multiline_text(
        (150, 150), text, font=ImageFont.truetype(str(_FONT), 28), fill=40, spacing=16
    )
    buffer = BytesIO()
    canvas = Canvas(buffer, pagesize=A4)
    canvas.drawImage(ImageReader(image), 0, 0, *A4)
    canvas.drawString(500, 30, stamp)
    canvas.showPage()
    canvas.save()
    return buffer.getvalue()


CORRUPTED_PDF = b"%PDF-1.7\nthis is not really a PDF\n%%EOF"

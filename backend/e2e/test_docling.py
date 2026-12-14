"""Needs the stack with docker-compose.docling.yml. Skipped otherwise."""

from io import BytesIO
from uuid import uuid4

import pytest
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

from e2e.conftest import Api, compose
from tests.pdfs import text_pdf

ROWS = [["Şube", "2025", "2026"], ["İstanbul", "1.200", "1.344"], ["Ankara", "800", "816"]]


def report() -> bytes:
    text_pdf("")  # registers the font
    body = ParagraphStyle("body", fontName="Vera", fontSize=10, leading=14)
    heading = ParagraphStyle("heading", parent=body, fontSize=18, leading=24)
    grid = [("FONTNAME", (0, 0), (-1, -1), "Vera"), ("GRID", (0, 0), (-1, -1), 1, colors.black)]
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4).build(
        [
            Paragraph("Gelir Raporu", heading),
            Paragraph("Aşağıdaki tablo şube gelirlerini bin TL olarak gösterir. " * 4, body),
            Spacer(1, 12),
            Table(ROWS, style=grid),
            Spacer(1, 12),
            Paragraph(f"Büyüme İstanbul şubesinden geldi. {uuid4()}", body),
        ]
    )
    return buffer.getvalue()


def test_table_and_heading_become_markdown(api: Api) -> None:
    if "DOCGAUGE_PARSER=docling" not in compose("exec", "-T", "api", "env"):
        pytest.skip("the stack runs without Docling")

    document = api.upload(report())
    api.wait_for_status(document["id"], "ready", seconds=180)

    (page,) = api.pages(document["id"])
    lines = page["extracted_text"].splitlines()
    assert "## Gelir Raporu" in lines
    cells = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines if "|" in line]
    assert [row for row in cells if not row[0].startswith("-")] == ROWS
    assert (page["extraction_method"], page["format"]) == ("native", "markdown")

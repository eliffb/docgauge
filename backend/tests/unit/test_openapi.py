from pathlib import Path

from fastapi import FastAPI

from app.cli import openapi_text

SCHEMA = Path(__file__).parents[3] / "frontend" / "openapi.json"


def test_web_app_uses_the_current_schema(app: FastAPI) -> None:
    assert SCHEMA.read_text(encoding="utf-8") == openapi_text(app), (
        "The API changed. Run `npm run generate` in frontend/ and commit the result."
    )

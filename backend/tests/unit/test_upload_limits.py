from collections.abc import Iterator
from typing import Annotated

import pytest
from fastapi import FastAPI, File
from fastapi.testclient import TestClient

from app.api.errors import register_error_handlers
from app.api.middleware import BodySizeLimitMiddleware
from app.modules.documents.service import clean_filename


@pytest.fixture
def limited() -> TestClient:
    app = FastAPI()
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=1000)
    register_error_handlers(app)

    @app.post("/")
    def _upload(file: Annotated[bytes, File()]) -> int:
        return len(file)

    return TestClient(app)


def test_declared_size_is_limited(limited: TestClient) -> None:
    assert limited.post("/", files={"file": b"x" * 100}).json() == 100

    response = limited.post("/", files={"file": b"x" * 2000})
    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"


def test_size_is_limited_without_content_length(limited: TestClient) -> None:

    def body() -> Iterator[bytes]:

        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="f"\r\n\r\n'
        for _ in range(50):
            yield b"x" * 100
        yield b"\r\n--b--\r\n"

    response = limited.post(
        "/", content=body(), headers={"Content-Type": "multipart/form-data; boundary=b"}
    )

    assert response.status_code == 413


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("rapor.pdf", "rapor.pdf"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\özet.pdf", "özet.pdf"),
        ("a\x00b\n.pdf", "ab.pdf"),
        (None, "document.pdf"),
        ("  ", "document.pdf"),
    ],
)
def test_clean_filename(raw: str | None, expected: str) -> None:
    assert clean_filename(raw) == expected

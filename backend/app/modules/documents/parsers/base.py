from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class ParsedPage:
    page_number: int
    text: str

    @property
    def is_empty(self) -> bool:
        """No extractable text: a blank page, or a scan that needs OCR."""
        return not self.text.strip()


class ParseError(Exception):
    """The document itself is the problem, so trying again cannot help."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class DocumentParser(Protocol):
    name: str
    version: str  # raise it whenever the output changes for the same input

    def parse(self, path: Path) -> Iterator[ParsedPage]: ...

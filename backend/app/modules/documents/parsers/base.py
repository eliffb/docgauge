from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class ParsedPage:
    page_number: int
    text: str
    from_ocr: bool = False
    layout: dict[str, Any] = field(default_factory=dict)  # JSON; what the parser knows beyond text

    @property
    def extraction_method(self) -> Literal["native", "ocr", "none"]:
        """ "none" means that no text was found, for example on a blank page."""
        if not self.text.strip():
            return "none"
        return "ocr" if self.from_ocr else "native"


class ParseError(Exception):
    """The document itself is the problem, so trying again cannot help."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class DocumentParser(Protocol):
    name: str
    version: str  # raise it whenever the output changes for the same input

    def count_pages(self, path: Path) -> int:
        """Raises ParseError if the document cannot be processed at all."""
        ...

    def parse(self, path: Path) -> Iterator[ParsedPage]: ...

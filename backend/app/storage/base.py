from contextlib import AbstractContextManager
from pathlib import Path
from typing import BinaryIO, Protocol


class Storage(Protocol):
    """Where original files live. Keys use forward slashes: "workspace/document/original.pdf"."""

    def put(self, key: str, source: BinaryIO) -> None:
        """Store the whole stream. A reader never sees a half-written file."""

    def delete(self, key: str) -> None:
        """Remove the file. Removing a missing file is not an error."""

    def local_path(self, key: str) -> AbstractContextManager[Path]:
        """A readable local file, for libraries that need a path."""
        ...

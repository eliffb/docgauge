from io import BytesIO
from pathlib import Path

import pytest

from app.storage.filesystem import FilesystemStorage


def files(root: Path) -> list[str]:
    return [path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()]


def test_put_read_delete(tmp_path: Path) -> None:
    storage = FilesystemStorage(tmp_path)
    storage.put("workspace/doc/original.pdf", BytesIO(b"content"))

    with storage.local_path("workspace/doc/original.pdf") as path:
        assert path.read_bytes() == b"content"

    storage.delete("workspace/doc/original.pdf")
    storage.delete("workspace/doc/original.pdf")  # deleting twice is fine
    assert not (tmp_path / "workspace/doc").exists()


def test_failed_write_leaves_nothing_behind(tmp_path: Path) -> None:
    class BrokenStream(BytesIO):
        def read(self, size: int | None = -1, /) -> bytes:
            raise OSError("connection lost")

    with pytest.raises(OSError, match="connection lost"):
        FilesystemStorage(tmp_path).put("w/d/original.pdf", BrokenStream())

    assert files(tmp_path) == []


@pytest.mark.parametrize("key", ["../outside.pdf", "a/../../outside.pdf", "/etc/passwd", ""])
def test_keys_cannot_leave_the_storage_directory(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError, match="outside"):
        FilesystemStorage(tmp_path).put(key, BytesIO(b"x"))

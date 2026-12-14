from functools import lru_cache

from app.config import get_settings
from app.storage.base import Storage
from app.storage.filesystem import FilesystemStorage

__all__ = ["Storage", "get_storage"]


@lru_cache
def get_storage() -> Storage:
    return FilesystemStorage(get_settings().storage_dir)

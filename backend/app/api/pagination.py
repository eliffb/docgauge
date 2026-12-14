import base64
from datetime import datetime
from uuid import UUID

from app.core.exceptions import InvalidCursorError


def encode_cursor(created_at: datetime, row_id: UUID) -> str:
    return base64.urlsafe_b64encode(f"{created_at.isoformat()}|{row_id}".encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        created_at, row_id = base64.urlsafe_b64decode(cursor).decode().split("|")
        position = datetime.fromisoformat(created_at), UUID(row_id)
    except ValueError as exc:  # also covers bad base64 and bad UTF-8
        raise InvalidCursorError from exc
    if position[0].tzinfo is None:
        raise InvalidCursorError
    return position

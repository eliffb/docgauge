from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

ALGORITHM = "HS256"


class InvalidTokenError(Exception):
    """The token is malformed, expired, or not signed by us."""


def create_access_token(user_id: UUID, *, secret: str, ttl: timedelta) -> str:
    now = datetime.now(UTC)
    return jwt.encode({"sub": str(user_id), "iat": now, "exp": now + ttl}, secret, ALGORITHM)


def decode_access_token(token: str, *, secret: str) -> UUID:
    try:
        # The algorithm is fixed here. Trusting the token's own "alg" header would let
        # a caller choose how their token is checked.
        claims = jwt.decode(
            token, secret, algorithms=[ALGORITHM], options={"require": ["sub", "exp"]}
        )
        return UUID(claims["sub"])
    except (jwt.PyJWTError, ValueError) as exc:
        raise InvalidTokenError from exc

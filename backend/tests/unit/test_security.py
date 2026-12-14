from datetime import timedelta
from uuid import uuid4

import jwt
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.core.security import InvalidTokenError, create_access_token, decode_access_token

SECRET = "a-test-secret-with-enough-characters"
OTHER_SECRET = "another-secret-with-enough-characters"


def test_token_round_trip() -> None:
    user_id = uuid4()
    token = create_access_token(user_id, secret=SECRET, ttl=timedelta(minutes=1))

    assert decode_access_token(token, secret=SECRET) == user_id


@pytest.mark.parametrize(
    "token",
    [
        "not-a-token",
        create_access_token(uuid4(), secret=SECRET, ttl=timedelta(seconds=-1)),
        create_access_token(uuid4(), secret=OTHER_SECRET, ttl=timedelta(minutes=1)),
        jwt.encode({"sub": str(uuid4()), "exp": 9999999999}, None, algorithm="none"),
        jwt.encode({"sub": str(uuid4())}, SECRET, algorithm="HS256"),
        jwt.encode({"sub": "not-a-uuid", "exp": 9999999999}, SECRET, algorithm="HS256"),
    ],
    ids=["garbage", "expired", "wrong-secret", "alg-none", "no-expiry", "bad-subject"],
)
def test_invalid_tokens_are_rejected(token: str) -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, secret=SECRET)


def test_production_rejects_the_public_development_secret() -> None:
    with pytest.raises(ValidationError, match="public development value"):
        Settings.model_validate(
            {
                "environment": "production",
                "database_url": "postgresql+psycopg://u:p@localhost/db",
                "redis_url": "redis://localhost",
                "jwt_secret": "dev-only-secret-change-me-in-any-real-deployment",
            }
        )

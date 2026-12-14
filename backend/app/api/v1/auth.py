from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, SecretStr

from app.api.deps import DbSession, get_client_address
from app.config import get_settings
from app.core.redis import get_redis
from app.core.security import create_access_token
from app.modules.auth.passwords import MAX_LENGTH
from app.modules.auth.service import EMAIL_PATTERN, AuthService
from app.modules.auth.throttle import LoginThrottle

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=f"^{EMAIL_PATTERN.pattern}$")
    password: SecretStr = Field(min_length=1, max_length=MAX_LENGTH)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int


def get_login_throttle() -> LoginThrottle:
    return LoginThrottle(get_redis())


@router.post("/login")
def login(
    body: LoginRequest,
    address: Annotated[str, Depends(get_client_address)],
    db: DbSession,
    throttle: Annotated[LoginThrottle, Depends(get_login_throttle)],
) -> TokenResponse:
    """Exchange email and password for an access token. 429 after too many failures."""
    user = AuthService(session=db, throttle=throttle).login(
        email=body.email,
        password=body.password.get_secret_value(),
        address=address,
    )
    settings = get_settings()
    ttl = timedelta(minutes=settings.access_token_minutes)
    token = create_access_token(user.id, secret=settings.jwt_secret.get_secret_value(), ttl=ttl)
    return TokenResponse(access_token=token, expires_in=int(ttl.total_seconds()))

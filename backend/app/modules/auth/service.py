import re

import structlog
from sqlalchemy.orm import Session

from app.core.exceptions import InvalidCredentialsError
from app.db.models import User
from app.db.repositories.users import UserRepository
from app.modules.auth.passwords import hash_password, needs_rehash, verify_password
from app.modules.auth.throttle import LoginThrottle

log = structlog.get_logger()

# ASCII only: letter case of other characters is not the same in Python and PostgreSQL.
EMAIL_PATTERN = re.compile(r"[!-?A-~]+@[!-?A-~]+")


class AuthService:
    def __init__(self, *, session: Session, throttle: LoginThrottle) -> None:
        self._session = session
        self._throttle = throttle
        self._users = UserRepository(session)

    def login(self, *, email: str, password: str, address: str) -> User:
        """One error for a wrong password and an unknown account, so accounts stay secret."""
        self._throttle.start_attempt(email, address)
        user = self._users.find_by_email(email)
        correct = verify_password(password, user.password_hash if user else None)
        if user is None or user.password_hash is None or not correct:
            log.info("login_failed", user_id=str(user.id) if user else None)
            raise InvalidCredentialsError

        self._throttle.succeeded(email, address)
        if needs_rehash(user.password_hash):  # only now do we know the password
            user.password_hash = hash_password(password)
            self._session.commit()
        log.info("login_succeeded", user_id=str(user.id))
        return user

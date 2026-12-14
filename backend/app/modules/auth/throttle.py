import hashlib

import structlog
from redis import Redis, RedisError

from app.core.exceptions import TooManyLoginsError

log = structlog.get_logger()

WINDOW_SECONDS = 15 * 60
MAX_PER_ACCOUNT = 10  # somebody is guessing the password of one account
MAX_PER_ADDRESS = 100  # somebody is trying one password on many accounts


class LoginThrottle:
    """Limits failed logins in a fixed time window."""

    def __init__(self, redis: Redis, *, prefix: str = "login") -> None:
        self._redis = redis
        self._prefix = prefix

    def _keys(self, email: str, address: str) -> tuple[str, str]:
        # Hashed, so that Redis does not hold a list of email addresses.
        account = hashlib.sha256(email.lower().encode()).hexdigest()
        return f"{self._prefix}:account:{account}", f"{self._prefix}:address:{address}"

    def start_attempt(self, email: str, address: str) -> None:
        """Count the attempt before the password is checked.

        Counting only after a failure would let many parallel requests pass the check together.
        """
        try:
            for key, limit in zip(
                self._keys(email, address), (MAX_PER_ACCOUNT, MAX_PER_ADDRESS), strict=True
            ):
                pipeline = self._redis.pipeline(transaction=True)
                pipeline.incr(key)
                pipeline.expire(key, WINDOW_SECONDS, nx=True)  # the window starts only once
                pipeline.ttl(key)
                attempts, _, remaining = pipeline.execute()
                if attempts > limit:
                    log.warning("login_throttled", scope=key.split(":")[-2])
                    raise TooManyLoginsError(retry_after=max(remaining, 1))
        except RedisError as exc:
            # A Redis outage should not lock everyone out. Guessing is still slowed by argon2.
            log.error("login_throttle_unavailable", error_type=type(exc).__name__)

    def succeeded(self, email: str, address: str) -> None:
        """Forget the failures of this account and do not count this attempt."""
        account_key, address_key = self._keys(email, address)
        try:
            pipeline = self._redis.pipeline(transaction=True)
            pipeline.delete(account_key)
            pipeline.decr(address_key)
            pipeline.expire(address_key, WINDOW_SECONDS, nx=True)
            pipeline.execute()
        except RedisError as exc:
            log.error("login_throttle_unavailable", error_type=type(exc).__name__)

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

# A minimum configuration recommended by OWASP. The library default needs 64 MB per login,
# which many simultaneous logins could use to exhaust the memory of the API.
_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)

MIN_LENGTH = 12
MAX_LENGTH = 128

# Checked when an account does not exist, so that the answer takes equally long.
_DUMMY_HASH = _hasher.hash("no account has this password")


def hash_password(password: str) -> str:
    """The result contains the algorithm, its settings and a random salt."""
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """None (no such account, or no password set) is never correct, but costs the same time."""
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return password_hash is not None


def needs_rehash(password_hash: str) -> bool:
    """The hash was made with older settings than the current ones."""
    return _hasher.check_needs_rehash(password_hash)

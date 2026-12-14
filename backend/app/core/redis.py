from functools import lru_cache

from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from app.config import get_settings


def connect(url: str) -> Redis:
    """For use inside a request: when Redis is down, find out quickly.

    By default the client tries ten more times, which takes many seconds.
    """
    return Redis.from_url(
        url, socket_connect_timeout=1, socket_timeout=1, retry=Retry(NoBackoff(), 0)
    )


@lru_cache
def get_redis() -> Redis:
    return connect(str(get_settings().redis_url))

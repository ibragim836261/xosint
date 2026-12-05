from redis import Redis
from rq import Queue

from app.config import get_settings


def redis_connection() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=False)


def search_queue() -> Queue:
    return Queue("openscope", connection=redis_connection(), default_timeout=300)


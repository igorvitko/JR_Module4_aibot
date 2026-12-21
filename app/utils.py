import hashlib
import logging
import os
from functools import lru_cache
from logging.handlers import RotatingFileHandler

from app.config import settings

LOG_FILE = settings.LOG_FILE


def setup_logging() -> None:
    """Логування в консоль і у файл logs/app.log."""
    os.makedirs(os.path.dirname(LOG_FILE) or ".", exist_ok=True)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")

    root = logging.getLogger()
    root.setLevel(settings.LOG_LEVEL)
    if root.handlers:
        return

    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)

    file_handler = RotatingFileHandler(
        LOG_FILE, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)


def make_hash(*parts: str) -> str:
    """Стабільний хеш для id новини та дедуплікації."""
    raw = "|".join((p or "").strip().lower() for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@lru_cache
def get_redis():
    """Спільний Redis-клієнт (рядки замість bytes)."""
    import redis

    return redis.Redis.from_url(
        settings.REDIS_URL, decode_responses=True, socket_connect_timeout=3
    )

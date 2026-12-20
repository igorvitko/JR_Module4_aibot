"""Celery-таски. Усі «важкі» операції (парсинг, далі — генерація і публікація) живуть тут."""
import logging

from celery_worker import celery_app
from app.models import SessionLocal
from app.news_parser.sites import parse_all_sites
from app.ai.generator import generate_pending
from app.news_filter import run_filter
from app.telegram.publisher import publish_pending
from app.news_parser.telegram import parse_all_telegram
from app.utils import get_redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
RETRY_BASE_DELAY = 60  # секунд; далі 60, 120, 240


def _all_failed(stats: dict) -> bool:
    """True, якщо були джерела, і жодне не спрацювало (схоже на збій мережі/сервісу)."""
    return stats["sources"] > 0 and len(stats["errors"]) >= stats["sources"] and stats["found"] == 0


def _run_parser(task, parser, label: str) -> dict:
    with SessionLocal() as db:
        stats = parser(db)
    logger.info("%s: %s", label, stats)

    if _all_failed(stats):
        delay = RETRY_BASE_DELAY * 2 ** task.request.retries
        logger.warning("%s: усі джерела з помилкою, повтор через %d с", label, delay)
        raise task.retry(
            exc=RuntimeError(f"{label}: усі джерела недоступні"),
            countdown=delay,
            max_retries=MAX_RETRIES,
        )
    return stats


@celery_app.task(bind=True, name="app.tasks.parse_sites")
def parse_sites(self) -> dict:
    """Збір новин із сайтів."""
    return _run_parser(self, parse_all_sites, "Парсинг сайтів")


@celery_app.task(bind=True, name="app.tasks.parse_telegram")
def parse_telegram(self) -> dict:
    """Збір новин із Telegram-каналів."""
    return _run_parser(self, parse_all_telegram, "Парсинг Telegram")


@celery_app.task(bind=True, name="app.tasks.filter_news")
def filter_news(self) -> dict:
    """Фільтрація нових новин; що пройшло — стає постом зі статусом new."""
    try:
        with SessionLocal() as db:
            stats = run_filter(db, get_redis())
    except RedisError as exc:
        raise self.retry(exc=exc, countdown=RETRY_BASE_DELAY, max_retries=MAX_RETRIES)
    logger.info("Фільтрація: %s", stats)
    return stats


@celery_app.task(bind=True, name="app.tasks.generate_posts")
def generate_posts(self) -> dict:
    """AI-генерація текстів для постів зі статусом new."""
    with SessionLocal() as db:
        stats = generate_pending(db)
    logger.info("Генерація: %s", stats)
    if stats["retryable"]:
        delay = RETRY_BASE_DELAY * 2 ** self.request.retries
        raise self.retry(exc=RuntimeError(stats["error"]), countdown=delay, max_retries=MAX_RETRIES)
    return stats


@celery_app.task(bind=True, name="app.tasks.publish_posts")
def publish_posts(self) -> dict:
    """Публікація згенерованих постів у Telegram-канал."""
    with SessionLocal() as db:
        stats = publish_pending(db)
    logger.info("Публікація: %s", stats)
    if stats["retryable"]:
        delay = max(int(stats["retry_after"]), RETRY_BASE_DELAY)
        raise self.retry(exc=RuntimeError(stats["error"]), countdown=delay, max_retries=MAX_RETRIES)
    return stats

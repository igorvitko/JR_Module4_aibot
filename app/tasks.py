"""Celery-таски та ланцюжок (pipeline): парсинг -> фільтр -> генерація -> публікація.

Кожен крок — окрема таска. У ланцюжку кроки викликаються з retry=False: збій одного
кроку не блокує наступні, а недороблене підхопить наступний запуск за розкладом.
Окремо (вручну, `celery call`) таски повторюють спроби самі.
"""
import logging

from celery import chain
from redis.exceptions import RedisError

from celery_worker import celery_app
from app.ai.generator import generate_pending
from app.config import settings
from app.models import SessionLocal
from app.news_filter import run_filter
from app.news_parser.sites import parse_all_sites
from app.news_parser.telegram import parse_all_telegram
from app.telegram.publisher import publish_pending
from app.utils import get_redis

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
RETRY_BASE_DELAY = 60  # секунд; далі 60, 120, 240

PIPELINE_LOCK_KEY = "aibot:pipeline:lock"
PIPELINE_LOCK_TTL = 1500  # 25 хв: запас на випадок обриву ланцюжка (менше стандартних 30 хв)


def _all_failed(stats: dict) -> bool:
    """True, якщо були джерела, і жодне не спрацювало (схоже на збій мережі/сервісу)."""
    return stats["sources"] > 0 and len(stats["errors"]) >= stats["sources"] and stats["found"] == 0


def _run_parser(task, parser, label: str, retry: bool) -> dict:
    with SessionLocal() as db:
        stats = parser(db)
    logger.info("%s: %s", label, stats)

    if _all_failed(stats):
        if not retry:
            logger.warning("%s: усі джерела з помилкою (повтор — у наступному запуску)", label)
            return stats
        delay = RETRY_BASE_DELAY * 2 ** task.request.retries
        logger.warning("%s: усі джерела з помилкою, повтор через %d с", label, delay)
        raise task.retry(
            exc=RuntimeError(f"{label}: усі джерела недоступні"),
            countdown=delay,
            max_retries=MAX_RETRIES,
        )
    return stats


@celery_app.task(bind=True, name="app.tasks.parse_sites")
def parse_sites(self, retry: bool = True) -> dict:
    """Збір новин із сайтів."""
    return _run_parser(self, parse_all_sites, "Парсинг сайтів", retry)


@celery_app.task(bind=True, name="app.tasks.parse_telegram")
def parse_telegram(self, retry: bool = True) -> dict:
    """Збір новин із Telegram-каналів."""
    return _run_parser(self, parse_all_telegram, "Парсинг Telegram", retry)


@celery_app.task(bind=True, name="app.tasks.filter_news")
def filter_news(self, retry: bool = True) -> dict:
    """Фільтрація нових новин; що пройшло — стає постом зі статусом new."""
    try:
        with SessionLocal() as db:
            stats = run_filter(db, get_redis())
    except RedisError as exc:
        if retry:
            raise self.retry(exc=exc, countdown=RETRY_BASE_DELAY, max_retries=MAX_RETRIES)
        logger.error("Фільтрація: Redis недоступний: %s", exc)
        return {"error": str(exc)}
    logger.info("Фільтрація: %s", stats)
    return stats


@celery_app.task(bind=True, name="app.tasks.generate_posts")
def generate_posts(self, retry: bool = True) -> dict:
    """AI-генерація текстів для постів зі статусом new."""
    with SessionLocal() as db:
        stats = generate_pending(db, settings.GENERATE_BATCH_SIZE)
    logger.info("Генерація: %s", stats)
    if stats["retryable"] and retry:
        delay = RETRY_BASE_DELAY * 2 ** self.request.retries
        raise self.retry(exc=RuntimeError(stats["error"]), countdown=delay, max_retries=MAX_RETRIES)
    return stats


@celery_app.task(bind=True, name="app.tasks.publish_posts")
def publish_posts(self, retry: bool = True) -> dict:
    """Публікація згенерованих постів у Telegram-канал."""
    with SessionLocal() as db:
        stats = publish_pending(db, settings.PUBLISH_BATCH_SIZE)
    logger.info("Публікація: %s", stats)
    if stats["retryable"] and retry:
        delay = max(int(stats["retry_after"]), RETRY_BASE_DELAY)
        raise self.retry(exc=RuntimeError(stats["error"]), countdown=delay, max_retries=MAX_RETRIES)
    return stats


# ---------- Пайплайн ----------

@celery_app.task(name="app.tasks.release_pipeline_lock")
def release_pipeline_lock() -> dict:
    """Останній крок ланцюжка: знімає блокування від паралельних запусків."""
    try:
        get_redis().delete(PIPELINE_LOCK_KEY)
    except RedisError as exc:
        logger.warning("Не вдалося зняти блокування пайплайна: %s", exc)
    logger.info("Пайплайн завершено")
    return {"status": "finished"}


def build_pipeline():
    """Ланцюжок: парсинг сайтів -> парсинг TG -> фільтр -> генерація [-> публікація]."""
    steps = [
        parse_sites.si(retry=False),
        parse_telegram.si(retry=False),
        filter_news.si(retry=False),
        generate_posts.si(retry=False),
    ]
    if settings.AUTO_PUBLISH:
        steps.append(publish_posts.si(retry=False))
    steps.append(release_pipeline_lock.si())
    return chain(*steps)


def _acquire_lock() -> bool:
    try:
        return bool(get_redis().set(PIPELINE_LOCK_KEY, "1", nx=True, ex=PIPELINE_LOCK_TTL))
    except RedisError as exc:
        logger.warning("Redis недоступний, блокування пропущено: %s", exc)
        return True


@celery_app.task(name="app.tasks.run_pipeline")
def run_pipeline() -> dict:
    """Точка входу для Celery Beat і для POST /api/pipeline/run."""
    if not _acquire_lock():
        logger.warning("Пайплайн уже виконується, запуск пропущено")
        return {"status": "skipped", "reason": "попередній запуск ще не завершився"}
    logger.info("Пайплайн запущено (auto_publish=%s)", settings.AUTO_PUBLISH)
    build_pipeline().apply_async()
    return {"status": "started"}

"""Celery-додаток.

Запуск (Windows, два термінали, потрібен запущений Redis):
    celery -A celery_worker worker --loglevel=info --pool=solo
    celery -A celery_worker beat --loglevel=info
"""
from celery import Celery
from celery.signals import worker_process_init, worker_ready

from app.config import settings
from app.models import init_db
from app.utils import setup_logging

broker = settings.CELERY_BROKER_URL or settings.REDIS_URL

celery_app = Celery(
    "aibot",
    broker=broker,
    backend=settings.CELERY_BROKER_URL or settings.REDIS_URL,
    include=["app.tasks"],
)

celery_app.conf.update(
    timezone="UTC",
    enable_utc=True,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    result_expires=3600,
    broker_connection_retry_on_startup=True,
    worker_hijack_root_logger=False,  # лишаємо наше логування (консоль + файл)
    beat_schedule={
        "parse-sites": {
            "task": "app.tasks.parse_sites",
            "schedule": settings.PARSE_INTERVAL_MINUTES * 60,
        },
        "parse-telegram": {
            "task": "app.tasks.parse_telegram",
            "schedule": settings.PARSE_INTERVAL_MINUTES * 60,
        },
        "filter-news": {  # з дня 9 замінимо на повний ланцюжок
            "task": "app.tasks.filter_news",
            "schedule": settings.PARSE_INTERVAL_MINUTES * 60,
        },
    },
)


@worker_ready.connect
@worker_process_init.connect
def _on_worker_start(**kwargs):
    setup_logging()
    init_db()

"""Публікація згенерованих постів у Telegram-канал через Telethon."""
import asyncio
import logging
import re
from datetime import datetime, timezone

from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session
from telethon.errors import (
    ChannelPrivateError, ChatAdminRequiredError, ChatRestrictedError,
    ChatWriteForbiddenError, FloodError, MessageEmptyError, MessageTooLongError,
    UserBannedInChannelError, UsernameInvalidError, UsernameNotOccupiedError,
)

from app.config import settings
from app.models import Post, PostStatus
from app.telegram.bot import TelegramNotConfigured, connect_authorized, get_client
from app.utils import get_redis

logger = logging.getLogger(__name__)

PUBLISHED_NEWS_KEY = "aibot:published:news"  # id новин, що вже опубліковані


class PublishError(Exception):
    """Базова помилка публікації."""


class PublishTransient(PublishError):
    """Тимчасова (FloodWait, slow mode): повторити пізніше."""

    def __init__(self, message: str, retry_after: int = 60):
        super().__init__(message)
        self.retry_after = retry_after


class PublishFatal(PublishError):
    """Налаштування/права: повтор не допоможе, поки не виправлено."""


class PublishContent(PublishError):
    """Проблема саме з цим постом."""


class AlreadyPublished(PublishError):
    pass


def normalize_channel(value: str):
    """'@name', 't.me/name', 'https://t.me/name' -> 'name'; '-100123...' -> int."""
    value = (value or "").strip()
    if not value:
        raise PublishFatal("Вкажіть TG_CHANNEL у файлі .env (@username або числовий id каналу)")
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    value = re.sub(r"^(https?://)?(www\.)?t\.me/", "", value).lstrip("@").strip("/")
    return value


def _map_telegram_error(exc: Exception) -> PublishError:
    if isinstance(exc, FloodError):  # FloodWait і SlowModeWait
        seconds = int(getattr(exc, "seconds", 60) or 60)
        return PublishTransient(f"Telegram просить зачекати {seconds} с", retry_after=seconds)
    if isinstance(exc, (ChatWriteForbiddenError, ChatAdminRequiredError,
                        UserBannedInChannelError, ChatRestrictedError)):
        return PublishFatal(
            "Немає права публікувати в каналі: акаунт має бути адміністратором із правом постингу"
        )
    if isinstance(exc, (ChannelPrivateError, UsernameNotOccupiedError, UsernameInvalidError)):
        return PublishFatal("Канал не знайдено або недоступний: перевірте TG_CHANNEL")
    if isinstance(exc, (MessageTooLongError, MessageEmptyError)):
        return PublishContent(f"Telegram відхилив текст: {type(exc).__name__}")
    return PublishFatal(f"Помилка Telegram: {type(exc).__name__}: {exc}")


# ---------- перевірка «вже опубліковано» ----------

def _redis_published(news_id: str) -> bool:
    try:
        return bool(get_redis().sismember(PUBLISHED_NEWS_KEY, news_id))
    except RedisError as exc:
        logger.warning("Redis недоступний, перевірка дублів лише через БД: %s", exc)
        return False


def _remember_published(news_id: str) -> None:
    try:
        get_redis().sadd(PUBLISHED_NEWS_KEY, news_id)
    except RedisError as exc:
        logger.warning("Не вдалося записати в Redis: %s", exc)


def is_already_published(db: Session, post: Post) -> bool:
    if post.status == PostStatus.published or post.published_at is not None:
        return True
    twin = db.scalar(
        select(Post.id).where(
            Post.news_id == post.news_id,
            Post.status == PostStatus.published,
            Post.id != post.id,
        )
    )
    return twin is not None or _redis_published(post.news_id)


# ---------- відправка ----------

async def _send(client, text: str):
    target = normalize_channel(settings.TG_CHANNEL)
    try:
        # parse_mode=None: інакше Telethon трактує * і _ як Markdown
        return await client.send_message(target, text, parse_mode=None)
    except ValueError:
        # числовий id каналу ще не в кеші сесії — підтягуємо діалоги і пробуємо ще раз
        await client.get_dialogs()
        return await client.send_message(target, text, parse_mode=None)


async def _publish_one(client, db: Session, post: Post) -> str:
    """Повертає 'published' або 'failed'. Піднімає PublishTransient/PublishFatal."""
    if is_already_published(db, post):
        post.status = PostStatus.failed
        post.error = "Ця новина вже опублікована (дубль)"
        db.commit()
        logger.warning("Пост %s пропущено: новина %s вже опублікована", post.id, post.news_id)
        return "failed"

    text = (post.generated_text or "").strip()
    if not text:
        post.status = PostStatus.failed
        post.error = "Порожній текст посту: спочатку згенеруйте його"
        db.commit()
        logger.error("Пост %s: порожній текст", post.id)
        return "failed"

    try:
        message = await _send(client, text)
    except PublishError:
        raise
    except Exception as exc:
        mapped = _map_telegram_error(exc)
        post.error = str(mapped)
        if isinstance(mapped, PublishContent):
            post.status = PostStatus.failed
        db.commit()
        logger.error("Пост %s: помилка публікації: %s", post.id, mapped)
        if isinstance(mapped, PublishContent):
            return "failed"
        raise mapped from exc

    post.status = PostStatus.published
    post.published_at = datetime.now(timezone.utc)
    post.error = None
    db.commit()  # фіксуємо одразу після відправки, щоб мінімізувати ризик дубля
    _remember_published(post.news_id)
    logger.info("Пост %s опубліковано в %s (message_id=%s)", post.id, settings.TG_CHANNEL,
                getattr(message, "id", "?"))
    return "published"


async def _run_batch(db: Session, posts: list[Post]) -> dict:
    stats = {"processed": 0, "published": 0, "failed": 0,
             "error": None, "retryable": False, "retry_after": 0}
    client = await connect_authorized(get_client())
    try:
        for index, post in enumerate(posts):
            if index:
                await asyncio.sleep(settings.PUBLISH_DELAY_SECONDS)
            try:
                result = await _publish_one(client, db, post)
            except PublishTransient as exc:
                stats.update(error=str(exc), retryable=True, retry_after=exc.retry_after)
                break
            except PublishError as exc:
                stats.update(error=str(exc))
                break
            stats["processed"] += 1
            stats[result] += 1
    finally:
        await client.disconnect()
    return stats


def _run(db: Session, posts: list[Post]) -> dict:
    try:
        return asyncio.run(_run_batch(db, posts))
    except TelegramNotConfigured as exc:
        logger.error("Публікація неможлива: %s", exc)
        return {"processed": 0, "published": 0, "failed": 0,
                "error": str(exc), "retryable": False, "retry_after": 0}


def publish_pending(db: Session, limit: int = 5) -> dict:
    """Публікує пости зі статусом generated (від найстарішого)."""
    posts = db.scalars(
        select(Post).where(Post.status == PostStatus.generated).order_by(Post.id).limit(limit)
    ).all()
    if not posts:
        return {"processed": 0, "published": 0, "failed": 0,
                "error": None, "retryable": False, "retry_after": 0}
    return _run(db, list(posts))


def publish_single(db: Session, post: Post) -> Post:
    """Публікує один пост (generated або failed — для повторної спроби)."""
    if post.status == PostStatus.published:
        raise AlreadyPublished("Пост уже опубліковано")
    if post.status == PostStatus.new:
        raise PublishContent("Пост ще не згенеровано")

    stats = _run(db, [post])
    if stats["error"]:
        if stats["retryable"]:
            raise PublishTransient(stats["error"], stats["retry_after"])
        raise PublishFatal(stats["error"])
    db.refresh(post)
    if post.status == PostStatus.failed:
        raise PublishContent(post.error or "Не вдалося опублікувати")
    return post

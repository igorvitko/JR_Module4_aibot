"""Парсер публічних Telegram-каналів через Telethon."""
import asyncio
import logging
from datetime import timezone

from sqlalchemy import select
from sqlalchemy.orm import Session
from telethon.errors import (
    ChannelPrivateError, FloodWaitError, UsernameInvalidError, UsernameNotOccupiedError,
)

from app.models import Source, SourceType
from app.news_parser.sites import save_news
from app.telegram.bot import connect_authorized, get_client

logger = logging.getLogger(__name__)

POSTS_LIMIT = 20
TITLE_MAX = 120


def make_title(text: str) -> str:
    """Перший непорожній рядок поста, обрізаний до TITLE_MAX символів."""
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    first_line = first_line.replace("**", "").replace("__", "")
    if len(first_line) > TITLE_MAX:
        first_line = first_line[: TITLE_MAX - 1].rstrip() + "…"
    return first_line


async def collect_channel(client, source: Source, limit: int = POSTS_LIMIT) -> list[dict]:
    items = []
    async for message in client.iter_messages(source.url, limit=limit):
        text = (message.message or "").strip()
        if not text:  # пропускаємо медіа без підпису і службові повідомлення
            continue
        published = message.date
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        items.append({
            "title": make_title(text),
            "url": f"https://t.me/{source.url}/{message.id}",
            "summary": text[:1000],
            "source": source.name,
            "published_at": published,
            "raw_text": text,
        })
    return items


async def collect_all(client, sources: list[Source]) -> tuple[dict[str, list[dict]], list[dict]]:
    """Повертає (новини за джерелами, помилки). Помилка каналу не зупиняє інші."""
    results, errors = {}, []
    for source in sources:
        try:
            results[source.name] = await collect_channel(client, source)
        except FloodWaitError as exc:
            msg = f"Flood wait: Telegram просить зачекати {exc.seconds} с"
            errors.append({"source": source.name, "error": msg})
            logger.error("TG '%s': %s", source.name, msg)
            break  # далі продовжувати немає сенсу
        except (UsernameNotOccupiedError, UsernameInvalidError):
            errors.append({"source": source.name, "error": "Канал із таким username не існує"})
            logger.error("TG '%s': канал не існує (%s)", source.name, source.url)
        except ChannelPrivateError:
            errors.append({"source": source.name, "error": "Канал приватний або недоступний"})
            logger.error("TG '%s': канал приватний", source.name)
        except Exception as exc:
            errors.append({"source": source.name, "error": str(exc)})
            logger.error("TG '%s': %s", source.name, exc)
    return results, errors


async def _run(sources: list[Source]):
    client = await connect_authorized(get_client())
    try:
        return await collect_all(client, sources)
    finally:
        await client.disconnect()


def parse_all_telegram(db: Session) -> dict:
    """Синхронна обгортка (її викликають і API, і Celery)."""
    sources = db.scalars(
        select(Source).where(Source.type == SourceType.tg, Source.enabled.is_(True))
    ).all()
    stats = {"sources": len(sources), "found": 0, "added": 0, "errors": []}
    if not sources:
        return stats

    try:
        results, errors = asyncio.run(_run(sources))
    except Exception as exc:  # немає конфігурації, сесії, мережі
        logger.error("Telegram-парсинг неможливий: %s", exc)
        stats["errors"].append({"source": "telegram", "error": str(exc)})
        return stats

    stats["errors"].extend(errors)
    for name, items in results.items():
        try:
            added = save_news(db, items, check_title=False)
        except Exception as exc:
            db.rollback()
            stats["errors"].append({"source": name, "error": str(exc)})
            continue
        stats["found"] += len(items)
        stats["added"] += added
        logger.info("TG '%s': знайдено %d, нових %d", name, len(items), added)
    return stats

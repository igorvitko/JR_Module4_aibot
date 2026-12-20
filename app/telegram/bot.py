"""Спільний Telethon-клієнт (використовують парсер і публікатор).

Одноразова авторизація (виконати у терміналі):
    python -m app.telegram.bot
"""
import asyncio
import logging
import sqlite3
import time

from telethon import TelegramClient

from app.config import settings
from app.utils import setup_logging

logger = logging.getLogger(__name__)

LOCK_RETRIES = 3
LOCK_PAUSE = 2.0


class TelegramNotConfigured(RuntimeError):
    pass


def _locked_error() -> TelegramNotConfigured:
    return TelegramNotConfigured(
        "Файл сесії Telegram зайнятий іншим процесом (database is locked). "
        "Спробуйте ще раз за кілька секунд."
    )


def get_client() -> TelegramClient:
    if not settings.TG_API_ID or not settings.TG_API_HASH:
        raise TelegramNotConfigured(
            "Вкажіть TG_API_ID і TG_API_HASH у файлі .env (my.telegram.org)"
        )
    if settings.TG_API_ID > 2_147_483_647:
        raise TelegramNotConfigured(
            "TG_API_ID виглядає невірно: це має бути коротке число з my.telegram.org"
        )
    for attempt in range(1, LOCK_RETRIES + 1):
        try:
            return TelegramClient(settings.TG_SESSION_NAME, settings.TG_API_ID, settings.TG_API_HASH)
        except sqlite3.OperationalError as exc:  # файл сесії відкритий іншим процесом
            if attempt == LOCK_RETRIES:
                raise _locked_error() from exc
            time.sleep(LOCK_PAUSE)


async def connect_authorized(client: TelegramClient) -> TelegramClient:
    """Підключається без інтерактивних запитів; якщо сесії немає — зрозуміла помилка."""
    for attempt in range(1, LOCK_RETRIES + 1):
        try:
            await client.connect()
            break
        except sqlite3.OperationalError as exc:
            if attempt == LOCK_RETRIES:
                raise _locked_error() from exc
            await asyncio.sleep(LOCK_PAUSE)

    if not await client.is_user_authorized():
        await client.disconnect()
        raise TelegramNotConfigured(
            "Сесія Telegram не авторизована. Виконайте: python -m app.telegram.bot"
        )
    me = await client.get_me()
    if me.bot:
        await client.disconnect()
        raise TelegramNotConfigured(
            "Сесія авторизована як бот. Видаліть .session і увійдіть за номером телефону."
        )
    return client


async def _login() -> None:
    client = get_client()
    await client.start()  # запитає телефон, код і (за потреби) пароль 2FA
    me = await client.get_me()
    print(f"Авторизація успішна: {me.first_name} (@{me.username})")
    print(f"Файл сесії: {settings.TG_SESSION_NAME}.session")
    await client.disconnect()


if __name__ == "__main__":
    setup_logging()
    asyncio.run(_login())

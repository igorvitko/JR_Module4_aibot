"""Спільний Telethon-клієнт (використовують парсер і публікатор).

Одноразова авторизація (виконати у терміналі):
    python -m app.telegram.bot
"""
import asyncio
import logging

from telethon import TelegramClient

from app.config import settings
from app.utils import setup_logging

logger = logging.getLogger(__name__)


class TelegramNotConfigured(RuntimeError):
    pass


def get_client() -> TelegramClient:
    if not settings.TG_API_ID or not settings.TG_API_HASH:
        raise TelegramNotConfigured(
            "Вкажіть TG_API_ID і TG_API_HASH у файлі .env (my.telegram.org)"
        )
    return TelegramClient(settings.TG_SESSION_NAME, settings.TG_API_ID, settings.TG_API_HASH)


async def connect_authorized(client: TelegramClient) -> TelegramClient:
    """Підключається без інтерактивних запитів; якщо сесії немає — зрозуміла помилка."""
    await client.connect()
    if not await client.is_user_authorized():
        await client.disconnect()
        raise TelegramNotConfigured(
            "Сесія Telegram не авторизована. Виконайте: python -m app.telegram.bot"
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

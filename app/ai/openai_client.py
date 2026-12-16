"""Обгортка над OpenAI API: повтори з backoff і зрозумілі типи помилок."""
import logging
import time
from functools import lru_cache

import openai
from openai import OpenAI

from app.config import settings

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
BASE_DELAY = 2.0     # секунд: 2, 4, ...
MAX_DELAY = 30.0
_sleep = time.sleep  # окремо, щоб підміняти в тестах


class AIError(Exception):
    """Базова помилка AI-генерації."""


class AITransientError(AIError):
    """Тимчасова: можна повторити пізніше."""


class AIRateLimitError(AITransientError):
    pass


class AIUnavailableError(AITransientError):
    pass


class AIFatalError(AIError):
    """Повтор не допоможе, поки не виправлено налаштування/баланс."""


class AIConfigError(AIFatalError):
    pass


class AIAuthError(AIFatalError):
    pass


class AIQuotaError(AIFatalError):
    pass


class AIContentError(AIError):
    """Проблема з конкретним запитом/відповіддю (порожня відповідь, відмова API)."""


@lru_cache
def get_client() -> OpenAI:
    if not settings.OPENAI_API_KEY:
        raise AIConfigError("Не задано OPENAI_API_KEY у файлі .env")
    return OpenAI(
        api_key=settings.OPENAI_API_KEY,
        base_url=settings.OPENAI_BASE_URL or None,
        timeout=float(settings.AI_TIMEOUT),
        max_retries=0,  # повтори робимо самі, щоб логувати й керувати паузами
    )


def _retry_after(exc: openai.APIStatusError) -> float | None:
    try:
        value = exc.response.headers.get("retry-after")
        return float(value) if value is not None else None
    except (AttributeError, ValueError):
        return None


def chat(system: str, user: str, max_tokens: int = 2000) -> str:
    """Один запит до моделі з повторами при тимчасових помилках."""
    client = get_client()
    error: AIError | None = None

    extra = (
        {"reasoning_effort": settings.AI_REASONING_EFFORT}
        if settings.AI_REASONING_EFFORT else {}
    )

    for attempt in range(1, MAX_ATTEMPTS + 1):
        delay = BASE_DELAY * 2 ** (attempt - 1)
        try:
            response = client.chat.completions.create(
                model=settings.OPENAI_MODEL,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=0.7,
                max_tokens=max_tokens,
                **extra,
            )
            text = ""
            if response.choices:
                text = (response.choices[0].message.content or "").strip()
            if not text:
                raise AIContentError("Модель повернула порожню відповідь")
            return text

        except openai.RateLimitError as exc:
            if getattr(exc, "code", None) == "insufficient_quota":
                raise AIQuotaError("Закінчився баланс/квота OpenAI") from exc
            error = AIRateLimitError("Перевищено ліміт запитів (rate limit)")
            hinted = _retry_after(exc)
            if hinted is not None:
                delay = hinted
        except openai.APIConnectionError as exc:  # включно з таймаутом
            error = AIUnavailableError(f"Сервіс AI недоступний: {exc}")
        except (openai.AuthenticationError, openai.PermissionDeniedError) as exc:
            raise AIAuthError("OpenAI відхилив ключ або доступ (перевірте OPENAI_API_KEY)") from exc
        except openai.APIStatusError as exc:
            detail = (getattr(exc.response, "text", "") or "")[:300]
            if exc.status_code >= 500:
                error = AIUnavailableError(
                    f"Помилка сервера AI ({exc.status_code})")
            elif "api key" in detail.lower() or "api_key" in detail.lower():
                # Gemini повертає 400 на невірний ключ
                raise AIAuthError(
                    "AI-сервіс відхилив ключ (перевірте OPENAI_API_KEY)"
                ) from exc
            else:
                raise AIContentError(
                    f"Запит відхилено ({exc.status_code}): {detail or exc.message}"
                ) from exc
                     
        if attempt < MAX_ATTEMPTS:
            delay = min(delay, MAX_DELAY)
            logger.warning("AI: %s. Спроба %d/%d, пауза %.1f с", error, attempt, MAX_ATTEMPTS, delay)
            _sleep(delay)

    logger.error("AI: усі %d спроби невдалі: %s", MAX_ATTEMPTS, error)
    raise error

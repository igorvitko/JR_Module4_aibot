from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", env_ignore_empty=True
    )

    DATABASE_URL: str = "sqlite:///./aibot.db"
    REDIS_URL: str = "redis://localhost:6379/0"
    LOG_LEVEL: str = "INFO"
    LOG_FILE: str = "logs/app.log"
    CELERY_BROKER_URL: str = ""  # якщо порожньо — береться REDIS_URL
    PARSE_INTERVAL_MINUTES: int = 120
    AUTO_PUBLISH: bool = True        # False: ланцюжок зупиняється після генерації
    GENERATE_BATCH_SIZE: int = 4    # скільки постів генерувати за один запуск
    PUBLISH_BATCH_SIZE: int = 2      # скільки постів публікувати за один запуск

    TG_API_ID: int | None = None
    TG_API_HASH: str = ""
    TG_SESSION_NAME: str = "aibot_session"
    TG_CHANNEL: str = ""
    PUBLISH_DELAY_SECONDS: int = 20  # пауза між постами в одному пакеті

    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_BASE_URL: str = ""  # для інших OpenAI-сумісних API; порожньо = OpenAI
    POST_LANGUAGE: str = "українська"
    AI_TIMEOUT: int = 90               # секунд очікування відповіді моделі
    AI_REASONING_EFFORT: str = ""      # для Gemini: low; для OpenAI залишити порожнім


settings = Settings()

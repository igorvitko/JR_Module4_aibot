from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", env_ignore_empty=True
    )

    DATABASE_URL: str = "sqlite:///./aibot.db"
    REDIS_URL: str = "redis://localhost:6379/0"
    LOG_LEVEL: str = "INFO"
    CELERY_BROKER_URL: str = ""  # якщо порожньо — береться REDIS_URL
    PARSE_INTERVAL_MINUTES: int = 30

    TG_API_ID: int | None = None
    TG_API_HASH: str = ""
    TG_SESSION_NAME: str = "aibot_session"
    TG_CHANNEL: str = ""

    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    # для інших OpenAI-сумісних API; порожньо = OpenAI
    OPENAI_BASE_URL: str = ""
    POST_LANGUAGE: str = "українська"

    AI_TIMEOUT: int = 90
    AI_REASONING_EFFORT: str = ""  # для Gemini: low; для OpenAI оставить пустым


settings = Settings()

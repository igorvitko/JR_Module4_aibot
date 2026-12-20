import re
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models import SourceType


def normalize_tg_username(value: str) -> str:
    """Приводить '@name', 't.me/name', 'https://t.me/name' до 'name'."""
    value = value.strip()
    value = re.sub(r"^(https?://)?(www\.)?t\.me/", "", value)
    return value.lstrip("@").strip("/")


# ---------- Sources ----------

class SourceBase(BaseModel):
    type: SourceType = Field(description="Тип джерела: `site` або `tg`")
    name: str = Field(min_length=1, max_length=200, description="Назва джерела")
    url: str = Field(
        min_length=1,
        max_length=500,
        description="URL сайту/RSS (для `site`) або username каналу (для `tg`)",
    )
    enabled: bool = Field(default=True, description="Чи брати джерело в обробку")

    @model_validator(mode="after")
    def check_url(self):
        if self.type == SourceType.site:
            if not self.url.startswith(("http://", "https://")):
                raise ValueError("Для type=site url має починатися з http:// або https://")
        else:
            self.url = normalize_tg_username(self.url)
            if not re.fullmatch(r"[A-Za-z0-9_]{4,32}", self.url):
                raise ValueError("Для type=tg вкажіть коректний username каналу (напр. @durov)")
        return self


class SourceCreate(SourceBase):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"type": "site", "name": "BBC News", "url": "https://feeds.bbci.co.uk/news/rss.xml", "enabled": True},
                {"type": "tg", "name": "Telegram News", "url": "@telegram", "enabled": True},
            ]
        }
    )


class SourceUpdate(BaseModel):
    """Часткове оновлення: передавайте лише ті поля, які треба змінити."""

    type: Optional[SourceType] = None
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    url: Optional[str] = Field(default=None, min_length=1, max_length=500)
    enabled: Optional[bool] = None


class SourceOut(SourceBase):
    model_config = ConfigDict(from_attributes=True)
    id: int


# ---------- Keywords ----------

class KeywordCreate(BaseModel):
    word: str = Field(
        min_length=1,
        max_length=100,
        description="Ключове слово або фраза (зберігається в нижньому регістрі)",
        examples=["python"],
    )

    @model_validator(mode="after")
    def normalize(self):
        self.word = self.word.strip().lower()
        if not self.word:
            raise ValueError("Слово не може бути порожнім")
        return self


class KeywordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    word: str


# ---------- News ----------

class NewsItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    url: Optional[str] = None
    summary: str
    source: str
    published_at: datetime
    raw_text: Optional[str] = None


# ---------- Filters ----------

class FilterConfigIn(BaseModel):
    languages: list[str] = Field(
        default_factory=list,
        description="Дозволені мови (коди ISO: uk, en, ru...). Порожньо — будь-яка мова",
        examples=[["uk", "en"]],
    )
    include_sources: list[str] = Field(
        default_factory=list,
        description="Беремо лише ці джерела (за name). Порожньо — усі",
    )
    exclude_sources: list[str] = Field(
        default_factory=list, description="Ці джерела ігноруємо (за name)"
    )

    @model_validator(mode="after")
    def normalize(self):
        langs = []
        for lang in self.languages:
            lang = lang.strip().lower()
            if not re.fullmatch(r"[a-z]{2,3}(-[a-z]{2,4})?", lang):
                raise ValueError(f"Некоректний код мови: {lang!r}")
            if lang not in langs:
                langs.append(lang)
        self.languages = langs
        self.include_sources = list(dict.fromkeys(s.strip() for s in self.include_sources if s.strip()))
        self.exclude_sources = list(dict.fromkeys(s.strip() for s in self.exclude_sources if s.strip()))
        return self


class FilterConfigOut(FilterConfigIn):
    model_config = ConfigDict(from_attributes=True)


# ---------- Posts ----------

class PostOut(BaseModel):
    id: int
    news_id: str
    news_title: Optional[str] = None
    news_url: Optional[str] = None
    source: Optional[str] = None
    generated_text: str
    published_at: Optional[datetime] = None
    status: str
    error: Optional[str] = None


# ---------- Generation ----------

class GenerateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=500, description="Заголовок новини")
    summary: str = Field(default="", description="Короткий опис")
    text: Optional[str] = Field(default=None, description="Повний текст (необов'язково)")
    url: Optional[str] = Field(default=None, description="Посилання на джерело (додається до посту)")

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{
                "title": "Python 3.13 вийшов із новим JIT-компілятором",
                "summary": "Розробники представили експериментальний JIT і покращили REPL.",
                "url": "https://example.com/python-313",
            }]
        }
    )


class GenerateResponse(BaseModel):
    generated_text: str
    model: str


# ---------- Logs ----------

class LogEntry(BaseModel):
    time: str
    level: str
    logger: str
    message: str

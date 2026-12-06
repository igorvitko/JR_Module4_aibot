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

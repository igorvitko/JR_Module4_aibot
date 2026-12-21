"""Спільні фікстури. Тести працюють на тимчасовій БД і не чіпають ваші .env/aibot.db/логи."""
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

_tmp = Path(tempfile.mkdtemp())
os.environ.update(
    DATABASE_URL=f"sqlite:///{(_tmp / 'test.db').as_posix()}",
    LOG_FILE=(_tmp / "app.log").as_posix(),
    CELERY_BROKER_URL="memory://",
    TG_CHANNEL="@testchan",
    PUBLISH_DELAY_SECONDS="0",
    OPENAI_API_KEY="test-key",
    OPENAI_BASE_URL="",
    OPENAI_MODEL="test-model",
    AUTO_PUBLISH="true",
)

import fakeredis  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.models import Base, NewsItem, SessionLocal, engine  # noqa: E402


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def redis_fake(monkeypatch):
    r = fakeredis.FakeRedis(decode_responses=True)
    for module in ("app.tasks", "app.telegram.publisher", "app.api.endpoints"):
        monkeypatch.setattr(f"{module}.get_redis", lambda: r)
    return r


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client(redis_fake):
    from app.main import app

    with TestClient(app) as c:
        yield c


class FakeTelegram:
    """Підміна Telethon-клієнта: запам'ятовує, що «надіслано»."""

    def __init__(self):
        self.sent = []

    async def send_message(self, target, text, parse_mode="md"):
        self.sent.append({"target": target, "text": text, "parse_mode": parse_mode})
        return SimpleNamespace(id=len(self.sent))

    async def get_dialogs(self):
        return []

    async def disconnect(self):
        pass


@pytest.fixture
def tg(monkeypatch):
    fake = FakeTelegram()

    async def connect(client):
        return client

    monkeypatch.setattr("app.telegram.publisher.get_client", lambda: fake)
    monkeypatch.setattr("app.telegram.publisher.connect_authorized", connect)
    return fake


def make_news(db, idx: int, title: str, summary: str = "Короткий опис", source: str = "Src") -> NewsItem:
    item = NewsItem(
        id=f"news{idx}", title=title, summary=summary, source=source,
        url=f"http://example.com/{idx}", published_at=datetime.now(timezone.utc),
    )
    db.add(item)
    db.commit()
    return item

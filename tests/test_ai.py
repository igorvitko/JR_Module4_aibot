from types import SimpleNamespace as NS

import httpx
import openai
import pytest

from app.ai import generator, openai_client as oc
from app.models import Post, PostStatus
from tests.conftest import make_news


@pytest.fixture(autouse=True)
def reset_params():
    oc._params.update(token_param="max_tokens", temperature=True)
    yield
    oc._params.update(token_param="max_tokens", temperature=True)


def _bad_request(message: str):
    body = '{"error": {"message": "%s", "type": "invalid_request_error"}}' % message
    response = httpx.Response(400, request=httpx.Request("POST", "http://x"), text=body)
    return openai.BadRequestError(message, response=response, body=None)


def _fake_client(create):
    return NS(chat=NS(completions=NS(create=create)))


def _rate_limit():
    response = httpx.Response(429, request=httpx.Request("POST", "http://x"))
    return openai.RateLimitError("rl", response=response, body=None)


def test_client_retries_rate_limit(monkeypatch):
    calls = {"n": 0}

    def create(**kwargs):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _rate_limit()
        return NS(choices=[NS(message=NS(content=" ok "))])

    sleeps = []
    monkeypatch.setattr(oc, "get_client", lambda: _fake_client(create))
    monkeypatch.setattr(oc, "_sleep", sleeps.append)

    assert oc.chat("system", "user") == "ok"
    assert len(sleeps) == 2


def test_client_gives_up_after_max_attempts(monkeypatch):
    def create(**kwargs):
        raise _rate_limit()

    monkeypatch.setattr(oc, "get_client", lambda: _fake_client(create))
    monkeypatch.setattr(oc, "_sleep", lambda s: None)
    with pytest.raises(oc.AIRateLimitError):
        oc.chat("system", "user")


def _post(db):
    news = make_news(db, 1, "Python 3.14 released")
    post = Post(news_id=news.id, status=PostStatus.new)
    db.add(post)
    db.commit()
    return post


def test_generator_success_adds_source_link(db, monkeypatch):
    monkeypatch.setattr(oc, "chat", lambda system, user, max_tokens=500: "🔥 Готовий пост")
    post = _post(db)
    stats = generator.generate_pending(db)
    db.refresh(post)
    assert stats["generated"] == 1
    assert post.status == PostStatus.generated
    assert post.generated_text.endswith("🔗 Джерело: http://example.com/1")


def test_generator_transient_error_keeps_post_new(db, monkeypatch):
    def boom(system, user, max_tokens=500):
        raise oc.AIRateLimitError("ліміт")

    monkeypatch.setattr(oc, "chat", boom)
    post = _post(db)
    stats = generator.generate_pending(db)
    db.refresh(post)
    assert stats["retryable"] is True
    assert post.status == PostStatus.new and post.error


def test_client_switches_to_max_completion_tokens_and_drops_temperature(monkeypatch):
    seen = []

    def create(**kwargs):
        seen.append(kwargs)
        if "max_tokens" in kwargs:
            raise _bad_request("Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead.")
        if "temperature" in kwargs:
            raise _bad_request("Unsupported value: 'temperature' does not support 0.7 with this model.")
        return NS(choices=[NS(message=NS(content="ok"))])

    sleeps = []
    monkeypatch.setattr(oc, "get_client", lambda: _fake_client(create))
    monkeypatch.setattr(oc, "_sleep", sleeps.append)

    assert oc.chat("system", "user") == "ok"
    assert "max_completion_tokens" in seen[-1] and "max_tokens" not in seen[-1]
    assert "temperature" not in seen[-1]
    assert sleeps == []                      # адаптація параметрів не витрачає спроби

    oc.chat("system", "user")                # наступні запити одразу з правильними параметрами
    assert len(seen) == 4

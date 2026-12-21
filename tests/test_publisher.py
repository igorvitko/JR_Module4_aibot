from app.models import Post, PostStatus
from app.telegram.publisher import publish_pending
from tests.conftest import make_news


def _generated_post(db, news_idx: int, text: str = "Пост *зі* спецсимволами") -> Post:
    news = db.get(type(make_news(db, news_idx, f"Title {news_idx}")), f"news{news_idx}")
    post = Post(news_id=news.id, generated_text=text, status=PostStatus.generated)
    db.add(post)
    db.commit()
    return post


def test_publish_marks_published_and_sends_plain_text(db, redis_fake, tg):
    post = _generated_post(db, 1)
    stats = publish_pending(db)
    db.refresh(post)
    assert stats["published"] == 1
    assert post.status == PostStatus.published and post.published_at is not None
    assert tg.sent[0]["parse_mode"] is None          # без Markdown-розбору
    assert tg.sent[0]["target"] == "testchan"


def test_same_news_is_never_published_twice(db, redis_fake, tg):
    _generated_post(db, 1)
    publish_pending(db)
    twin = Post(news_id="news1", generated_text="Інший текст", status=PostStatus.generated)
    db.add(twin)
    db.commit()

    stats = publish_pending(db)
    db.refresh(twin)
    assert stats["failed"] == 1
    assert twin.status == PostStatus.failed and "дубль" in twin.error
    assert len(tg.sent) == 1

from app.models import FilterConfig, Keyword, Post
from app.news_filter import run_filter
from tests.conftest import make_news


def test_filter_keywords_language_and_duplicates(db, redis_fake):
    db.add(Keyword(word="python"))
    db.add(FilterConfig(id=1, languages=["en"], include_sources=[], exclude_sources=[]))
    db.commit()

    make_news(db, 1, "Python 3.14 released with great new features", "The python release")
    make_news(db, 2, "Weather forecast for the weekend looks sunny", "Nothing about it")
    make_news(db, 3, "Python 3.14 released with great new features!", "Same news", source="Other")
    make_news(db, 4, "Вийшла нова версія Python із багатьма змінами", "Опис українською")

    stats = run_filter(db, redis_fake)

    assert stats["checked"] == 4
    assert stats["passed"] == 1
    assert stats["rejected"] == {"source": 0, "language": 1, "keywords": 1, "duplicate": 1}
    assert db.query(Post).one().news_id in {"news1", "news3"}  # з двох дублів проходить один

    assert run_filter(db, redis_fake)["checked"] == 0   # повторно нічого не перевіряється

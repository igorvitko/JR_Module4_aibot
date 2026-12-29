from app.models import FilterConfig, Keyword, Post
from app.news_filter import keyword_matches, run_filter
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


def test_short_keyword_matches_whole_word_only():
    # регресія: «ші» помилково знаходилося у слові «шість»
    assert not keyword_matches("Пошкоджено будівлі та шість авто", ["ші"])
    assert not keyword_matches("He said the air was clean", ["ai"])
    assert keyword_matches("Розвиток ШІ в Україні", ["ші"])
    assert keyword_matches("ШІ-моделі стають кращими", ["ші"])
    assert keyword_matches("New AI model released", ["ai"])


def test_long_keyword_matches_word_start_and_phrases_exactly():
    assert keyword_matches("Рада ухвалила законопроєкт", ["закон"])
    assert keyword_matches("Нові технології в медицині", ["нові технології"])
    assert not keyword_matches("Нові медичні технології", ["нові технології"])

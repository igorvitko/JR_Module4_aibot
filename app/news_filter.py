"""Фільтрація новин: джерело -> мова -> ключові слова -> дублі (Redis).

Новина, що пройшла всі перевірки, отримує Post зі статусом `new`
(«до обробки»). Її бере наступний крок — AI-генерація.
"""
import logging
import re

from langdetect import DetectorFactory, LangDetectException, detect
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import FilterConfig, Keyword, NewsItem, Post, PostStatus
from app.utils import make_hash

DetectorFactory.seed = 0  # детермінований результат визначення мови
logger = logging.getLogger(__name__)

EVALUATED_KEY = "aibot:filter:evaluated"  # id новин, які вже перевірені
CONTENT_KEY = "aibot:filter:content"      # хеші змісту прийнятих новин
KEY_TTL = 30 * 24 * 3600
CANDIDATES_LIMIT = 2000
MIN_TITLE_FOR_KEY = 25


def get_filter_config(db: Session) -> FilterConfig:
    config = db.get(FilterConfig, 1)
    if not config:
        config = FilterConfig(id=1, languages=[], include_sources=[], exclude_sources=[])
        db.add(config)
        db.commit()
    return config


def detect_language(text: str) -> str | None:
    text = text.strip()
    if len(text) < 10:
        return None
    try:
        return detect(text[:500])
    except LangDetectException:
        return None


SHORT_KEYWORD_LEN = 4  # слова до 4 символів (ШІ, AI, GPT) шукаємо лише як слово цілком


def keyword_matches(text: str, keywords: list[str]) -> bool:
    """Збіг із початку слова: «закон» знайде «законопроєкт».

    Короткі ключові слова (до 4 символів) шукаються лише як слово цілком,
    інакше «ші» збігалося б зі словом «шість», а «ai» — зі словом «air».
    Ключова фраза з пробілами має збігатися цілком і підряд.
    """
    low = text.lower()
    for keyword in keywords:
        keyword = keyword.strip()
        if not keyword:
            continue
        tail = r"(?!\w)" if len(keyword) <= SHORT_KEYWORD_LEN else ""
        if re.search(r"(?<!\w)" + re.escape(keyword) + tail, low):
            return True
    return False


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def content_key(item: NewsItem) -> str:
    """Ключ дубля: нормалізований заголовок; для коротких заголовків додаємо початок тексту."""
    title = _normalize(item.title)
    if len(title) >= MIN_TITLE_FOR_KEY:
        return make_hash(title)
    body = _normalize(item.raw_text or item.summary or "")[:300]
    return make_hash(title, body)


def _full_text(item: NewsItem) -> str:
    return " ".join(filter(None, [item.title, item.summary, item.raw_text]))


def reject_reason(item: NewsItem, config: FilterConfig, keywords: list[str]) -> str | None:
    source = item.source.lower()
    include = [s.lower() for s in config.include_sources or []]
    exclude = [s.lower() for s in config.exclude_sources or []]
    if (include and source not in include) or source in exclude:
        return "source"

    if config.languages:
        lang = detect_language(f"{item.title}. {item.summary or ''}")
        if lang is not None and lang not in config.languages:
            return "language"

    if keywords and not keyword_matches(_full_text(item), keywords):
        return "keywords"
    return None


def run_filter(db: Session, r) -> dict:
    """Перевіряє ще не оброблені новини. r — Redis-клієнт."""
    config = get_filter_config(db)
    keywords = [k.lower() for k in db.scalars(select(Keyword.word)).all()]

    candidates = db.scalars(
        select(NewsItem)
        .outerjoin(Post, Post.news_id == NewsItem.id)
        .where(Post.id.is_(None))
        .order_by(NewsItem.published_at.desc())
        .limit(CANDIDATES_LIMIT)
    ).all()

    stats = {"checked": 0, "passed": 0,
             "rejected": {"source": 0, "language": 0, "keywords": 0, "duplicate": 0}}
    if not candidates:
        return stats

    done = r.smismember(EVALUATED_KEY, [c.id for c in candidates])
    pending = [c for c, was_done in zip(candidates, done) if not was_done]

    passed_keys: dict[str, str] = {}  # content_key -> news_id (дублі в межах одного запуску)
    passed_ids: list[str] = []
    for item in pending:
        stats["checked"] += 1
        reason = reject_reason(item, config, keywords)
        if reason is None:
            key = content_key(item)
            if key in passed_keys or r.sismember(CONTENT_KEY, key):
                reason = "duplicate"
            else:
                passed_keys[key] = item.id
                passed_ids.append(item.id)
                db.add(Post(news_id=item.id, status=PostStatus.new))
                stats["passed"] += 1
        if reason:
            stats["rejected"][reason] += 1

    db.commit()  # спочатку БД, потім Redis: при збої в БД нічого не «запам'ятається»

    if pending:
        r.sadd(EVALUATED_KEY, *[i.id for i in pending])
        r.expire(EVALUATED_KEY, KEY_TTL)
    if passed_keys:
        r.sadd(CONTENT_KEY, *passed_keys.keys())
        r.expire(CONTENT_KEY, KEY_TTL)

    logger.info("Фільтрація: %s", stats)
    return stats


def reset_filter_state(r, include_content: bool = False) -> None:
    """Скидає пам'ять про перевірені новини (після зміни налаштувань фільтрів)."""
    r.delete(EVALUATED_KEY)
    if include_content:
        r.delete(CONTENT_KEY)

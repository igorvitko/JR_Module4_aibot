"""Парсер сайтів: RSS/Atom (через feedparser) і простий HTML (BeautifulSoup)."""
import logging
from datetime import datetime, timezone
from time import mktime
from urllib.parse import urljoin

import feedparser
import requests
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import NewsItem, Source, SourceType
from app.utils import make_hash

logger = logging.getLogger(__name__)

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; AIBotNewsParser/1.0)"}
TIMEOUT = 15
MAX_ITEMS = 30
MIN_TITLE_LEN = 15


def _clean_text(html: str, limit: int = 1000) -> str:
    text = BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True)
    return text[:limit]


def _entry_date(entry) -> datetime:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        return datetime.fromtimestamp(mktime(parsed), tz=timezone.utc)
    return datetime.now(timezone.utc)


def parse_rss(content: bytes, source_name: str) -> list[dict]:
    feed = feedparser.parse(content)
    items = []
    for entry in feed.entries[:MAX_ITEMS]:
        title = _clean_text(entry.get("title", ""), 500)
        if not title:
            continue
        summary = _clean_text(entry.get("summary") or entry.get("description") or "")
        items.append({
            "title": title,
            "url": entry.get("link"),
            "summary": summary,
            "source": source_name,
            "published_at": _entry_date(entry),
        })
    return items


def parse_html(content: bytes, base_url: str, source_name: str) -> list[dict]:
    """Запасний варіант для сторінок без RSS: шукаємо <article> або заголовки з посиланнями."""
    soup = BeautifulSoup(content, "html.parser")
    items, seen = [], set()

    def add(title: str, href: str, summary: str = ""):
        url = urljoin(base_url, href)
        title = " ".join(title.split())[:500]
        if len(title) < MIN_TITLE_LEN or url in seen or not url.startswith("http"):
            return
        seen.add(url)
        items.append({
            "title": title, "url": url, "summary": summary[:1000],
            "source": source_name, "published_at": datetime.now(timezone.utc),
        })

    for article in soup.find_all("article"):
        link = article.find("a", href=True)
        if not link:
            continue
        heading = article.find(["h1", "h2", "h3"])
        title = (heading or link).get_text(" ", strip=True)
        paragraph = article.find("p")
        add(title, link["href"], paragraph.get_text(" ", strip=True) if paragraph else "")

    if not items:
        for link in soup.select("h1 a[href], h2 a[href], h3 a[href]"):
            add(link.get_text(" ", strip=True), link["href"])

    return items[:MAX_ITEMS]


def fetch_site(source: Source) -> list[dict]:
    response = requests.get(source.url, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    items = parse_rss(response.content, source.name)
    if items:
        return items
    return parse_html(response.content, source.url, source.name)


def save_news(db: Session, items: list[dict], check_title: bool = True) -> int:
    """Зберігає нові новини, пропускає дублі. Повертає кількість доданих.

    check_title=False вимикає перевірку «той самий заголовок у тому ж джерелі»
    (для Telegram, де заголовки постів можуть повторюватися).
    """
    added = 0
    for item in items:
        news_id = make_hash(item["url"]) if item.get("url") else make_hash(item["title"])
        if db.get(NewsItem, news_id):
            continue
        if check_title:
            same_title = db.scalar(
                select(NewsItem.id).where(
                    NewsItem.title == item["title"], NewsItem.source == item["source"]
                )
            )
            if same_title:
                continue
        db.add(NewsItem(id=news_id, **item))
        db.flush()
        added += 1
    db.commit()
    return added


def parse_all_sites(db: Session) -> dict:
    """Обходить усі активні сайти. Помилка одного джерела не зупиняє інші."""
    sources = db.scalars(
        select(Source).where(Source.type == SourceType.site, Source.enabled.is_(True))
    ).all()
    stats = {"sources": len(sources), "found": 0, "added": 0, "errors": []}

    for source in sources:
        try:
            items = fetch_site(source)
            added = save_news(db, items)
            stats["found"] += len(items)
            stats["added"] += added
            logger.info("Сайт '%s': знайдено %d, нових %d", source.name, len(items), added)
        except Exception as exc:  # мережа, парсинг, БД
            db.rollback()
            stats["errors"].append({"source": source.name, "error": str(exc)})
            logger.error("Помилка парсингу '%s': %s", source.name, exc)
    return stats

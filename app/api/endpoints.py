from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Keyword, NewsItem, Post, Source, get_db

router = APIRouter(prefix="/api")


@router.get("/health", tags=["system"], summary="Перевірка стану сервісу")
def health(db: Session = Depends(get_db)):
    """Повертає статус сервісу та кількість записів у кожній таблиці."""

    def count(model):
        return db.scalar(select(func.count()).select_from(model))

    return {
        "status": "ok",
        "tables": {
            "sources": count(Source),
            "keywords": count(Keyword),
            "news_items": count(NewsItem),
            "posts": count(Post),
        },
    }

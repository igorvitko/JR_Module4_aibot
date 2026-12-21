import logging
import os
import re
from typing import Literal, Optional

from redis.exceptions import RedisError
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    FilterConfigIn, FilterConfigOut, GenerateRequest, GenerateResponse, KeywordCreate, KeywordOut, NewsItemOut,
    LogEntry, PostOut, SourceBase, SourceCreate, SourceOut,
    SourceUpdate, normalize_tg_username,
)
from app.news_parser.sites import parse_all_sites
from app.news_parser.telegram import parse_all_telegram
from app.models import Keyword, NewsItem, Post, PostStatus, Source, SourceType, get_db
from app.ai.generator import generate_for_post, generate_pending, generate_post_text
from app.ai.openai_client import (
    AIConfigError, AIContentError, AIError, AIQuotaError, AIRateLimitError,
)
from app.config import settings
from app.news_filter import get_filter_config, reset_filter_state, run_filter
from app.telegram.publisher import (
    AlreadyPublished, PublishContent, PublishError, PublishTransient,
    publish_pending, publish_single,
)
from app.tasks import run_pipeline
from app.utils import LOG_FILE, get_redis

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


def _post_out(p: Post) -> PostOut:
    return PostOut(
        id=p.id, news_id=p.news_id, news_title=p.news.title, news_url=p.news.url,
        source=p.news.source, generated_text=p.generated_text, published_at=p.published_at,
        status=p.status.value, error=p.error,
    )


# ---------- System ----------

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


# ---------- Sources ----------

def _get_source_or_404(db: Session, source_id: int) -> Source:
    source = db.get(Source, source_id)
    if not source:
        raise HTTPException(status_code=404, detail="Джерело не знайдено")
    return source


def _source_exists(db: Session, type_: SourceType, url: str, exclude_id: int | None = None) -> bool:
    stmt = select(Source.id).where(Source.type == type_, Source.url == url)
    if exclude_id is not None:
        stmt = stmt.where(Source.id != exclude_id)
    return db.scalar(stmt) is not None


@router.get("/sources/", response_model=list[SourceOut], tags=["sources"],
            summary="Список джерел")
def list_sources(
    type: Optional[SourceType] = Query(None, description="Фільтр за типом"),
    enabled: Optional[bool] = Query(None, description="Фільтр за активністю"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = select(Source).order_by(Source.id).offset(skip).limit(limit)
    if type is not None:
        stmt = stmt.where(Source.type == type)
    if enabled is not None:
        stmt = stmt.where(Source.enabled == enabled)
    return db.scalars(stmt).all()


@router.get("/sources/{source_id}", response_model=SourceOut, tags=["sources"],
            summary="Отримати джерело за id")
def get_source(source_id: int, db: Session = Depends(get_db)):
    return _get_source_or_404(db, source_id)


@router.post("/sources/", response_model=SourceOut, status_code=status.HTTP_201_CREATED,
             tags=["sources"], summary="Додати джерело")
def create_source(data: SourceCreate, db: Session = Depends(get_db)):
    """Додає сайт (URL або RSS) чи Telegram-канал (username, наприклад `@telegram`)."""
    if _source_exists(db, data.type, data.url):
        raise HTTPException(status_code=409, detail="Таке джерело вже існує")
    source = Source(**data.model_dump())
    db.add(source)
    db.commit()
    logger.info("Додано джерело id=%s type=%s url=%s", source.id, source.type.value, source.url)
    return source


@router.patch("/sources/{source_id}", response_model=SourceOut, tags=["sources"],
              summary="Редагувати джерело")
def update_source(source_id: int, data: SourceUpdate, db: Session = Depends(get_db)):
    """Часткове оновлення: передайте лише поля, які треба змінити."""
    source = _get_source_or_404(db, source_id)
    changes = data.model_dump(exclude_unset=True)

    # Перевіряємо підсумковий стан через ту саму валідацію, що й при створенні
    merged = {
        "type": source.type, "name": source.name,
        "url": source.url, "enabled": source.enabled, **changes,
    }
    try:
        validated = SourceBase(**merged)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    if _source_exists(db, validated.type, validated.url, exclude_id=source.id):
        raise HTTPException(status_code=409, detail="Таке джерело вже існує")

    for field in ("type", "name", "url", "enabled"):
        setattr(source, field, getattr(validated, field))
    db.commit()
    logger.info("Оновлено джерело id=%s: %s", source.id, list(changes))
    return source


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT,
               tags=["sources"], summary="Видалити джерело")
def delete_source(source_id: int, db: Session = Depends(get_db)):
    source = _get_source_or_404(db, source_id)
    db.delete(source)
    db.commit()
    logger.info("Видалено джерело id=%s", source_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Keywords ----------

def _get_keyword_or_404(db: Session, keyword_id: int) -> Keyword:
    keyword = db.get(Keyword, keyword_id)
    if not keyword:
        raise HTTPException(status_code=404, detail="Ключове слово не знайдено")
    return keyword


@router.get("/keywords/", response_model=list[KeywordOut], tags=["keywords"],
            summary="Список ключових слів")
def list_keywords(db: Session = Depends(get_db)):
    return db.scalars(select(Keyword).order_by(Keyword.id)).all()


@router.get("/keywords/{keyword_id}", response_model=KeywordOut, tags=["keywords"],
            summary="Отримати ключове слово за id")
def get_keyword(keyword_id: int, db: Session = Depends(get_db)):
    return _get_keyword_or_404(db, keyword_id)


@router.post("/keywords/", response_model=KeywordOut, status_code=status.HTTP_201_CREATED,
             tags=["keywords"], summary="Додати ключове слово")
def create_keyword(data: KeywordCreate, db: Session = Depends(get_db)):
    """Новини без жодного з ключових слів не потраплять до AI-генерації (день 6)."""
    if db.scalar(select(Keyword.id).where(Keyword.word == data.word)):
        raise HTTPException(status_code=409, detail="Таке слово вже існує")
    keyword = Keyword(word=data.word)
    db.add(keyword)
    db.commit()
    logger.info("Додано ключове слово id=%s word=%s", keyword.id, keyword.word)
    return keyword


@router.put("/keywords/{keyword_id}", response_model=KeywordOut, tags=["keywords"],
            summary="Редагувати ключове слово")
def update_keyword(keyword_id: int, data: KeywordCreate, db: Session = Depends(get_db)):
    keyword = _get_keyword_or_404(db, keyword_id)
    clash = db.scalar(select(Keyword.id).where(Keyword.word == data.word, Keyword.id != keyword_id))
    if clash:
        raise HTTPException(status_code=409, detail="Таке слово вже існує")
    keyword.word = data.word
    db.commit()
    logger.info("Оновлено ключове слово id=%s word=%s", keyword.id, keyword.word)
    return keyword


@router.delete("/keywords/{keyword_id}", status_code=status.HTTP_204_NO_CONTENT,
               tags=["keywords"], summary="Видалити ключове слово")
def delete_keyword(keyword_id: int, db: Session = Depends(get_db)):
    keyword = _get_keyword_or_404(db, keyword_id)
    db.delete(keyword)
    db.commit()
    logger.info("Видалено ключове слово id=%s", keyword_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- News & parsing ----------

@router.get("/news/", response_model=list[NewsItemOut], tags=["news"],
            summary="Список зібраних новин")
def list_news(
    source: Optional[str] = Query(None, description="Фільтр за назвою джерела"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = select(NewsItem).order_by(NewsItem.published_at.desc()).offset(skip).limit(limit)
    if source:
        stmt = stmt.where(NewsItem.source == source)
    return db.scalars(stmt).all()


@router.post("/parse/sites", tags=["news"], summary="Запустити парсинг сайтів вручну")
def run_site_parsing(db: Session = Depends(get_db)):
    """Обходить усі активні джерела типу `site`. З дня 5 це ж виконує Celery за розкладом."""
    return parse_all_sites(db)


@router.post("/parse/telegram", tags=["news"], summary="Запустити парсинг Telegram-каналів вручну")
def run_telegram_parsing(db: Session = Depends(get_db)):
    """Читає останні пости активних джерел типу `tg`. Потребує авторизованої сесії Telethon."""
    return parse_all_telegram(db)


# ---------- Filters ----------

@router.get("/filters/", response_model=FilterConfigOut, tags=["filters"],
            summary="Поточні налаштування фільтрів")
def get_filters(db: Session = Depends(get_db)):
    """Мова і джерела. Ключові слова керуються окремо через `/api/keywords/`."""
    return get_filter_config(db)


@router.put("/filters/", response_model=FilterConfigOut, tags=["filters"],
            summary="Змінити налаштування фільтрів")
def update_filters(data: FilterConfigIn, db: Session = Depends(get_db)):
    """Повністю замінює налаштування. Порожній список означає «без обмеження».

    Після зміни викличте `POST /api/filter/reset`, щоб відхилені раніше новини
    перевірилися за новими правилами.
    """
    config = get_filter_config(db)
    config.languages = data.languages
    config.include_sources = data.include_sources
    config.exclude_sources = data.exclude_sources
    db.commit()
    logger.info("Оновлено фільтри: %s", data.model_dump())
    return config


@router.post("/filter/run", tags=["filters"], summary="Запустити фільтрацію вручну")
def run_filtering(db: Session = Depends(get_db)):
    """Перевіряє нові новини: джерело → мова → ключові слова → дублі.
    Що пройшло, отримує пост зі статусом `new`."""
    try:
        return run_filter(db, get_redis())
    except RedisError as exc:
        raise HTTPException(status_code=503, detail=f"Redis недоступний: {exc}")


@router.post("/filter/reset", tags=["filters"], summary="Скинути пам'ять фільтра")
def reset_filtering(
    include_content: bool = Query(False, description="Також забути хеші змісту (дублі)"),
):
    """Після зміни фільтрів: відхилені раніше новини будуть перевірені знову."""
    try:
        reset_filter_state(get_redis(), include_content)
    except RedisError as exc:
        raise HTTPException(status_code=503, detail=f"Redis недоступний: {exc}")
    return {"status": "reset", "include_content": include_content}


# ---------- Posts ----------

@router.get("/posts/", response_model=list[PostOut], tags=["posts"], summary="Історія постів")
def list_posts(
    status: Optional[PostStatus] = Query(None, description="Фільтр за статусом"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = select(Post).order_by(Post.id.desc()).offset(skip).limit(limit)
    if status is not None:
        stmt = stmt.where(Post.status == status)
    return [_post_out(p) for p in db.scalars(stmt).all()]


@router.get("/posts/{post_id}", response_model=PostOut, tags=["posts"],
            summary="Отримати пост за id")
def get_post(post_id: int, db: Session = Depends(get_db)):
    post = db.get(Post, post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Пост не знайдено")
    return _post_out(post)


# ---------- Generation ----------

def _ai_http_error(exc: AIError) -> HTTPException:
    if isinstance(exc, AIRateLimitError):
        code = 429
    elif isinstance(exc, AIQuotaError):
        code = 402
    elif isinstance(exc, AIContentError):
        code = 422
    else:  # недоступність, ключ, конфігурація
        code = 503
    return HTTPException(status_code=code, detail=str(exc))


@router.post("/generate/", response_model=GenerateResponse, tags=["generate"],
             summary="Протестувати генерацію посту (без збереження)")
def generate_test(data: GenerateRequest):
    """Передайте заголовок і опис — отримайте пост. Нічого не зберігається в БД."""
    try:
        text = generate_post_text(data.title, data.summary, data.text, data.url)
    except AIError as exc:
        raise _ai_http_error(exc)
    return GenerateResponse(generated_text=text, model=settings.OPENAI_MODEL)


@router.post("/generate/pending", tags=["generate"],
             summary="Згенерувати тексти для постів зі статусом new")
def generate_pending_posts(limit: int = Query(10, ge=1, le=50), db: Session = Depends(get_db)):
    """Бере до `limit` постів `new`, генерує текст, ставить статус `generated`.
    При тимчасовій помилці (rate limit, недоступність) зупиняється й повертає її в `error`."""
    return generate_pending(db, limit)


@router.post("/posts/{post_id}/generate", response_model=PostOut, tags=["generate"],
             summary="Згенерувати (або перегенерувати) текст для одного посту")
def generate_one(post_id: int, db: Session = Depends(get_db)):
    post = db.get(Post, post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Пост не знайдено")
    if post.status == PostStatus.published:
        raise HTTPException(status_code=409, detail="Пост уже опубліковано")
    try:
        generate_for_post(db, post)
    except AIError as exc:
        raise _ai_http_error(exc)
    return _post_out(post)


# ---------- Publishing ----------

@router.post("/publish/pending", tags=["publish"],
             summary="Опублікувати пости зі статусом generated")
def publish_pending_posts(limit: int = Query(5, ge=1, le=20), db: Session = Depends(get_db)):
    """Публікує до `limit` постів у канал `TG_CHANNEL`. Між постами є пауза.
    При тимчасовій помилці (FloodWait) зупиняється й повертає її в `error`."""
    return publish_pending(db, limit)


@router.post("/posts/{post_id}/publish", response_model=PostOut, tags=["publish"],
             summary="Опублікувати один пост (також повторна спроба для failed)")
def publish_one(post_id: int, db: Session = Depends(get_db)):
    post = db.get(Post, post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Пост не знайдено")
    try:
        publish_single(db, post)
    except AlreadyPublished as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except PublishTransient as exc:
        raise HTTPException(status_code=429, detail=f"{exc} (повторіть через {exc.retry_after} с)")
    except PublishContent as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except PublishError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    return _post_out(post)


# ---------- Logs ----------

LOG_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} [\d:,]+) \| (\w+)\s*\| ([\w.]+) \| (.*)$")
LOG_TAIL_BYTES = 2_000_000


@router.get("/logs/errors", response_model=list[LogEntry], tags=["logs"],
            summary="Останні помилки з логу")
def error_logs(
    level: Literal["ERROR", "WARNING"] = Query("ERROR", description="ERROR — лише помилки; WARNING — також попередження"),
    limit: int = Query(50, ge=1, le=500),
):
    """Читає `logs/app.log` і повертає найновіші записи (спочатку свіжі)."""
    if not os.path.exists(LOG_FILE):
        return []
    wanted = {"ERROR", "CRITICAL"} | ({"WARNING"} if level == "WARNING" else set())
    with open(LOG_FILE, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        fh.seek(max(0, fh.tell() - LOG_TAIL_BYTES))
        lines = fh.read().decode("utf-8", errors="replace").splitlines()
    entries = []
    for line in reversed(lines):
        m = LOG_LINE.match(line)
        if m and m.group(2) in wanted:
            entries.append(LogEntry(time=m.group(1), level=m.group(2),
                                    logger=m.group(3), message=m.group(4)))
            if len(entries) >= limit:
                break
    return entries


# ---------- Pipeline & stats ----------

@router.post("/pipeline/run", tags=["pipeline"], summary="Запустити повний пайплайн зараз")
def run_pipeline_now():
    """Ставить у чергу ланцюжок: парсинг → фільтр → AI → публікація.
    Потрібні запущені Redis і Celery-воркер; хід виконання видно в логах воркера."""
    try:
        result = run_pipeline.apply_async(retry=False)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Не вдалося поставити задачу в чергу (перевірте Redis): {exc}",
        )
    return {"status": "queued", "task_id": result.id}


@router.get("/stats", tags=["pipeline"], summary="Зведення по новинах і постах")
def stats(db: Session = Depends(get_db)):
    """Скільки новин зібрано і скільки постів у кожному статусі."""
    by_status = {st.value: 0 for st in PostStatus}
    for status_, count in db.execute(select(Post.status, func.count()).group_by(Post.status)):
        by_status[status_.value] = count
    return {
        "news": db.scalar(select(func.count()).select_from(NewsItem)),
        "sources_enabled": db.scalar(
            select(func.count()).select_from(Source).where(Source.enabled.is_(True))
        ),
        "posts": by_status,
    }

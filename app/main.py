import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.endpoints import router
from app.models import init_db
from app.utils import setup_logging

setup_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    logger.info("База даних ініціалізована, сервіс запущено")
    yield


TAGS = [
    {"name": "sources", "description": "Джерела новин: сайти (URL/RSS) і Telegram-канали. CRUD."},
    {"name": "keywords", "description": "Ключові слова для відбору новин. CRUD."},
    {"name": "filters", "description": "Фільтри за мовою і джерелами; ручний запуск фільтрації."},
    {"name": "news", "description": "Зібрані новини та ручний запуск парсингу."},
    {"name": "generate", "description": "AI-генерація постів (тест без збереження, пакетна, для одного поста)."},
    {"name": "publish", "description": "Публікація постів у Telegram-канал."},
    {"name": "posts", "description": "Історія постів і їхні статуси: new, generated, published, failed."},
    {"name": "pipeline", "description": "Запуск повного ланцюжка та зведена статистика."},
    {"name": "logs", "description": "Журнал помилок і попереджень."},
    {"name": "system", "description": "Службові ендпоінти."},
]

app = FastAPI(
    title="AI Telegram Post Generator",
    description="Збір новин, AI-генерація та публікація постів у Telegram",
    version="1.0.0",
    openapi_tags=TAGS,
    lifespan=lifespan,
)
app.include_router(router)

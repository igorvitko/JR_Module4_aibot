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


app = FastAPI(
    title="AI Telegram Post Generator",
    description="Збір новин, AI-генерація та публікація постів у Telegram",
    version="0.1.0",
    lifespan=lifespan,
)
app.include_router(router)

# AI-генератор постів для Telegram

Сервіс автоматизує новинний Telegram-канал: збирає новини з сайтів і публічних Telegram-каналів,
відфільтровує нерелевантні та дублікати, генерує яскраві короткі пости за допомогою AI
(OpenAI GPT або Gemini) і публікує їх у канал за розкладом. Усім керують через REST API
(Swagger на `/docs`).

публічний Telegram-канал -- t.me/actual_ainews


## Можливості

- Парсинг сайтів (RSS, запасний варіант — HTML) і публічних Telegram-каналів (Telethon).
- Фільтрація за ключовими словами, мовою та джерелами; виключення дублів між джерелами (Redis).
- AI-генерація поста: емодзі, короткий опис, call to action, посилання на джерело; повтори з паузою
  при rate limit і недоступності сервісу.
- Публікація через Telethon з перевіркою «вже опубліковано» (БД + Redis) і логуванням помилок.
- Повний ланцюжок `парсинг → фільтр → AI → публікація` у Celery за розкладом (Celery Beat, кожні 30 хв).
- REST API для джерел, ключових слів, фільтрів, історії постів і журналу помилок.

## Як це працює

```
 Celery Beat (кожні 60 хв)
        │
        ▼
  run_pipeline ──► parse_sites ─► parse_telegram ─► filter_news ─► generate_posts ─► publish_posts
                       │               │                 │                │                │
                   NewsItem        NewsItem          Post: new        Post:            Post:
                  (без дублів)   (raw_text)        (пройшли фільтри)  generated      published / failed
```

**Статуси поста:** `new` (пройшов фільтри) → `generated` (є текст від AI) → `published` / `failed`.
При тимчасових збоях (rate limit, FloodWait) пост лишається у своєму статусі й обробляється
наступним запуском; `failed` ставиться лише коли проблема саме в цьому пості.

## Структура проєкту

```
aibot/
├── app/
│   ├── main.py                # FastAPI, Swagger, ініціалізація БД
│   ├── api/
│   │   ├── endpoints.py       # усі REST-ендпоінти
│   │   └── schemas.py         # Pydantic-схеми
│   ├── news_parser/
│   │   ├── sites.py           # парсер сайтів (RSS/HTML) + збереження без дублів
│   │   └── telegram.py        # парсер Telegram-каналів (Telethon)
│   ├── ai/
│   │   ├── openai_client.py   # клієнт OpenAI-сумісного API, повтори, типи помилок
│   │   └── generator.py       # промпт і генерація постів
│   ├── telegram/
│   │   ├── bot.py             # спільний Telethon-клієнт, авторизація
│   │   └── publisher.py       # публікація в канал
│   ├── news_filter.py         # фільтри: джерело, мова, ключові слова, дублі
│   ├── tasks.py               # Celery-таски та ланцюжок (pipeline)
│   ├── models.py              # NewsItem, Post, Source, Keyword, FilterConfig
│   ├── config.py              # налаштування з .env
│   └── utils.py               # логування, хеші, Redis-клієнт
├── celery_worker.py           # Celery-додаток і розклад Beat
├── tests/                     # pytest (18 тестів, у т.ч. наскрізний)
├── Dockerfile, docker-compose.yml
├── requirements.txt, requirements-dev.txt
├── CHECKLIST.md               # чек-ліст реалізації
└── .env.example
```

## Технології

Python 3.12+, FastAPI, SQLAlchemy 2 (SQLite), Celery + Redis, Telethon, OpenAI API (або Gemini
через OpenAI-сумісний endpoint), feedparser, BeautifulSoup, langdetect, pytest.

## Швидкий старт (локально, Windows PowerShell)

### 1. Що потрібно підготувати

- Python 3.12+ і Docker (для Redis).
- `api_id` та `api_hash` з https://my.telegram.org → _API development tools_.
- Telegram-канал, де ваш акаунт — адміністратор із правом публікувати.
- Ключ OpenAI (https://platform.openai.com) або Gemini (https://aistudio.google.com/apikey).

### 2. Встановлення

```powershell
git clone <посилання-на-репозиторій>
cd aibot
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Якщо PowerShell забороняє активацію: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
На Linux/macOS: `source .venv/bin/activate` і `cp .env.example .env`.

### 3. Налаштування `.env`

Мінімально заповніть: `TG_API_ID`, `TG_API_HASH`, `TG_CHANNEL`, `OPENAI_API_KEY`.
Повний перелік — у розділі «Налаштування» нижче.

### 4. Redis

```powershell
docker compose up -d
```

### 5. Одноразова авторизація в Telegram

```powershell
python -m app.telegram.bot
```

Введіть номер телефону **особистого акаунта** (`+380...`), код із Telegram і пароль 2FA, якщо він є.
Токен бота не підходить: боти не можуть читати історію каналів. Файл `*.session` дає доступ
до акаунта — не публікуйте його (він у `.gitignore`).

### 6. Запуск (три термінали, у кожному активуйте `.venv`)

```powershell
uvicorn app.main:app --reload                                    # API
celery -A celery_worker worker --loglevel=info --pool=solo       # воркер
celery -A celery_worker beat --loglevel=info                     # планувальник
```

`--pool=solo` обов'язковий на Windows. Swagger: http://127.0.0.1:8000/docs

## Запуск у Docker (API + воркер + Beat + Redis)

```powershell
copy .env.example .env            # заповніть .env
docker compose --profile app build
docker compose --profile app run --rm api python -m app.telegram.bot   # одноразова авторизація
docker compose --profile app up -d
```

Дані (БД, сесія Telegram, логи) зберігаються в томі `aibot_data`. Сесію контейнерів створюйте
командою вище: файл `.session` із локальної папки в контейнер не потрапляє.
Логи: `docker compose --profile app logs -f worker`.
Повне очищення: `docker compose --profile app down -v`.
Без профілю `app` команда `docker compose up -d` запускає лише Redis (зручно для локальної розробки).

## Налаштування (`.env`)

| Змінна | За замовчуванням | Призначення |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./aibot.db` | БД (для PostgreSQL потрібен драйвер, напр. `psycopg2-binary`) |
| `REDIS_URL` | `redis://localhost:6379/0` | брокер Celery, кеш фільтра, блокування |
| `PARSE_INTERVAL_MINUTES` | `30` | інтервал запуску пайплайна |
| `AUTO_PUBLISH` | `true` | `false` — зупинятися після генерації (ручна публікація) |
| `GENERATE_BATCH_SIZE` / `PUBLISH_BATCH_SIZE` | `10` / `5` | розміри пакетів за один запуск |
| `PUBLISH_DELAY_SECONDS` | `3` | пауза між постами |
| `TG_API_ID`, `TG_API_HASH` | — | дані з my.telegram.org |
| `TG_SESSION_NAME` | `aibot_session` | ім'я файлу сесії |
| `TG_CHANNEL` | — | `@username` або числовий id каналу публікації |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | —, `gpt-4o-mini` | ключ і модель |
| `OPENAI_BASE_URL` | порожньо | інший OpenAI-сумісний API, напр. Gemini: `https://generativelanguage.googleapis.com/v1beta/openai/` |
| `AI_TIMEOUT`, `AI_REASONING_EFFORT` | `90`, порожньо | таймаут; для Gemini можна `low` |
| `POST_LANGUAGE` | `українська` | мова згенерованих постів |
| `LOG_LEVEL`, `LOG_FILE` | `INFO`, `logs/app.log` | логування |

## Приклади API

Основа: `http://127.0.0.1:8000`. У PowerShell замість `curl` використовуйте `curl.exe` і екрануйте лапки
(або просто Swagger — `/docs`).

**Джерела** (`/api/sources/`, CRUD):
```bash
curl -X POST http://127.0.0.1:8000/api/sources/ -H "Content-Type: application/json" \
  -d '{"type":"site","name":"BBC News","url":"https://feeds.bbci.co.uk/news/rss.xml"}'
curl -X POST http://127.0.0.1:8000/api/sources/ -H "Content-Type: application/json" \
  -d '{"type":"tg","name":"Telegram News","url":"@telegram"}'
curl "http://127.0.0.1:8000/api/sources/?type=tg&enabled=true"
curl -X PATCH http://127.0.0.1:8000/api/sources/1 -H "Content-Type: application/json" -d '{"enabled":false}'
curl -X DELETE http://127.0.0.1:8000/api/sources/1
```

**Ключові слова** (`/api/keywords/`, CRUD; без слів фільтр за ключовими словами вимкнений):
```bash
curl -X POST http://127.0.0.1:8000/api/keywords/ -H "Content-Type: application/json" -d '{"word":"python"}'
curl http://127.0.0.1:8000/api/keywords/
curl -X PUT http://127.0.0.1:8000/api/keywords/1 -H "Content-Type: application/json" -d '{"word":"ai"}'
curl -X DELETE http://127.0.0.1:8000/api/keywords/1
```

**Фільтри** (мова та джерела; порожній список = без обмеження):
```bash
curl -X PUT http://127.0.0.1:8000/api/filters/ -H "Content-Type: application/json" \
  -d '{"languages":["uk","en"],"include_sources":[],"exclude_sources":["Spam Site"]}'
curl -X POST http://127.0.0.1:8000/api/filter/run           # перевірити нові новини зараз
curl -X POST http://127.0.0.1:8000/api/filter/reset         # перевірити відхилені знову (після зміни фільтрів)
```

**Новини та парсинг вручну:**
```bash
curl -X POST http://127.0.0.1:8000/api/parse/sites
curl -X POST http://127.0.0.1:8000/api/parse/telegram
curl "http://127.0.0.1:8000/api/news/?limit=20"
```

**Генерація:**
```bash
curl -X POST http://127.0.0.1:8000/api/generate/ -H "Content-Type: application/json" \
  -d '{"title":"Python 3.13 вийшов","summary":"Новий JIT і покращений REPL","url":"https://example.com/p"}'
curl -X POST "http://127.0.0.1:8000/api/generate/pending?limit=5"   # для постів зі статусом new
curl -X POST http://127.0.0.1:8000/api/posts/1/generate              # (пере)генерація одного
```

**Публікація та історія:**
```bash
curl -X POST "http://127.0.0.1:8000/api/publish/pending?limit=3"
curl -X POST http://127.0.0.1:8000/api/posts/1/publish
curl "http://127.0.0.1:8000/api/posts/?status=published&limit=20"
curl http://127.0.0.1:8000/api/posts/1
```

**Пайплайн, статистика, помилки:**
```bash
curl -X POST http://127.0.0.1:8000/api/pipeline/run      # весь ланцюжок зараз (потрібні Redis і воркер)
curl http://127.0.0.1:8000/api/stats
curl "http://127.0.0.1:8000/api/logs/errors?level=WARNING&limit=50"
curl http://127.0.0.1:8000/api/health
```

## Фільтри та дедуплікація

Новина проходить перевірки по черзі, перша, що спрацювала, її відхиляє:
1. **Джерело** — `include_sources` / `exclude_sources`.
2. **Мова** — визначається автоматично (`langdetect`); якщо визначити не вдалося, новина проходить далі.
3. **Ключові слова** — збіг із початку слова («закон» знайде «законопроєкт»). Слова до 4 символів (ШІ, AI, GPT)
   шукаються лише цілком, щоб «ші» не знаходило «шість». Фраза з пробілами має збігатися підряд.
   Достатньо збігу з будь-яким одним ключовим словом.
4. **Дублі** — за нормалізованим заголовком, у тому числі між різними джерелами (Redis); раніше — за хешем URL
   під час збереження.

Кожна новина перевіряється один раз; після зміни фільтрів викличте `POST /api/filter/reset`.

## Тести

```powershell
pip install -r requirements-dev.txt
pytest -q
```

18 тестів на тимчасовій БД без реальних Telegram, OpenAI і Redis: CRUD, парсери, фільтри, повтори AI,
публікація, захист від дублів і наскрізний прогін усього ланцюжка.

## Усунення проблем

| Симптом | Причина / рішення |
|---|---|
| `struct.error: 'i' format requires...` при авторизації | у `TG_API_ID` не коротке число з my.telegram.org |
| `API access for bot users is restricted` | сесію створено токеном бота; видаліть `*.session` і увійдіть за номером телефону |
| `Redis transport requires redis-py versions 6.1.0 or later` | встановіть залежності з `requirements.txt` (версії зафіксовано) |
| `database is locked` | файл сесії зайнятий іншим процесом; повторіть через кілька секунд |
| `422` від `/api/generate/` | перевірте `OPENAI_MODEL` і `OPENAI_BASE_URL`; деталі — у `/api/logs/errors` |
| `402` | закінчився баланс/квота AI-сервісу |
| Немає прав публікувати | акаунт має бути адміністратором каналу з правом постингу |

## Обмеження

- SQLite підходить для одного вузла; для продакшену замініть `DATABASE_URL` на PostgreSQL.
- Автоматична публікація йде від імені вашого користувацького акаунта (Telethon).


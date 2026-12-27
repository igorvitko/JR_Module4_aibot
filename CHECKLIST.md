# Чек-ліст реалізації

## Функціональність за ТЗ (розділ 5)

| № | Функція | URL / команда | Методи | Стан | Де реалізовано |
|---|---|---|---|---|---|
| 1 | Збір новин (сайти) | Celery Beat | — | ✅ | `news_parser/sites.py`, `tasks.parse_sites` |
| 2 | Збір новин (Telegram) | Celery Beat | — | ✅ | `news_parser/telegram.py`, `tasks.parse_telegram` |
| 3 | Фільтрація новин | — | — | ✅ | `news_filter.py` (Python, Redis) |
| 4 | AI-генерація постів | Celery Task | — | ✅ | `ai/generator.py`, `ai/openai_client.py`, `tasks.generate_posts` |
| 5 | Публікація в Telegram | Celery Task | — | ✅ | `telegram/publisher.py`, `tasks.publish_posts` |
| 6 | API-керування джерелами | `/api/sources/` | CRUD | ✅ | `api/endpoints.py` |
| 7 | API-фільтри | `/api/keywords/` | CRUD | ✅ | `api/endpoints.py` (+ `/api/filters/`) |
| 8 | Історія постів | `/api/posts/` | GET | ✅ | `api/endpoints.py` |
| 9 | Ручна генерація | `/api/generate/` | POST | ✅ | `api/endpoints.py` |
| 10 | Документація API | `/docs/` | GET | ✅ | FastAPI Swagger, теги й описи |
| 11 | Логування | — | — | ✅ | `utils.py` (консоль + `logs/app.log`), `/api/logs/errors` |

## Функціональні блоки (розділ 2)

- [x] **1. Збір новин:** сайти й Telegram-канали, окремий парсер для кожного типу, розклад кожні 30 хв (Celery Beat); поля `title`, `url`, `summary`, `source`, `published_at`.
- [x] **2. Черга завдань:** Celery + Redis; ланцюжок парсинг → фільтр → генерація → публікація; кожна важка операція — окрема таска; повтори при збоях.
- [x] **3. AI-генерація:** OpenAI GPT / Gemini через публічний API; промпт за ТЗ (короткий опис, емодзі, call to action); обробка rate limit і недоступності (повтори з паузою); ручний тест через `POST /api/generate/`.
- [x] **4. Фільтрація:** за ключовими словами, мовою, джерелом; гнучкі налаштування через API; виключення дублів за URL, заголовком і змістом.
- [x] **5. Публікація через Telethon:** надсилання згенерованого поста в канал; перевірка «вже опубліковано»; логування успіхів і помилок.
- [x] **6. Адмін-панель через API:** CRUD джерел і ключових слів, фільтри, історія постів, журнал помилок.
- [x] **7. Swagger:** `/docs` — новини, генерація, публікація, джерела, фільтри.

## Моделі даних (розділ 3)

- [x] `NewsItem`: id (хеш), title, url, summary, source, published_at, raw_text
- [x] `Post`: id, news_id, generated_text, published_at, status (new/generated/published/failed) + `error`
- [x] `Source`: id, type (site/tg), name, url (або username), enabled
- [x] `Keyword`: id, word
- [x] додатково `FilterConfig` — мова та джерела фільтрів

## Вимоги до здачі (розділ 6)

- [x] Код проєкту, структура за ТЗ
- [x] `README.md`: опис, структура, інструкція запуску, приклади запитів
- [x] `docker-compose.yml` + `Dockerfile` (за бажанням)
- [x] Тести (pytest)
- [ ] Демонстраційний канал / скрінкаст (за бажанням) — додайте посилання в README


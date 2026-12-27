import time
from openai import OpenAI
from app.config import settings

c = OpenAI(api_key=settings.OPENAI_API_KEY,
           base_url=settings.OPENAI_BASE_URL or None, timeout=120)
t = time.time()
try:
    r = c.chat.completions.create(
        model=settings.OPENAI_MODEL,
        messages=[{"role": "user", "content": "Скажи привіт одним словом"}],
        max_tokens=2000,
    )
    print(r.choices[0].message.content, f"{time.time() - t:.1f} с")
except Exception as e:
    print(type(e).__name__, e, f"{time.time() - t:.1f} с")

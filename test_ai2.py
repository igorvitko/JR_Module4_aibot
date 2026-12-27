import sys
import time
from openai import OpenAI
from app.config import settings

c = OpenAI(api_key=settings.OPENAI_API_KEY,
           base_url=settings.OPENAI_BASE_URL or None, timeout=300)


def timed(label, fn):
    t = time.time()
    try:
        result = fn()
        print(f"{label}: OK, {time.time() - t:.1f} с", result)
    except Exception as e:
        print(f"{label}: {type(e).__name__}, {time.time() - t:.1f} с")


timed("список моделей", lambda: f"({len(list(c.models.list()))} шт.)")

for model in sys.argv[1:] or [settings.OPENAI_MODEL]:
    for effort in (None, "low"):
        extra = {"reasoning_effort": effort} if effort else {}
        timed(
            f"{model}, effort={effort}",
            lambda: c.chat.completions.create(
                model=model,
                messages=[
                    {"role": "user", "content": "Скажи привіт одним словом"}],
                max_tokens=2000,
                **extra,
            ).choices[0].message.content,
        )

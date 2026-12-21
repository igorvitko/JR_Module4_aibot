from celery_worker import celery_app
from app.ai import openai_client as oc
from app.config import settings
from app.tasks import PIPELINE_LOCK_KEY, build_pipeline, run_pipeline

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>
<item><title>Python 3.14 beta released with new features</title><link>http://x/1</link><description>python news</description></item>
<item><title>Python library gets a major update this week</title><link>http://x/2</link><description>python update</description></item>
<item><title>Weather is sunny across the whole country today</title><link>http://x/3</link><description>weather</description></item>
</channel></rss>""".encode()


class FakeResponse:
    content = RSS

    def raise_for_status(self):
        pass


def test_full_pipeline_end_to_end(client, redis_fake, tg, monkeypatch):
    monkeypatch.setattr("app.news_parser.sites.requests.get", lambda *a, **k: FakeResponse())
    monkeypatch.setattr(oc, "chat", lambda system, user, max_tokens=500: "🔥 Згенерований пост")
    monkeypatch.setitem(celery_app.conf, "task_always_eager", True)
    monkeypatch.setitem(celery_app.conf, "task_eager_propagates", True)

    client.post("/api/sources/", json={"type": "site", "name": "Site", "url": "http://site.com/rss"})
    client.post("/api/keywords/", json={"word": "python"})

    assert run_pipeline.apply().get()["status"] == "started"

    stats = client.get("/api/stats").json()
    assert stats["news"] == 3                       # зібрано
    assert stats["posts"]["published"] == 2         # пройшли фільтр за ключовим словом
    assert len(tg.sent) == 2
    assert all("Згенерований пост" in m["text"] for m in tg.sent)
    assert not redis_fake.exists(PIPELINE_LOCK_KEY)  # блокування знято

    run_pipeline.apply()                             # другий запуск нічого не дублює
    assert len(tg.sent) == 2


def test_pipeline_skips_when_already_running(redis_fake):
    redis_fake.set(PIPELINE_LOCK_KEY, "1")
    assert run_pipeline.apply().get()["status"] == "skipped"


def test_pipeline_steps_and_auto_publish_switch(monkeypatch):
    names = [sig.task for sig in build_pipeline().tasks]
    assert names == [
        "app.tasks.parse_sites", "app.tasks.parse_telegram", "app.tasks.filter_news",
        "app.tasks.generate_posts", "app.tasks.publish_posts", "app.tasks.release_pipeline_lock",
    ]
    monkeypatch.setattr(settings, "AUTO_PUBLISH", False)
    assert "app.tasks.publish_posts" not in [sig.task for sig in build_pipeline().tasks]

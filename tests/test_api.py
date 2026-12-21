def test_sources_crud(client):
    body = {"type": "site", "name": "BBC", "url": "https://example.com/rss.xml"}
    created = client.post("/api/sources/", json=body)
    assert created.status_code == 201
    sid = created.json()["id"]

    assert client.post("/api/sources/", json=body).status_code == 409       # дубль
    assert client.post("/api/sources/", json={**body, "url": "bad"}).status_code == 422

    patched = client.patch(f"/api/sources/{sid}", json={"enabled": False})
    assert patched.json()["enabled"] is False

    assert client.delete(f"/api/sources/{sid}").status_code == 204
    assert client.get(f"/api/sources/{sid}").status_code == 404


def test_telegram_source_normalized(client):
    r = client.post("/api/sources/", json={"type": "tg", "name": "TG", "url": "https://t.me/telegram"})
    assert r.status_code == 201
    assert r.json()["url"] == "telegram"


def test_keywords_normalized_and_unique(client):
    assert client.post("/api/keywords/", json={"word": "  Python "}).json()["word"] == "python"
    assert client.post("/api/keywords/", json={"word": "PYTHON"}).status_code == 409
    assert client.post("/api/keywords/", json={"word": "   "}).status_code == 422


def test_stats_empty(client):
    data = client.get("/api/stats").json()
    assert data["news"] == 0
    assert data["posts"] == {"new": 0, "generated": 0, "published": 0, "failed": 0}

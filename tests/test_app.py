import os
import tempfile
from datetime import datetime, timedelta

import pytest

os.environ["DATABASE_PATH"] = ":memory:"

from app import app
from shortener import generate_short_code


@pytest.fixture
def client():
    app.config["TESTING"] = True
    db_fd, db_path = tempfile.mkstemp()
    app.config["DATABASE_PATH"] = db_path

    from database import init_db
    with app.app_context():
        init_db(db_path)

    with app.test_client() as client:
        yield client

    os.close(db_fd)
    os.unlink(db_path)


def test_short_code_deterministic():
    code1 = generate_short_code("https://example.com")
    code2 = generate_short_code("https://example.com")
    assert code1 == code2


def test_short_code_length():
    code = generate_short_code("https://example.com")
    assert len(code) == 8


def test_short_code_alphanumeric():
    code = generate_short_code("https://example.com/some/path?q=1")
    assert code.isalnum()


def test_different_urls_different_codes():
    code1 = generate_short_code("https://example.com/a")
    code2 = generate_short_code("https://example.com/b")
    assert code1 != code2


def test_shorten_valid_url(client):
    resp = client.post("/api/shorten", json={"url": "https://example.com"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert "short_url" in data
    assert "short_code" in data
    assert len(data["short_code"]) == 8
    assert data["is_new"] is True


def test_shorten_same_url_twice(client):
    url = "https://example.com/test"
    resp1 = client.post("/api/shorten", json={"url": url})
    resp2 = client.post("/api/shorten", json={"url": url})
    data1 = resp1.get_json()
    data2 = resp2.get_json()
    assert data1["short_code"] == data2["short_code"]
    assert data2["is_new"] is False


def test_shorten_missing_url(client):
    resp = client.post("/api/shorten", json={"url": ""})
    assert resp.status_code == 400


def test_shorten_invalid_url(client):
    resp = client.post("/api/shorten", json={"url": "ftp://files.example.com"})
    assert resp.status_code == 400


def test_shorten_no_scheme(client):
    resp = client.post("/api/shorten", json={"url": "example.com"})
    assert resp.status_code == 400


def test_shorten_bad_ttl(client):
    resp = client.post("/api/shorten", json={"url": "https://example.com", "ttl_hours": -1})
    assert resp.status_code == 400


def test_shorten_not_json(client):
    resp = client.post("/api/shorten", data="not json")
    assert resp.status_code == 400


def test_redirect(client):
    url = "https://example.com/redirect-test"
    resp = client.post("/api/shorten", json={"url": url})
    code = resp.get_json()["short_code"]

    resp = client.get(f"/{code}")
    assert resp.status_code == 302
    assert resp.headers["Location"] == url


def test_click_count_increments(client):
    url = "https://example.com/click-test"
    resp = client.post("/api/shorten", json={"url": url})
    code = resp.get_json()["short_code"]

    client.get(f"/{code}")
    client.get(f"/{code}")
    client.get(f"/{code}")

    stats = client.get(f"/api/stats/{code}").get_json()
    assert stats["click_count"] == 3


def test_stats_endpoint(client):
    url = "https://example.com/stats-test"
    resp = client.post("/api/shorten", json={"url": url})
    code = resp.get_json()["short_code"]

    stats = client.get(f"/api/stats/{code}")
    assert stats.status_code == 200
    data = stats.get_json()
    assert data["original_url"] == url
    assert data["click_count"] == 0
    assert data["is_expired"] is False


def test_stats_not_found(client):
    resp = client.get("/api/stats/notacode")
    assert resp.status_code == 404


def test_redirect_not_found(client):
    resp = client.get("/notacode")
    assert resp.status_code == 404


def test_expired_link(client):
    url = "https://example.com/expire-test"
    resp = client.post("/api/shorten", json={"url": url, "ttl_hours": 0.0001})
    code = resp.get_json()["short_code"]

    import time
    time.sleep(0.5)

    with app.app_context():
        from database import get_db
        db = get_db(app.config["DATABASE_PATH"])
        db.execute(
            "UPDATE urls SET expires_at = ? WHERE short_code = ?",
            (datetime.utcnow() - timedelta(seconds=10), code),
        )
        db.commit()

    resp = client.get(f"/{code}")
    assert resp.status_code == 410


def test_homepage_loads(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"URL Shortener" in resp.data

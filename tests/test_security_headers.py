"""資安紀錄 S-18（安全標頭）、S-19（API 說明頁預設關閉）的測試。"""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import SECURITY_HEADERS, create_app
from tests.conftest import TEST_SECRET

HTML = {"accept": "text/html"}


@pytest.mark.parametrize("path", ["/login", "/healthz", "/metrics", "/no-such-page", "/customers"])
def test_security_headers_on_every_response(client, path):
    """網頁、JSON、指標、404、要登入被導走的，都要帶。"""
    r = client.get(path, headers=HTML, follow_redirects=False)
    for name, value in SECURITY_HEADERS.items():
        assert r.headers.get(name) == value, (path, name)


def test_frame_blocked_values(client):
    r = client.get("/login")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]


def test_headers_on_403_and_csrf_failure(client):
    r = client.post("/login", data={"email": "a@example.com", "password": "x", "csrf_token": "bad"}, headers=HTML)
    assert r.status_code == 403 and r.headers["X-Frame-Options"] == "DENY"


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_docs_off_by_default(client, path):
    assert client.get(path).status_code == 404


def test_docs_can_be_turned_on():
    settings = Settings(_env_file=None, database_url="sqlite://", log_level="WARNING",
                        secret_key=TEST_SECRET, enable_docs=True)
    with TestClient(create_app(settings)) as c:
        assert c.get("/docs").status_code == 200
        assert c.get("/openapi.json").status_code == 200


def test_default_setting_is_off():
    assert Settings(_env_file=None, database_url="sqlite://").enable_docs is False

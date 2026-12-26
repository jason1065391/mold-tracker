"""設定的測試：確認密碼不會外洩、連線網址組得對。"""

import pytest
from pydantic import ValidationError

from app.config import Settings


def test_builds_postgres_url_and_escapes_password():
    s = Settings(_env_file=None, db_password="p@ss:w/rd%", db_host="db", db_port=5433)
    url = s.sqlalchemy_url()
    assert url.drivername == "postgresql+psycopg"
    assert url.host == "db" and url.port == 5433
    # 密碼原樣保留，轉成字串時會自動編碼，不會把 @ : / 誤認成網址的一部分
    assert url.password == "p@ss:w/rd%"
    assert "p%40ss%3Aw%2Frd%25" in url.render_as_string(hide_password=False)


def test_password_hidden_when_printed():
    s = Settings(_env_file=None, db_password="super-secret")
    assert "super-secret" not in repr(s)
    assert "super-secret" not in str(s.sqlalchemy_url())  # SQLAlchemy 印出時也會遮掉


def test_database_url_takes_priority():
    s = Settings(_env_file=None, database_url="sqlite://")
    assert s.sqlalchemy_url() == "sqlite://"


def test_missing_password_fails_fast(monkeypatch):
    monkeypatch.delenv("DB_PASSWORD", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="DB_PASSWORD"):
        Settings(_env_file=None)

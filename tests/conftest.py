"""測試共用設定。

每個測試都拿到一個全新的系統＋全新的 SQLite 記憶體資料庫，
測試之間不會互相影響，也不會碰到你本機 PostgreSQL 的資料。
"""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

# 測試專用的假密鑰（32 字元以上）
TEST_SECRET = "test-secret-key-for-pytest-only-0123456789"


@pytest.fixture
def settings() -> Settings:
    # _env_file=None：不讀你本機的 .env，測試結果才不會因人而異
    return Settings(
        _env_file=None, database_url="sqlite://", log_level="WARNING", secret_key=TEST_SECRET
    )


@pytest.fixture
def client(settings):
    app = create_app(settings)
    with TestClient(app) as c:  # with：會觸發啟動 / 關閉流程（lifespan）
        yield c


@pytest.fixture
def migrated_db_url(tmp_path, monkeypatch) -> str:
    """一個已經跑完所有 migration 的 SQLite 檔案資料庫。

    用 Alembic 建表而不是 create_all：測試時順便確認 migration 本身是對的。
    """
    from alembic import command
    from alembic.config import Config

    url = f"sqlite:///{tmp_path / 'test.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(Config("alembic.ini"), "head")
    return url


@pytest.fixture
def db(migrated_db_url):
    """給測試用的資料庫 session（≈ Laravel 測試的 RefreshDatabase）。"""
    from app.db import SessionLocal, init_engine

    init_engine(migrated_db_url)
    with SessionLocal() as session:
        yield session


@pytest.fixture
def app_client(migrated_db_url, db):
    """連到「已建好資料表」資料庫的網站，給登入等需要資料表的測試用。"""
    s = Settings(_env_file=None, database_url=migrated_db_url, log_level="WARNING", secret_key=TEST_SECRET)
    with TestClient(create_app(s)) as c:
        yield c

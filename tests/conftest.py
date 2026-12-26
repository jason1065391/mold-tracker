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


class CsrfTestClient(TestClient):
    """會自動在 POST 表單裡帶上 CSRF token 的測試用瀏覽器。

    ≈ Laravel 測試時自動處理 @csrf。真的要測「沒帶 token 會被擋」時，
    自己在 data 裡放 csrf_token（例如空字串），這裡就不會覆蓋。
    """

    def csrf_token(self) -> str | None:
        import base64
        import json

        from itsdangerous import TimestampSigner

        cookie = self.cookies.get("mold_session")
        if not cookie:
            return None
        payload = TimestampSigner(TEST_SECRET).unsign(cookie.encode())
        return json.loads(base64.b64decode(payload)).get("csrf")

    def post(self, url, *args, data=None, **kwargs):
        data = dict(data or {})
        if "csrf_token" not in data:
            token = self.csrf_token()
            if token is None:
                # 先打開一個有表單的頁面拿 token（沒登入是登入頁，登入了會被導到首頁）
                super().get("/login")
                token = self.csrf_token()
            data["csrf_token"] = token or ""
        return super().post(url, *args, data=data, **kwargs)


@pytest.fixture
def settings() -> Settings:
    # _env_file=None：不讀你本機的 .env，測試結果才不會因人而異
    return Settings(
        _env_file=None, database_url="sqlite://", log_level="WARNING", secret_key=TEST_SECRET
    )


@pytest.fixture
def client(settings):
    app = create_app(settings)
    with CsrfTestClient(app) as c:  # with：會觸發啟動 / 關閉流程（lifespan）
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
    with CsrfTestClient(create_app(s)) as c:
        yield c

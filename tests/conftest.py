"""測試共用設定。

每個測試都拿到一個全新的系統＋全新的 SQLite 記憶體資料庫，
測試之間不會互相影響，也不會碰到你本機 PostgreSQL 的資料。
"""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def settings() -> Settings:
    # _env_file=None：不讀你本機的 .env，測試結果才不會因人而異
    return Settings(_env_file=None, database_url="sqlite://", log_level="WARNING")


@pytest.fixture
def client(settings):
    app = create_app(settings)
    with TestClient(app) as c:  # with：會觸發啟動 / 關閉流程（lifespan）
        yield c

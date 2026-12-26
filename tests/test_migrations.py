"""Migration 的測試：確認 upgrade / downgrade 都能從頭跑到尾。

為什麼要測：migration 寫錯的話，部署到 K8s 時才會發現，那時候就是故障了。
"""

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def _alembic_cfg() -> Config:
    return Config("alembic.ini")


def test_upgrade_and_downgrade(tmp_path, monkeypatch):
    db_file = tmp_path / "migrate.db"
    url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", url)

    command.upgrade(_alembic_cfg(), "head")
    tables = inspect(create_engine(url)).get_table_names()
    assert {"alembic_version", "users", "audit_logs", "customers", "customer_contacts", "projects"} <= set(tables)
    cols = {c["name"] for c in inspect(create_engine(url)).get_columns("users")}
    assert "session_version" in cols

    command.downgrade(_alembic_cfg(), "base")
    assert "users" not in inspect(create_engine(url)).get_table_names()
    command.upgrade(_alembic_cfg(), "head")  # 再升一次，確認可以重複執行

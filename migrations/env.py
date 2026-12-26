"""Alembic 執行環境（類似 Laravel 跑 migrate 時讀 .env 連資料庫的那段）。

連線設定跟程式共用 app.config.Settings，所以：
- 本機：讀 .env
- K8s：讀環境變數（之後會用一個 Job 先跑 alembic upgrade head 再部署新版）
"""

from logging.config import fileConfig

from alembic import context

from app import models  # noqa: F401 —— 匯入所有資料表，autogenerate 才看得到
from app.config import Settings
from app.db import Base, build_engine

config = context.config

if config.config_file_name is not None:
    # disable_existing_loggers=False：預設是 True，會把「已經建立的 logger」全部靜音。
    # 在同一個程式裡跑 migration（例如測試）時，app.security 這類 logger 會被關掉、什麼都不記
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# autogenerate 會拿資料庫現況跟這裡比較，產生差異
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """離線模式：不連資料庫，只輸出 SQL（uv run alembic upgrade head --sql）。

    用途：要交給 DBA 審核、或想先看看會跑哪些 SQL 時。
    """
    url = Settings().sqlalchemy_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """一般模式：連上資料庫直接執行。"""
    engine = build_engine(Settings().sqlalchemy_url())
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                # 比較欄位型別變化（例如 VARCHAR(50) → VARCHAR(100)）
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

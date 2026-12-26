"""資料庫連線。

用 SQLAlchemy（類似 Laravel 的 Eloquent），正式環境接 PostgreSQL；
測試時換成 SQLite 記憶體資料庫，不用另外架資料庫就能跑測試。
"""

from collections.abc import Iterator

from sqlalchemy import URL, Engine, create_engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    """所有資料表模型的共同父類別（1b 開始加資料表）。"""


# expire_on_commit=False：commit 之後物件欄位還能讀，回傳結果時比較方便
SessionLocal = sessionmaker(autoflush=False, expire_on_commit=False)

_engine: Engine | None = None


def build_engine(url: URL | str) -> Engine:
    """依連線網址建立 engine（Alembic 也會用這個）。"""
    u = make_url(url)
    if u.get_backend_name() == "sqlite":
        kwargs: dict = {"connect_args": {"check_same_thread": False}}
        if u.database in (None, "", ":memory:"):
            # 記憶體資料庫：所有連線共用同一個，不然每條連線看到的都是空資料庫
            kwargs["poolclass"] = StaticPool
        return create_engine(u, **kwargs)
    # pool_pre_ping：拿連線前先確認還活著。資料庫重啟（K8s 常見）後不會一直報錯
    # connect_timeout：資料庫連不上時 5 秒就放棄，不要讓請求卡住
    return create_engine(u, pool_pre_ping=True, connect_args={"connect_timeout": 5})


def init_engine(url: URL | str) -> Engine:
    """建立 engine 並綁到 SessionLocal。"""
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = build_engine(url)
    SessionLocal.configure(bind=_engine)
    return _engine


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("資料庫尚未初始化，請先呼叫 init_engine()")
    return _engine


def get_db() -> Iterator[Session]:
    """FastAPI 的依賴：每個請求拿一個 session，用完一定關掉。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

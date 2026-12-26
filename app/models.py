"""資料表模型（≈ Laravel 的 app/Models/）。

新增或修改資料表後，用下面指令產生 migration（類似 php artisan make:migration）：
    uv run alembic revision --autogenerate -m "說明"
產生後一定要打開檢查一次，autogenerate 不是每次都猜得對。
"""

import enum
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, String, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Role(enum.StrEnum):
    """角色（權限表見 docs/ARCHITECTURE.md 第 3 節）。

    資料庫裡存英文代碼，畫面上顯示中文（label）。
    """

    ADMIN = "admin"  # 系統管理員：管理使用者帳號
    PM = "pm"  # 專案經理
    MANAGER = "manager"  # 主管
    ENGINEER = "engineer"  # 工程師：只能改自己的任務
    BOSS = "boss"  # 老闆：唯讀

    @property
    def label(self) -> str:
        return _ROLE_LABELS[self]


_ROLE_LABELS = {
    Role.ADMIN: "管理員",
    Role.PM: "PM",
    Role.MANAGER: "主管",
    Role.ENGINEER: "工程師",
    Role.BOSS: "老闆",
}


class User(Base):
    """使用者（≈ Laravel 的 App\\Models\\User）。

    規則 R-07：使用者不實際刪除，改成停用（is_active=False），
    不然舊的任務、稽核紀錄會找不到是誰做的。
    """

    __tablename__ = "users"
    __table_args__ = (
        # 角色用字串＋檢查限制，而不是 PostgreSQL 的 ENUM 型別：
        # 之後要加角色只要改這個限制，不用處理 ENUM 型別的修改（ENUM 改起來很麻煩）
        CheckConstraint(
            "role IN ('admin', 'pm', 'manager', 'engineer', 'boss')",
            name="ck_users_role",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # 登入帳號。一律存小寫，避免 Wang@x.com 和 wang@x.com 被當成兩個人
    email: Mapped[str] = mapped_column(String(255), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    # 只存雜湊值，不存密碼本身（argon2 雜湊約 100 字）
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # 登入時把這個數字放進 cookie，每個請求比對。登出、停用時 +1，
    # 舊 cookie 上的數字就對不上 → 全部失效（cookie session 本身沒辦法「作廢」，靠這個補）
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # 時間一律存含時區的 UTC，顯示時再轉成台灣時間
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        # 刻意不印 password_hash，避免它跑進 log
        return f"<User id={self.id} email={self.email} role={self.role}>"

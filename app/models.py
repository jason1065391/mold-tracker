"""資料表模型（≈ Laravel 的 app/Models/）。

新增或修改資料表後，用下面指令產生 migration（類似 php artisan make:migration）：
    uv run alembic revision --autogenerate -m "說明"
產生後一定要打開檢查一次，autogenerate 不是每次都猜得對。
"""

import enum
from datetime import datetime

from typing import Any

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, func, true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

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


# PostgreSQL 用 JSONB（可以建索引、查詢 JSON 裡的欄位），SQLite（測試）用一般 JSON
JsonType = JSON().with_variant(JSONB(), "postgresql")


class AuditLog(Base):
    """稽核紀錄（規則 R-05）：誰、什麼時候、對什麼、做了什麼、改之前／之後是什麼。

    只新增、不修改、不刪除：程式裡只有 app/audit.py 的 record() 會寫入，沒有任何修改或刪除的功能。
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        # 常見查法：最近發生什麼事、某個人做了什麼、某筆資料被改過什麼
        Index("ix_audit_logs_created_at", "created_at"),
        Index("ix_audit_logs_actor_id", "actor_id"),
        Index("ix_audit_logs_target", "target_type", "target_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # 操作的人。登入失敗時還不知道是誰，所以可以是空的
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # 動作代碼，例如 login.success、user.create（列表見 app/audit.py）
    action: Mapped[str] = mapped_column(String(50))
    # 被操作的對象，例如 ("user", 5)
    target_type: Mapped[str | None] = mapped_column(String(50))
    target_id: Mapped[int | None] = mapped_column(Integer)
    before: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    after: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    # IPv6 最長 45 字
    ip: Mapped[str | None] = mapped_column(String(45))
    # 跟 log 的 request_id 一樣，可以從稽核紀錄找到同一個請求的所有 log
    request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Customer(Base):
    """客戶：跟我們下單、付錢的公司（≈ Laravel 的 App\\Models\\Customer）。

    - 客戶代碼建立後不能改：專案、文件、口頭溝通都用代碼稱呼客戶，改了會對不起來
    - 一個客戶只屬於一個品牌，所以品牌直接存文字欄位，不另開表
    - 規則 R-07：不實際刪除，改成停用；聯絡人在 1c-2 另開 customer_contacts 表
    """

    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 例：C001。一律存大寫
    code: Mapped[str] = mapped_column(String(20), unique=True)  # 限制名稱 uq_customers_code（見 migration）
    name: Mapped[str] = mapped_column(String(100))
    # 例：Alpha。可以空白（還不確定品牌的客戶）
    brand: Mapped[str | None] = mapped_column(String(100))
    phone: Mapped[str | None] = mapped_column(String(50))
    address: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return f"<Customer id={self.id} code={self.code}>"


class JobTitle(enum.StrEnum):
    """客戶聯絡人的職位（從清單選，不讓人自由打字，之後才能篩選，例如只找財務窗口寄請款）。"""

    ENGINEER = "engineer"
    SALES = "sales"
    PURCHASING = "purchasing"
    MANAGER = "manager"
    FINANCE = "finance"
    OTHER = "other"

    @property
    def label(self) -> str:
        return _JOB_TITLE_LABELS[self]


_JOB_TITLE_LABELS = {
    JobTitle.ENGINEER: "工程師",
    JobTitle.SALES: "業務",
    JobTitle.PURCHASING: "採購",
    JobTitle.MANAGER: "經理",
    JobTitle.FINANCE: "財務",
    JobTitle.OTHER: "其他",
}


class CustomerContact(Base):
    """客戶聯絡人：一個客戶可以有很多個（≈ Eloquent 的 hasMany）。

    規則 R-07：聯絡人離職時停用，不刪除（舊的往來紀錄才找得到人）。
    """

    __tablename__ = "customer_contacts"
    __table_args__ = (
        # 跟 users.role 一樣用字串＋檢查限制，加職位時只要改限制
        CheckConstraint(
            "title IN ('engineer', 'sales', 'purchasing', 'manager', 'finance', 'other')",
            name="ck_customer_contacts_title",
        ),
        # 最常見的查法：某個客戶的所有聯絡人
        Index("ix_customer_contacts_customer_id", "customer_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    name: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(20))
    phone: Mapped[str | None] = mapped_column(String(50))
    email: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    customer: Mapped[Customer] = relationship()

    def __repr__(self) -> str:
        # 不印姓名、電話：聯絡人是個人資料，不要跑進 log
        return f"<CustomerContact id={self.id} customer_id={self.customer_id}>"

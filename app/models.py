"""資料表模型（≈ Laravel 的 app/Models/）。

新增或修改資料表後，用下面指令產生 migration（類似 php artisan make:migration）：
    uv run alembic revision --autogenerate -m "說明"
產生後一定要打開檢查一次，autogenerate 不是每次都猜得對。
"""

import enum
from datetime import date, datetime

from typing import Any

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, Text, func, true,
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
    """客戶：以「品牌」來稱呼（≈ Laravel 的 App\\Models\\Customer）。

    - 使用者決定（1c 調整）：客戶就是品牌，不另外記公司名稱、電話、地址；
      電話、地址記在每位聯繫人身上（寄樣品要寄給特定的人）
    - 客戶代碼建立後不能改：專案、文件、溝通都用代碼稱呼客戶，改了會對不起來
    - 規則 R-07：不實際刪除，改成停用
    """

    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 例：C001。一律存大寫
    code: Mapped[str] = mapped_column(String(20), unique=True)  # 限制名稱 uq_customers_code（見 migration）
    # 例：Alpha。必填；不能跟其他客戶重複（大小寫視為相同，由 app/customers.py 檢查）
    brand: Mapped[str] = mapped_column(String(100))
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
    """客戶聯繫人的職位（從清單選，不讓人自由打字，之後才能篩選，例如只找財務窗口寄請款）。"""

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
    """客戶聯繫人：一個客戶（品牌）可以有很多個，職位可以相同或不同（≈ Eloquent 的 hasMany）。

    規則 R-07：聯繫人離職時停用，不刪除（舊的往來紀錄才找得到人）。
    """

    __tablename__ = "customer_contacts"
    __table_args__ = (
        # 跟 users.role 一樣用字串＋檢查限制，加職位時只要改限制
        CheckConstraint(
            "title IN ('engineer', 'sales', 'purchasing', 'manager', 'finance', 'other')",
            name="ck_customer_contacts_title",
        ),
        # 最常見的查法：某個客戶的所有聯繫人
        Index("ix_customer_contacts_customer_id", "customer_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    name: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(20))
    phone: Mapped[str | None] = mapped_column(String(50))
    email: Mapped[str | None] = mapped_column(String(255))
    # 寄樣品用的地址
    address: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    customer: Mapped[Customer] = relationship()

    def __repr__(self) -> str:
        # 不印姓名、電話：聯繫人是個人資料，不要跑進 log
        return f"<CustomerContact id={self.id} customer_id={self.customer_id}>"


class Stage(enum.StrEnum):
    """專案階段（ARCHITECTURE.md 第 4 節）＝使用者提供的模具開發 6 步驟，順序就是流程。

    使用者決定（1c-4）：
    - 不能手動改階段：系統看「最後填了哪個實際日期」自動判斷（PROJECT_STAGE_BY_ACTUAL）
    - 中間可以跳過；例如不用試模，直接填實際量產日就是量產，在備註寫原因
    - 沒有「退回」：T2 沒過就等模具改善後再試，階段一樣是修模
    - T1、T2 樣品都要聯繫人確認 FAI；T2 以後都算修模（T 幾之後看試模單的寄樣品次數）
    """

    REQ = "REQ"  # 1 需求確認：詢價、報價、品牌提供 2D／3D 圖面
    DESIGN = "DESIGN"  # 2 模具設計：DFM、模流分析、聯繫人確認 DFM
    TOOLING = "TOOLING"  # 3 開模加工
    TRIAL = "TRIAL"  # 4 試模：T1 樣品、FAI 確認
    REWORK = "REWORK"  # 5 修模：T2 以後
    MP = "MP"  # 6 量產：承認樣品簽核、量產

    @property
    def label(self) -> str:
        return _STAGE_LABELS[self]


_STAGE_LABELS = {
    Stage.REQ: "需求確認", Stage.DESIGN: "模具設計", Stage.TOOLING: "開模加工",
    Stage.TRIAL: "試模", Stage.REWORK: "修模", Stage.MP: "量產",
}


class Molding(enum.StrEnum):
    """成型方式。"""

    SINGLE = "single"  # 單料
    DOUBLE = "double"  # 雙料（兩種材料，例如硬膠＋軟膠）

    @property
    def label(self) -> str:
        return {Molding.SINGLE: "單料", Molding.DOUBLE: "雙料"}[self]


class ProjectStatus(enum.StrEnum):
    ACTIVE = "active"  # 進行中
    CLOSED = "closed"  # 結案（1c-4）

    @property
    def label(self) -> str:
        return {ProjectStatus.ACTIVE: "進行中", ProjectStatus.CLOSED: "結案"}[self]


# 專案的預計日期，照流程先後排列：(欄位名稱, 畫面上的名稱)
# 日期順序檢查、「下一個日期」都照這個順序（app/projects.py）
PROJECT_DATE_FIELDS: list[tuple[str, str]] = [
    ("inquiry_date", "詢價日"),
    ("quote_date", "報價日"),
    ("drawing_date", "圖面提供日"),  # 品牌提供 2D／3D 圖面（報價後、模具設計前）
    ("dfm_date", "DFM 日"),  # 送出 DFM 檢討資料
    ("dfm_confirm_date", "DFM 確認日"),  # 聯繫人確認分模線、澆口
    ("tooling_date", "確定開模日"),
    ("t1_trial_date", "T1 試模日"),
    ("t1_sample_date", "T1 樣品寄送日"),
    ("fai_confirm_date", "T1 FAI 確認日"),  # 聯繫人確認 T1 樣品的 FAI（首件檢驗）
    ("t2_trial_date", "T2 試模日"),
    ("t2_sample_date", "T2 樣品寄送日"),
    ("fai2_confirm_date", "T2 FAI 確認日"),  # 聯繫人確認 T2 樣品的 FAI
    ("approval_date", "承認樣品簽核日"),  # 聯繫人簽核承認樣品
    ("mp_date", "量產日"),
]

# 實際日期：詢價日本身就是事實，不用分預計／實際，所以只有後面 13 個
# 欄位名稱：tooling_date → tooling_actual
PROJECT_ACTUAL_FIELDS: list[tuple[str, str, str]] = [
    (field, field.removesuffix("_date") + "_actual", label)
    for field, label in PROJECT_DATE_FIELDS if field != "inquiry_date"
]

# 填了哪個實際日期 → 專案進到哪個階段（app/projects.py 的 derive_stage）
# 報價、圖面提供還在「需求確認」，所以不在表裡（都沒填就是需求確認）
PROJECT_STAGE_BY_ACTUAL: dict[str, "Stage"] = {
    "dfm_actual": Stage.DESIGN,
    "dfm_confirm_actual": Stage.DESIGN,
    "tooling_actual": Stage.TOOLING,
    "t1_trial_actual": Stage.TRIAL,
    "t1_sample_actual": Stage.TRIAL,
    "fai_confirm_actual": Stage.TRIAL,
    "t2_trial_actual": Stage.REWORK,
    "t2_sample_actual": Stage.REWORK,
    "fai2_confirm_actual": Stage.REWORK,
    "approval_actual": Stage.MP,
    "mp_actual": Stage.MP,
}


class Project(Base):
    """模具專案：追蹤的主體是「一套模具」，一套模具可以有多個料號。

    - 專案編號由系統自動產生（P2026-001），產生後不會變（app/projects.py）
    - 預計日期建立時填；實際日期由 PM 事後填（1c-4），用來看早幾天、晚幾天
    - 結案後只能看不能改，要改先「重新開啟」
    """

    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint(
            "stage IN ('REQ', 'DESIGN', 'TOOLING', 'TRIAL', 'REWORK', 'MP')", name="ck_projects_stage",
        ),
        CheckConstraint("molding IN ('single', 'double')", name="ck_projects_molding"),
        CheckConstraint("status IN ('active', 'closed')", name="ck_projects_status"),
        # 列表常用的篩選條件
        Index("ix_projects_customer_id", "customer_id"),
        Index("ix_projects_pm_id", "pm_id"),
        Index("ix_projects_stage", "stage"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # 例：P2026-001。PowerShell 會從檔名「專案編號_料號_版本.pdf」讀這個編號
    code: Mapped[str] = mapped_column(String(20), unique=True)  # 限制名稱 uq_projects_code（見 migration）
    name: Mapped[str] = mapped_column(String(200))
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    # 這個專案的客戶窗口，可以不填；一定要是同一個客戶的聯繫人（app/projects.py 檢查）
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("customer_contacts.id"))
    pm_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    molding: Mapped[str] = mapped_column(String(10), default="single", server_default="single")
    # 材料＋料號存在 project_items（一行一組）；試模時實際試了哪些料，之後記在試模單
    notes: Mapped[str | None] = mapped_column(Text)  # 備註（例如「客戶要求直接量產，不試模」）
    stage: Mapped[str] = mapped_column(String(10), default="REQ", server_default="REQ")
    status: Mapped[str] = mapped_column(String(10), default="active", server_default="active")
    # 預計日期（台灣日期，不含時間）
    inquiry_date: Mapped[date] = mapped_column(Date)
    quote_date: Mapped[date | None] = mapped_column(Date)
    drawing_date: Mapped[date | None] = mapped_column(Date)
    dfm_date: Mapped[date | None] = mapped_column(Date)
    dfm_confirm_date: Mapped[date | None] = mapped_column(Date)
    tooling_date: Mapped[date | None] = mapped_column(Date)
    t1_trial_date: Mapped[date | None] = mapped_column(Date)
    t1_sample_date: Mapped[date | None] = mapped_column(Date)
    fai_confirm_date: Mapped[date | None] = mapped_column(Date)
    t2_trial_date: Mapped[date | None] = mapped_column(Date)
    t2_sample_date: Mapped[date | None] = mapped_column(Date)
    fai2_confirm_date: Mapped[date | None] = mapped_column(Date)
    approval_date: Mapped[date | None] = mapped_column(Date)
    mp_date: Mapped[date | None] = mapped_column(Date)
    # 實際日期（PROJECT_ACTUAL_FIELDS），不能填未來的日期；填了會自動決定階段
    quote_actual: Mapped[date | None] = mapped_column(Date)
    drawing_actual: Mapped[date | None] = mapped_column(Date)
    dfm_actual: Mapped[date | None] = mapped_column(Date)
    dfm_confirm_actual: Mapped[date | None] = mapped_column(Date)
    tooling_actual: Mapped[date | None] = mapped_column(Date)
    t1_trial_actual: Mapped[date | None] = mapped_column(Date)
    t1_sample_actual: Mapped[date | None] = mapped_column(Date)
    fai_confirm_actual: Mapped[date | None] = mapped_column(Date)
    t2_trial_actual: Mapped[date | None] = mapped_column(Date)
    t2_sample_actual: Mapped[date | None] = mapped_column(Date)
    fai2_confirm_actual: Mapped[date | None] = mapped_column(Date)
    approval_actual: Mapped[date | None] = mapped_column(Date)
    mp_actual: Mapped[date | None] = mapped_column(Date)
    # 結案：原因（例如「量產移交」「客戶取消」）、時間；重新開啟時清掉
    closed_reason: Mapped[str | None] = mapped_column(String(200))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    customer: Mapped[Customer] = relationship()
    contact: Mapped[CustomerContact | None] = relationship()
    pm: Mapped[User] = relationship()
    # 材料＋料號，照畫面上的順序；存檔時整批換掉（delete-orphan：拿掉的行會從資料庫刪掉）
    items: Mapped[list["ProjectItem"]] = relationship(
        order_by="ProjectItem.position", cascade="all, delete-orphan",
    )

    @property
    def is_closed(self) -> bool:
        return self.status == ProjectStatus.CLOSED.value

    @property
    def part_number_list(self) -> list[str]:
        """不重複的料號（雙料兩行常常是同一個料號）。"""
        return list(dict.fromkeys(i.part_number for i in self.items))


class ProjectItem(Base):
    """專案的「材料＋料號」，一行一組（使用者決定）。

    單料預設 1 行、雙料 2 行；左右件就再加行。例：PC / DEMO-1001、TPE / DEMO-1001。
    """

    __tablename__ = "project_items"
    __table_args__ = (Index("ix_project_items_project_id", "project_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(default=0)  # 畫面上的順序（0 開始）
    material: Mapped[str] = mapped_column(String(100))
    part_number: Mapped[str] = mapped_column(String(50))

    def __repr__(self) -> str:
        return f"<ProjectItem id={self.id} project={self.project_id}>"

    def __repr__(self) -> str:
        return f"<Project id={self.id} code={self.code}>"

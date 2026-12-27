"""專案相關的商業邏輯（≈ Laravel 的 Service 類別）。

所有函式都不 commit：由路由把修改和稽核紀錄放在同一個交易一起 commit。
「今天」由呼叫的人傳進來（規則 R-06：台灣時區），測試時也可以指定日期。

1c-4 專案頁改版（使用者決定）：
- 查看＋修改同一頁，一次儲存全部欄位（含預計、實際日期）
- 材料＋料號一行一組（project_items）
- 階段不能手動改：依「最後填的實際日期」自動判斷（derive_stage）
"""

import re
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    PROJECT_ACTUAL_FIELDS, PROJECT_DATE_FIELDS, PROJECT_STAGE_BY_ACTUAL, Customer, CustomerContact,
    Molding, Project, ProjectItem, ProjectStatus, Role, Stage, User,
)

# 可以當專案 PM 的角色（使用者決定：PM 或主管）
PM_ROLES = (Role.PM.value, Role.MANAGER.value)
MAX_ITEMS = 20
MAX_MATERIAL_LEN = 100
MAX_PART_NUMBER_LEN = 50
MAX_REASON_LEN = 200
MAX_NOTES_LEN = 2000
DATE_FIELDS = [f for f, _ in PROJECT_DATE_FIELDS]
ACTUAL_FIELDS = [a for _, a, _ in PROJECT_ACTUAL_FIELDS]


class ProjectError(ValueError):
    """新增／修改專案時的錯誤（訊息可以直接顯示給使用者看）。"""


@dataclass
class ProjectInput:
    """表單送進來的資料（日期已經轉成 date，空白是 None）。

    actuals 是 None 表示「這次不改實際日期」（新增專案時還沒有實際日期）。
    """

    name: str
    customer_id: int | None
    contact_id: int | None
    pm_id: int | None
    molding: str
    items: list[tuple[str, str]]  # [(材料, 料號), ...]
    dates: dict[str, date | None]
    actuals: dict[str, date | None] | None = None
    notes: str = ""

    # 讓測試、路由可以只給部分日期
    def __post_init__(self):
        self.dates = {f: self.dates.get(f) for f in DATE_FIELDS}
        if self.actuals is not None:
            self.actuals = {a: self.actuals.get(a) for a in ACTUAL_FIELDS}


# ---------- 編號 ----------

def next_project_code(db: Session, today: date) -> str:
    """下一個專案編號：P{今年}-{流水號}，每年從 001 開始（使用者決定：用建立那天的年份）。

    超過 999 會變 4 位數（P2026-1000），一樣不會重複。
    同時有兩個人按新增時可能算出同一個號碼，資料庫的唯一限制會擋下第二個，路由會請他再送一次。
    """
    prefix = f"P{today.year}-"
    codes = db.scalars(select(Project.code).where(Project.code.like(f"{prefix}%")))
    numbers = [int(c[len(prefix):]) for c in codes if c[len(prefix):].isdigit()]
    return f"{prefix}{(max(numbers, default=0) + 1):03d}"


# ---------- 檢查 ----------

def clean_items(rows: list[tuple[str, str]], molding: Molding) -> list[tuple[str, str]]:
    """材料＋料號：一行一組，兩個都要填（材料可以先填暫定的，因為不同材料報價不同）。

    - 整行空白的跳過（畫面上多按了「＋」沒填）
    - 單料至少 1 行、雙料至少 2 行（兩種材料）；左右件可以再加行
    - 完全一樣的行只留一個
    """
    cleaned: list[tuple[str, str]] = []
    for n, (material, part) in enumerate(rows, start=1):
        material, part = (material or "").strip(), (part or "").strip()
        if not material and not part:
            continue
        if not material:
            raise ProjectError(f"第 {n} 行要填材料（不確定可以先填暫定的）")
        if not part:
            raise ProjectError(f"第 {n} 行要填料號")
        if len(material) > MAX_MATERIAL_LEN:
            raise ProjectError(f"第 {n} 行材料最多 {MAX_MATERIAL_LEN} 個字")
        if len(part) > MAX_PART_NUMBER_LEN:
            raise ProjectError(f"第 {n} 行料號最多 {MAX_PART_NUMBER_LEN} 個字")
        if (material, part) not in cleaned:
            cleaned.append((material, part))
    if len(cleaned) > MAX_ITEMS:
        raise ProjectError(f"材料／料號最多 {MAX_ITEMS} 行")
    if not cleaned:
        raise ProjectError("請填材料和料號")
    if molding == Molding.DOUBLE and len(cleaned) < 2:
        raise ProjectError("雙料至少要 2 行（兩種材料各一行）")
    return cleaned


def check_date_order(values: dict[str, date | None], *, prefix: str = "") -> None:
    """有填的日期要照流程先後：後面的不能早於前面的（例如 T1 樣品寄送日不能早於 T1 試模日）。

    values 的 key 照流程順序排（PROJECT_DATE_FIELDS 或 PROJECT_ACTUAL_FIELDS）。
    """
    labels = dict(PROJECT_DATE_FIELDS) | {a: label for _, a, label in PROJECT_ACTUAL_FIELDS}
    latest: tuple[str, date] | None = None
    for key, d in values.items():
        if d is None:
            continue
        label = prefix + labels[key]
        if latest is not None and d < latest[1]:
            raise ProjectError(f"{label}（{d}）不能早於{latest[0]}（{latest[1]}）")
        latest = (label, d)


def check_actuals(values: dict[str, date | None], today: date) -> None:
    """實際日期：不能是未來（還沒發生的事不算實際，階段也才判斷得對），也要照流程先後。"""
    for _, actual, label in PROJECT_ACTUAL_FIELDS:
        d = values.get(actual)
        if d is not None and d > today:
            raise ProjectError(f"實際{label}（{d}）不能是未來的日期")
    check_date_order({a: values.get(a) for a in ACTUAL_FIELDS}, prefix="實際")


def derive_stage(p: Project) -> str:
    """階段 = 最後一個有填實際日期的那一步；都沒填（或只填報價、圖面提供）就是需求確認。

    例：填了實際 T1 試模日 → 試模；填了實際 T2 試模日 → 修模；
    不試模直接填實際量產日 → 量產（原因寫在備註）。
    """
    stage = Stage.REQ
    for actual in ACTUAL_FIELDS:
        if getattr(p, actual) is not None:
            stage = PROJECT_STAGE_BY_ACTUAL.get(actual, stage)  # 報價、圖面提供不換階段
    return stage.value


def _clean_text(value: str | None, label: str, limit: int) -> str:
    value = (value or "").strip()
    if len(value) > limit:
        raise ProjectError(f"{label}最多 {limit} 個字")
    return value


def _pick_customer(db: Session, customer_id: int | None, current: Project | None) -> Customer:
    c = db.get(Customer, customer_id) if customer_id else None
    if c is None:
        raise ProjectError("請選擇品牌")
    # 停用的客戶不能拿來開新專案；但已經在用的專案修改其他欄位時不用換掉
    if not c.is_active and not (current and current.customer_id == c.id):
        raise ProjectError(f"品牌 {c.brand} 已停用，不能選")
    return c


def _pick_contact(db: Session, contact_id: int | None, customer: Customer, current: Project | None) -> CustomerContact | None:
    if not contact_id:
        return None
    ct = db.get(CustomerContact, contact_id)
    # 一定要是這個客戶的聯繫人：不能把 A 品牌的窗口掛到 B 品牌的專案上
    # （畫面上的 JavaScript 只是方便，伺服器這裡才是真正的檢查，因為表單可以被改）
    if ct is None or ct.customer_id != customer.id:
        raise ProjectError("聯繫人不屬於這個品牌")
    if not ct.is_active and not (current and current.contact_id == ct.id):
        raise ProjectError(f"聯繫人 {ct.name} 已停用，不能選")
    return ct


def _pick_pm(db: Session, pm_id: int | None, current: Project | None) -> User:
    u = db.get(User, pm_id) if pm_id else None
    if u is None:
        raise ProjectError("請選擇 PM")
    unchanged = current is not None and current.pm_id == u.id
    if not unchanged and (not u.is_active or u.role not in PM_ROLES):
        raise ProjectError("PM 只能選啟用中、角色是 PM 或主管的人")
    return u


def _apply(db: Session, p: Project, data: ProjectInput, *, current: Project | None, today: date) -> None:
    """先全部檢查完，最後才寫進 p：中途出錯時 p 不會只改一半。"""
    name = _clean_text(data.name, "專案名稱", 200)
    if not name:
        raise ProjectError("專案名稱不能空白")
    if data.dates.get("inquiry_date") is None:
        raise ProjectError("請填詢價日")
    try:
        molding = Molding(data.molding)
    except ValueError:
        raise ProjectError("請選擇成型方式") from None
    items = clean_items(data.items, molding)
    notes = _clean_text(data.notes, "備註", MAX_NOTES_LEN)
    customer = _pick_customer(db, data.customer_id, current)
    contact = _pick_contact(db, data.contact_id, customer, current)
    pm = _pick_pm(db, data.pm_id, current)
    check_date_order(data.dates)
    if data.actuals is not None:
        check_actuals(data.actuals, today)

    p.name = name
    p.customer_id = customer.id
    p.contact_id = contact.id if contact else None
    p.pm_id = pm.id
    p.molding = molding.value
    p.notes = notes or None
    for f, value in data.dates.items():
        setattr(p, f, value)
    if data.actuals is not None:
        for a, value in data.actuals.items():
            setattr(p, a, value)
    # 材料＋料號：沒變就不動（稽核紀錄才不會每次都記一筆）；有變就整批換掉
    if [(i.material, i.part_number) for i in p.items] != items:
        p.items = [ProjectItem(position=n, material=m, part_number=pn) for n, (m, pn) in enumerate(items)]
    p.stage = derive_stage(p)


def create_project(db: Session, data: ProjectInput, *, today: date) -> Project:
    """新增專案：狀態是進行中；新增時還沒有實際日期，所以階段是詢價。"""
    p = Project(code=next_project_code(db, today))
    data.actuals = None
    _apply(db, p, data, current=None, today=today)
    db.add(p)
    db.flush()  # 拿到 id；編號撞到時這裡會丟 IntegrityError
    return p


def update_project(db: Session, p: Project, data: ProjectInput, *, today: date) -> None:
    """修改專案（同一頁一次存全部）。編號、狀態不在這裡改；階段跟著實際日期自動變。"""
    _ensure_open(p)
    _apply(db, p, data, current=p, today=today)


# ---------- 結案（1c-4）----------

def _ensure_open(p: Project) -> None:
    if p.is_closed:
        raise ProjectError("專案已結案，只能看不能改；要修改請先重新開啟")


def close_project(p: Project, *, reason: str, now: datetime) -> None:
    """結案：之後只能看不能改。原因可以不填（例如「量產移交」「客戶取消」）。"""
    _ensure_open(p)
    p.status = ProjectStatus.CLOSED.value
    p.closed_reason = _clean_text(reason, "原因", MAX_REASON_LEN) or None
    p.closed_at = now


def reopen_project(p: Project) -> None:
    """重新開啟：清掉結案原因和時間（稽核紀錄裡還查得到）。"""
    if not p.is_closed:
        raise ProjectError("專案沒有結案，不用重新開啟")
    p.status = ProjectStatus.ACTIVE.value
    p.closed_reason = None
    p.closed_at = None


# ---------- 查詢 ----------

def _like(q: str) -> str:
    """搜尋字串：跳脫 % 和 _，搜尋 % 才不會變成「全部符合」。"""
    return "%" + re.sub(r"([\\%_])", r"\\\1", q) + "%"


def list_projects(
    db: Session, *, q: str = "", stage: str = "", customer_id: int | None = None, molding: str = "",
    include_closed: bool = False,
) -> list[Project]:
    """專案列表：可搜尋編號、名稱、料號，依階段、客戶、成型方式篩選。新的排前面。

    預設只列進行中的（使用者決定）；勾「含結案」才會列出結案的。
    """
    stmt = select(Project)
    if not include_closed:
        stmt = stmt.where(Project.status == ProjectStatus.ACTIVE.value)
    q = q.strip()
    if q:
        like = _like(q)
        # 料號在 project_items：用 EXISTS 子查詢（≈ Eloquent 的 whereHas），不會因為多行而重複列出
        has_part = exists().where(
            ProjectItem.project_id == Project.id, ProjectItem.part_number.ilike(like, escape="\\"),
        )
        stmt = stmt.where(or_(
            Project.code.ilike(like, escape="\\"),
            Project.name.ilike(like, escape="\\"),
            has_part,
        ))
    if stage in {s.value for s in Stage}:
        stmt = stmt.where(Project.stage == stage)
    if customer_id:
        stmt = stmt.where(Project.customer_id == customer_id)
    if molding in {m.value for m in Molding}:
        stmt = stmt.where(Project.molding == molding)
    return list(db.scalars(stmt.order_by(Project.id.desc())))


def count_by_stage(db: Session) -> dict[str, int]:
    """每個階段有幾個「進行中」的專案（結案的不算）。首頁和指標都用這個。

    沒有專案的階段也會出現（值是 0），首頁和 Grafana 才不會少一格。
    """
    counts = {s.value: 0 for s in Stage}
    rows = db.execute(
        select(Project.stage, func.count())
        .where(Project.status == ProjectStatus.ACTIVE.value)
        .group_by(Project.stage)
    )
    for stage, n in rows:
        counts[stage] = n
    return counts


def next_milestone(p: Project, today: date) -> tuple[str, date] | None:
    """「下一個日期」：今天（含）以後最近的一個預計日期，例如 ("T1 試模日", 2027-01-15)。

    已經填了實際日期的（事情做完了）就跳過；結案的專案沒有下一個日期。
    """
    if p.is_closed:
        return None
    actual_of = {f: a for f, a, _ in PROJECT_ACTUAL_FIELDS}
    for f, label in PROJECT_DATE_FIELDS:
        d = getattr(p, f)
        if f in actual_of and getattr(p, actual_of[f]) is not None:
            continue
        if d is not None and d >= today:
            return label, d
    return None


def pm_candidates(db: Session) -> list[User]:
    return list(db.scalars(
        select(User).where(User.is_active.is_(True), User.role.in_(PM_ROLES)).order_by(User.name)
    ))


def active_customers(db: Session) -> list[Customer]:
    return list(db.scalars(select(Customer).where(Customer.is_active.is_(True)).order_by(Customer.code)))


def active_contacts(db: Session) -> list[CustomerContact]:
    """所有在職聯繫人（表單用 JavaScript 依客戶過濾）。"""
    return list(db.scalars(
        select(CustomerContact).where(CustomerContact.is_active.is_(True)).order_by(CustomerContact.name)
    ))

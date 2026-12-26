"""專案相關的商業邏輯（≈ Laravel 的 Service 類別）。

所有函式都不 commit：由路由把修改和稽核紀錄放在同一個交易一起 commit。
「今天」由呼叫的人傳進來（規則 R-06：台灣時區），測試時也可以指定日期。
"""

import re
from dataclasses import dataclass
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (
    PROJECT_DATE_FIELDS, Customer, CustomerContact, Molding, Project, Role, Stage, User,
)

# 可以當專案 PM 的角色（使用者決定：PM 或主管）
PM_ROLES = (Role.PM.value, Role.MANAGER.value)
MAX_PART_NUMBERS = 20
MAX_PART_NUMBER_LEN = 50


class ProjectError(ValueError):
    """新增／修改專案時的錯誤（訊息可以直接顯示給使用者看）。"""


@dataclass
class ProjectInput:
    """表單送進來的資料（日期已經轉成 date，空白是 None）。"""

    name: str
    customer_id: int | None
    contact_id: int | None
    pm_id: int | None
    part_numbers: str
    molding: str
    inquiry_date: date | None
    material_1: str = ""
    material_2: str = ""
    tooling_date: date | None = None
    t1_trial_date: date | None = None
    t1_sample_date: date | None = None
    t2_trial_date: date | None = None
    t2_sample_date: date | None = None
    mp_date: date | None = None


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

def clean_part_numbers(text: str) -> str | None:
    """料號一行一個：去掉空白行、前後空白、重複的；太多或太長就報錯。"""
    seen: list[str] = []
    for line in (text or "").splitlines():
        p = line.strip()
        if not p or p in seen:
            continue
        if len(p) > MAX_PART_NUMBER_LEN:
            raise ProjectError(f"料號最多 {MAX_PART_NUMBER_LEN} 個字：{p[:20]}…")
        seen.append(p)
    if len(seen) > MAX_PART_NUMBERS:
        raise ProjectError(f"料號最多 {MAX_PART_NUMBERS} 個")
    return "\n".join(seen) or None


def check_date_order(values: dict[str, date | None]) -> None:
    """有填的日期要照流程先後：後面的不能早於前面的（例如 T1 樣品寄送日不能早於 T1 試模日）。"""
    latest: tuple[str, date] | None = None
    for field, label in PROJECT_DATE_FIELDS:
        d = values.get(field)
        if d is None:
            continue
        if latest is not None and d < latest[1]:
            raise ProjectError(f"{label}（{d}）不能早於{latest[0]}（{latest[1]}）")
        latest = (label, d)


def _clean_material(value: str | None, label: str) -> str | None:
    value = (value or "").strip()
    if len(value) > 100:
        raise ProjectError(f"{label}最多 100 個字")
    return value or None


def _pick_customer(db: Session, customer_id: int | None, current: Project | None) -> Customer:
    c = db.get(Customer, customer_id) if customer_id else None
    if c is None:
        raise ProjectError("請選擇客戶")
    # 停用的客戶不能拿來開新專案；但已經在用的專案修改其他欄位時不用換掉
    if not c.is_active and not (current and current.customer_id == c.id):
        raise ProjectError(f"客戶 {c.brand} 已停用，不能選")
    return c


def _pick_contact(db: Session, contact_id: int | None, customer: Customer, current: Project | None) -> CustomerContact | None:
    if not contact_id:
        return None
    ct = db.get(CustomerContact, contact_id)
    # 一定要是這個客戶的聯繫人：不能把 A 品牌的窗口掛到 B 品牌的專案上
    # （畫面上的 JavaScript 只是方便，伺服器這裡才是真正的檢查，因為表單可以被改）
    if ct is None or ct.customer_id != customer.id:
        raise ProjectError("聯繫人不屬於這個客戶")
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


def _apply(db: Session, p: Project, data: ProjectInput, *, current: Project | None) -> None:
    name = (data.name or "").strip()
    if not name:
        raise ProjectError("專案名稱不能空白")
    if len(name) > 200:
        raise ProjectError("專案名稱最多 200 個字")
    if data.inquiry_date is None:
        raise ProjectError("請填詢價日")
    try:
        molding = Molding(data.molding)
    except ValueError:
        raise ProjectError("請選擇成型方式") from None
    # 材料必填（使用者決定）：不同材料報價不同，可以先填暫定的材料，但不能空白
    material_1 = _clean_material(data.material_1, "材料 1")
    if material_1 is None:
        raise ProjectError("請填材料 1（不確定可以先填暫定的）")
    # 單料只有一種材料：就算表單送了材料 2 也不存，避免留下看不到的舊資料
    material_2 = None
    if molding == Molding.DOUBLE:
        material_2 = _clean_material(data.material_2, "材料 2")
        if material_2 is None:
            raise ProjectError("雙料要填材料 2（不確定可以先填暫定的）")
    customer = _pick_customer(db, data.customer_id, current)
    contact = _pick_contact(db, data.contact_id, customer, current)
    pm = _pick_pm(db, data.pm_id, current)
    dates = {field: getattr(data, field) for field, _ in PROJECT_DATE_FIELDS}
    check_date_order(dates)

    p.name = name
    p.customer_id = customer.id
    p.contact_id = contact.id if contact else None
    p.pm_id = pm.id
    p.part_numbers = clean_part_numbers(data.part_numbers)
    p.molding = molding.value
    p.material_1 = material_1
    p.material_2 = material_2
    for field, value in dates.items():
        setattr(p, field, value)


def create_project(db: Session, data: ProjectInput, *, today: date) -> Project:
    """新增專案：階段一律從詢價開始，狀態是進行中（改階段、結案在 1c-4）。"""
    p = Project(code=next_project_code(db, today), stage=Stage.RFQ.value)
    _apply(db, p, data, current=None)
    db.add(p)
    db.flush()  # 拿到 id；編號撞到時這裡會丟 IntegrityError
    return p


def update_project(db: Session, p: Project, data: ProjectInput) -> None:
    """修改專案。編號、階段、狀態不在這裡改。"""
    _apply(db, p, data, current=p)


# ---------- 查詢 ----------

def _like(q: str) -> str:
    """搜尋字串：跳脫 % 和 _，搜尋 % 才不會變成「全部符合」。"""
    return "%" + re.sub(r"([\\%_])", r"\\\1", q) + "%"


def list_projects(
    db: Session, *, q: str = "", stage: str = "", customer_id: int | None = None, molding: str = "",
) -> list[Project]:
    """專案列表：可搜尋編號、名稱、料號，依階段、客戶、成型方式篩選。新的排前面。"""
    stmt = select(Project)
    q = q.strip()
    if q:
        like = _like(q)
        stmt = stmt.where(or_(
            Project.code.ilike(like, escape="\\"),
            Project.name.ilike(like, escape="\\"),
            Project.part_numbers.ilike(like, escape="\\"),
        ))
    if stage in {s.value for s in Stage}:
        stmt = stmt.where(Project.stage == stage)
    if customer_id:
        stmt = stmt.where(Project.customer_id == customer_id)
    if molding in {m.value for m in Molding}:
        stmt = stmt.where(Project.molding == molding)
    return list(db.scalars(stmt.order_by(Project.id.desc())))


def next_milestone(p: Project, today: date) -> tuple[str, date] | None:
    """「下一個日期」：今天（含）以後最近的一個預計日期，例如 ("T1 試模日", 2027-01-15)。"""
    for field, label in PROJECT_DATE_FIELDS:
        d = getattr(p, field)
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

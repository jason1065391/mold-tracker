"""客戶相關的商業邏輯（≈ Laravel 的 Service 類別）。

所有函式都不 commit：由路由把修改和稽核紀錄放在同一個交易一起 commit。
"""

import re

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Customer, CustomerContact, JobTitle

# 客戶代碼：英文大寫、數字、減號，2～20 字。例：C001、ACME-TW
CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9-]{1,19}$")


class CustomerError(ValueError):
    """新增／修改客戶時的錯誤（訊息可以直接顯示給使用者看）。"""


def normalize_code(code: str) -> str:
    return code.strip().upper()


def _clean(value: str | None, max_len: int, label: str) -> str | None:
    """去掉前後空白；空字串存成 None；太長就報錯（不偷偷截斷）。"""
    value = (value or "").strip()
    if len(value) > max_len:
        raise CustomerError(f"{label}最多 {max_len} 個字")
    return value or None


def get_customer_by_code(db: Session, code: str) -> Customer | None:
    return db.scalar(select(Customer).where(Customer.code == normalize_code(code)))


def _clean_brand(db: Session, brand: str, *, exclude_id: int | None = None) -> str:
    """品牌必填、不能跟別的客戶重複（大小寫視為相同：Alpha 和 alpha 是同一個品牌）。"""
    value = _clean(brand, 100, "品牌")
    if not value:
        raise CustomerError("品牌不能空白")
    stmt = select(Customer).where(func.lower(Customer.brand) == value.lower())
    if exclude_id is not None:
        stmt = stmt.where(Customer.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise CustomerError(f"品牌 {value} 已經有了")
    return value


def create_customer(db: Session, *, code: str, brand: str) -> Customer:
    code = normalize_code(code)
    if not CODE_PATTERN.match(code):
        raise CustomerError("客戶代碼只能用英文、數字、減號，2～20 個字（例：C001）")
    if get_customer_by_code(db, code) is not None:
        raise CustomerError(f"客戶代碼 {code} 已經有人用了")
    c = Customer(code=code, brand=_clean_brand(db, brand))
    db.add(c)
    db.flush()  # 拿到 id，還沒 commit
    return c


def update_customer(db: Session, c: Customer, *, brand: str) -> None:
    """修改品牌。客戶代碼不能改（見 models.Customer 的說明）。"""
    c.brand = _clean_brand(db, brand, exclude_id=c.id)


def set_customer_active(db: Session, c: Customer, active: bool) -> None:
    """規則 R-07：不刪除，只停用。"""
    c.is_active = active


def _like(q: str) -> str:
    """搜尋字串：跳脫 % 和 _，搜尋 % 才不會變成「全部符合」。"""
    return f"%{q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')}%"


def list_customers(db: Session, *, q: str = "", include_inactive: bool = True) -> list[Customer]:
    """客戶列表：可用代碼、品牌搜尋；啟用中的排前面，再依代碼排。"""
    stmt = select(Customer)
    q = q.strip()
    if q:
        # 用參數綁定（不是字串拼接），輸入什麼都只當成要找的文字，不會變成 SQL
        like = _like(q)
        stmt = stmt.where(or_(
            Customer.code.ilike(like, escape="\\"),
            Customer.brand.ilike(like, escape="\\"),
        ))
    if not include_inactive:
        stmt = stmt.where(Customer.is_active.is_(True))
    return list(db.scalars(stmt.order_by(Customer.is_active.desc(), Customer.code)))


# ---------- 聯繫人（1c-2）----------

def _apply_contact_fields(
    ct: CustomerContact, *, name: str, title: str, phone: str | None, email: str | None,
    address: str | None,
) -> None:
    name_clean = _clean(name, 100, "姓名")
    if not name_clean:
        raise CustomerError("姓名不能空白")
    try:
        title_enum = JobTitle(title)
    except ValueError:
        raise CustomerError("請選擇職位") from None
    email_clean = _clean(email, 255, "email")
    if email_clean is not None:
        email_clean = email_clean.lower()
        if "@" not in email_clean or email_clean.startswith("@") or email_clean.endswith("@"):
            raise CustomerError("email 格式不正確")
    ct.name = name_clean
    ct.title = title_enum.value
    ct.phone = _clean(phone, 50, "電話")
    ct.email = email_clean
    ct.address = _clean(address, 255, "地址")


def create_contact(
    db: Session, customer: Customer, *, name: str, title: str,
    phone: str | None = None, email: str | None = None, address: str | None = None,
) -> CustomerContact:
    ct = CustomerContact(customer_id=customer.id)
    _apply_contact_fields(ct, name=name, title=title, phone=phone, email=email, address=address)
    db.add(ct)
    db.flush()
    return ct


def update_contact(
    db: Session, ct: CustomerContact, *, name: str, title: str,
    phone: str | None = None, email: str | None = None, address: str | None = None,
) -> None:
    """修改聯繫人。不能換到別的客戶底下（要換就停用舊的、在新客戶新增）。"""
    _apply_contact_fields(ct, name=name, title=title, phone=phone, email=email, address=address)


def set_contact_active(db: Session, ct: CustomerContact, active: bool) -> None:
    """規則 R-07：離職改停用，不刪除。"""
    ct.is_active = active


def list_contacts(db: Session, customer: Customer, *, title: str = "") -> list[CustomerContact]:
    """某個客戶的聯繫人：可依職位篩選；啟用中的排前面。不認得的職位就當作不篩選。"""
    stmt = select(CustomerContact).where(CustomerContact.customer_id == customer.id)
    if title in {t.value for t in JobTitle}:
        stmt = stmt.where(CustomerContact.title == title)
    return list(db.scalars(stmt.order_by(CustomerContact.is_active.desc(), CustomerContact.id)))

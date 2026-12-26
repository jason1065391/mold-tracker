"""客戶相關的商業邏輯（≈ Laravel 的 Service 類別）。

所有函式都不 commit：由路由把修改和稽核紀錄放在同一個交易一起 commit。
"""

import re

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Customer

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


def _apply_fields(c: Customer, *, name: str, brand: str | None, phone: str | None, address: str | None) -> None:
    name_clean = _clean(name, 100, "公司名稱")
    if not name_clean:
        raise CustomerError("公司名稱不能空白")
    c.name = name_clean
    c.brand = _clean(brand, 100, "品牌")
    c.phone = _clean(phone, 50, "電話")
    c.address = _clean(address, 255, "地址")


def create_customer(
    db: Session, *, code: str, name: str, brand: str | None = None,
    phone: str | None = None, address: str | None = None,
) -> Customer:
    code = normalize_code(code)
    if not CODE_PATTERN.match(code):
        raise CustomerError("客戶代碼只能用英文、數字、減號，2～20 個字（例：C001）")
    if get_customer_by_code(db, code) is not None:
        raise CustomerError(f"客戶代碼 {code} 已經有人用了")
    c = Customer(code=code)
    _apply_fields(c, name=name, brand=brand, phone=phone, address=address)
    db.add(c)
    db.flush()  # 拿到 id，還沒 commit
    return c


def update_customer(
    db: Session, c: Customer, *, name: str, brand: str | None = None,
    phone: str | None = None, address: str | None = None,
) -> None:
    """修改客戶資料。客戶代碼不能改（見 models.Customer 的說明）。"""
    _apply_fields(c, name=name, brand=brand, phone=phone, address=address)


def set_customer_active(db: Session, c: Customer, active: bool) -> None:
    """規則 R-07：不刪除，只停用。"""
    c.is_active = active


def list_customers(db: Session, *, q: str = "", include_inactive: bool = True) -> list[Customer]:
    """客戶列表：可用代碼、名稱、品牌搜尋；啟用中的排前面，再依代碼排。"""
    stmt = select(Customer)
    q = q.strip()
    if q:
        # 用參數綁定（不是字串拼接），輸入什麼都只當成要找的文字，不會變成 SQL
        like = f"%{q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')}%"
        stmt = stmt.where(or_(
            Customer.code.ilike(like, escape="\\"),
            Customer.name.ilike(like, escape="\\"),
            Customer.brand.ilike(like, escape="\\"),
        ))
    if not include_inactive:
        stmt = stmt.where(Customer.is_active.is_(True))
    return list(db.scalars(stmt.order_by(Customer.is_active.desc(), Customer.code)))

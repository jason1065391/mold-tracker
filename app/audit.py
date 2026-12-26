"""寫入稽核紀錄（規則 R-05）。

用法（跟要記錄的修改放在同一個交易，一起 commit）：
    create_user(db, ...)
    audit.record(db, request, audit.USER_CREATE, actor=admin, target=user, after=audit.user_snapshot(user))
    db.commit()

為什麼放同一個交易：修改成功、紀錄卻沒寫進去（或反過來），稽核紀錄就不可信了。
"""

from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from app.logging_setup import request_id_var
from app.db import Base
from app.models import AuditLog, Customer, CustomerContact, User

# ---- 動作代碼（集中在這裡，之後查詢、做報表才不會拼錯）----
LOGIN_SUCCESS = "login.success"
LOGIN_FAILURE = "login.failure"
LOGOUT = "logout"
USER_CREATE = "user.create"
USER_DEACTIVATE = "user.deactivate"
USER_ACTIVATE = "user.activate"
SESSION_TIMEOUT = "session.timeout"
USER_PASSWORD_RESET = "user.password_reset"
CUSTOMER_CREATE = "customer.create"
CUSTOMER_UPDATE = "customer.update"
CUSTOMER_DEACTIVATE = "customer.deactivate"
CUSTOMER_ACTIVATE = "customer.activate"
CONTACT_CREATE = "contact.create"
CONTACT_UPDATE = "contact.update"
CONTACT_DEACTIVATE = "contact.deactivate"
CONTACT_ACTIVATE = "contact.activate"

ACTION_LABELS = {
    LOGIN_SUCCESS: "登入成功",
    LOGIN_FAILURE: "登入失敗",
    LOGOUT: "登出",
    USER_CREATE: "新增使用者",
    USER_DEACTIVATE: "停用使用者",
    USER_ACTIVATE: "啟用使用者",
    SESSION_TIMEOUT: "逾時登出",
    USER_PASSWORD_RESET: "重設密碼",
    CUSTOMER_CREATE: "新增客戶",
    CUSTOMER_UPDATE: "修改客戶",
    CUSTOMER_DEACTIVATE: "停用客戶",
    CUSTOMER_ACTIVATE: "啟用客戶",
    CONTACT_CREATE: "新增聯絡人",
    CONTACT_UPDATE: "修改聯絡人",
    CONTACT_DEACTIVATE: "停用聯絡人",
    CONTACT_ACTIVATE: "啟用聯絡人",
}


def user_snapshot(user: User) -> dict[str, Any]:
    """使用者寫進稽核紀錄的欄位。刻意不包含 password_hash。"""
    return {"email": user.email, "name": user.name, "role": user.role, "is_active": user.is_active}


def customer_snapshot(c: Customer) -> dict[str, Any]:
    """客戶寫進稽核紀錄的欄位。"""
    return {
        "code": c.code, "name": c.name, "brand": c.brand,
        "phone": c.phone, "address": c.address, "is_active": c.is_active,
    }


def contact_snapshot(c: CustomerContact) -> dict[str, Any]:
    """聯絡人寫進稽核紀錄的欄位（含 customer_id，才知道是哪個客戶的聯絡人）。"""
    return {
        "customer_id": c.customer_id, "name": c.name, "title": c.title,
        "phone": c.phone, "email": c.email, "is_active": c.is_active,
    }


def changed_only(before: dict[str, Any], after: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """只留下有變的欄位，稽核紀錄一眼就看得出改了什麼。"""
    keys = [k for k in after if before.get(k) != after[k]]
    return {k: before.get(k) for k in keys}, {k: after[k] for k in keys}


def client_ip(request: Request) -> str | None:
    # 本機直接連線時就是瀏覽器的 IP。
    # 之後放到 K8s Ingress 後面，要讓 uvicorn 加上 --proxy-headers 才拿得到真正的 IP
    return request.client.host if request.client else None


def record(
    db: Session,
    request: Request,
    action: str,
    *,
    actor: User | None = None,
    target: Base | None = None,  # 任何資料表的一筆資料，例如 User、Customer
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditLog:
    """新增一筆稽核紀錄（不 commit，由呼叫的人跟修改一起 commit）。"""
    entry = AuditLog(
        actor_id=actor.id if actor else None,
        action=action,
        target_type=target.__tablename__.removesuffix("s") if target is not None else None,
        target_id=target.id if target is not None else None,
        before=before,
        after=after,
        ip=client_ip(request),
        request_id=request_id_var.get(),
    )
    db.add(entry)
    return entry

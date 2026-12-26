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
from app.models import AuditLog, User

# ---- 動作代碼（集中在這裡，之後查詢、做報表才不會拼錯）----
LOGIN_SUCCESS = "login.success"
LOGIN_FAILURE = "login.failure"
LOGOUT = "logout"
USER_CREATE = "user.create"
USER_DEACTIVATE = "user.deactivate"
USER_ACTIVATE = "user.activate"
SESSION_TIMEOUT = "session.timeout"
USER_PASSWORD_RESET = "user.password_reset"

ACTION_LABELS = {
    LOGIN_SUCCESS: "登入成功",
    LOGIN_FAILURE: "登入失敗",
    LOGOUT: "登出",
    USER_CREATE: "新增使用者",
    USER_DEACTIVATE: "停用使用者",
    USER_ACTIVATE: "啟用使用者",
    SESSION_TIMEOUT: "逾時登出",
    USER_PASSWORD_RESET: "重設密碼",
}


def user_snapshot(user: User) -> dict[str, Any]:
    """使用者寫進稽核紀錄的欄位。刻意不包含 password_hash。"""
    return {"email": user.email, "name": user.name, "role": user.role, "is_active": user.is_active}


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
    target: User | None = None,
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

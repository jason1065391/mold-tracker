"""稽核紀錄查詢（只有管理員能看，對其他人隱藏）。只能看，沒有任何修改或刪除的功能。"""

from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app import audit
from app.audit_view import AuditFormatter
from app.auth import require_permission
from app.db import get_db
from app.deps import get_settings
from app.models import AuditLog, User
from app.permissions import Permission
from app.templating import templates

admin_only = require_permission(Permission.MANAGE_USERS, hide=True)
router = APIRouter(prefix="/admin/audit-logs", include_in_schema=False)

PAGE_SIZE = 200


@router.get("")
def audit_list(
    request: Request,
    action: str = "",
    admin: User = Depends(admin_only),
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
):
    actor = aliased(User)
    q = (
        select(AuditLog, actor.email)
        .outerjoin(actor, AuditLog.actor_id == actor.id)
        .order_by(AuditLog.id.desc())
        .limit(PAGE_SIZE)
    )
    # 篩選只接受已知的動作代碼（白名單），其他值當作沒篩選
    if action in audit.ACTION_LABELS:
        q = q.where(AuditLog.action == action)

    tz = ZoneInfo(settings.app_timezone)  # 規則 R-06：顯示台灣時間
    results = db.execute(q).all()
    # 內容轉成看得懂的中文（使用者決定：不顯示 JSON；Request ID 只存資料庫、畫面不顯示，
    # 之後查伺服器 log 時再用）。轉文字後模板一樣會做 HTML 跳脫，<script> 只會當文字顯示
    fmt = AuditFormatter(db, [log for log, _ in results])
    rows = [
        {
            "time": log.created_at.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S") if log.created_at else "",
            "actor": actor_email or "—",
            "action": audit.ACTION_LABELS.get(log.action, log.action),
            "target": fmt.target(log),
            "lines": fmt.lines(log.before, log.after),
            "ip": log.ip or "—",
        }
        for log, actor_email in results
    ]
    return templates.TemplateResponse(
        request,
        "admin_audit.html",
        {
            "current_user": admin,
            "rows": rows,
            "actions": audit.ACTION_LABELS,
            "selected": action if action in audit.ACTION_LABELS else "",
            "page_size": PAGE_SIZE,
        },
    )

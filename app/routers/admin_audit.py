"""稽核紀錄查詢（只有管理員能看，對其他人隱藏）。只能看，沒有任何修改或刪除的功能。"""

import json
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app import audit
from app.auth import require_permission
from app.db import get_db
from app.deps import get_settings
from app.models import AuditLog, User
from app.permissions import Permission
from app.templating import templates

admin_only = require_permission(Permission.MANAGE_USERS, hide=True)
router = APIRouter(prefix="/admin/audit-logs", include_in_schema=False)

PAGE_SIZE = 200


def _as_text(data) -> str:
    """JSON 轉成看得懂的文字。ensure_ascii=False：中文照原樣顯示，不變成 \\u6771 這種編碼。

    回傳一般字串，模板會自動做 HTML 跳脫，就算內容是 <script> 也只會當成文字顯示。
    """
    return json.dumps(data, ensure_ascii=False) if data else ""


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
    rows = [
        {
            "time": log.created_at.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S") if log.created_at else "",
            "actor": actor_email or "—",
            "action": audit.ACTION_LABELS.get(log.action, log.action),
            "target": f"{log.target_type} #{log.target_id}" if log.target_type else "—",
            "before": _as_text(log.before),
            "after": _as_text(log.after),
            "ip": log.ip or "—",
            "request_id": log.request_id or "—",
        }
        for log, actor_email in db.execute(q)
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

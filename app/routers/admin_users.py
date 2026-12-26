"""使用者管理（只有管理員能用）（≈ Laravel 的 Admin\\UserController）。

整個 router 都掛上 MANAGE_USERS 權限檢查，裡面的每個路由不用再各自檢查，
也不會因為新增路由時忘了加檢查而出現漏洞。
"""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.auth import require_permission
from app.db import get_db
from app.models import Role, User
from app.permissions import Permission
from app.templating import templates
from app.users import UserError, create_user, list_users, set_active

# hide=True：非管理員看到的是「找不到頁面」，不會知道有使用者管理這個功能
admin_only = require_permission(Permission.MANAGE_USERS, hide=True)
router = APIRouter(prefix="/admin/users", include_in_schema=False)


def _render_list(request: Request, db: Session, admin: User, *, error=None, form=None, status=200):
    return templates.TemplateResponse(
        request,
        "admin_users.html",
        {
            "current_user": admin,
            "users": list_users(db),
            "roles": list(Role),
            "error": error,
            "form": form or {},
        },
        status_code=status,
    )


@router.get("")
def user_list(request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return _render_list(request, db, admin)


@router.post("")
def user_create(
    request: Request,
    email: str = Form(""),
    name: str = Form(""),
    password: str = Form(""),
    role: str = Form(""),
    admin: User = Depends(admin_only),
    db: Session = Depends(get_db),
):
    form = {"email": email, "name": name, "role": role}  # 失敗時把填過的值帶回去（密碼不帶）
    try:
        role_enum = Role(role)
    except ValueError:
        return _render_list(request, db, admin, error="請選擇角色", form=form, status=400)
    try:
        create_user(db, email=email, name=name, password=password, role=role_enum)
    except UserError as exc:
        db.rollback()
        return _render_list(request, db, admin, error=str(exc), form=form, status=400)
    db.commit()
    return RedirectResponse("/admin/users", status_code=303)


@router.post("/{user_id}/active")
def user_set_active(
    request: Request,
    user_id: int,
    active: bool = Form(...),
    admin: User = Depends(admin_only),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target is None:
        return _render_list(request, db, admin, error="找不到這個使用者", status=404)
    try:
        set_active(db, target=target, active=active, actor=admin)
    except UserError as exc:
        return _render_list(request, db, admin, error=str(exc), status=400)
    db.commit()
    return RedirectResponse("/admin/users", status_code=303)

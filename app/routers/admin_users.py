"""使用者管理（只有管理員能用）（≈ Laravel 的 Admin\\UserController）。

整個 router 都掛上 MANAGE_USERS 權限檢查，裡面的每個路由不用再各自檢查，
也不會因為新增路由時忘了加檢查而出現漏洞。
"""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app import audit
from app.auth import SESSION_VERSION_KEY, require_permission
from app.db import get_db
from app.models import Role, User
from app.permissions import Permission
from app.templating import templates
from app.users import UserError, create_user, list_users, reset_password, set_active, update_user

# hide=True：非管理員看到的是「找不到頁面」，不會知道有使用者管理這個功能
admin_only = require_permission(Permission.MANAGE_USERS, hide=True)
router = APIRouter(prefix="/admin/users", include_in_schema=False)


def _render_list(request: Request, db: Session, admin: User, *, error=None, notice=None, status=200):
    return templates.TemplateResponse(
        request,
        "admin_users.html",
        {
            "current_user": admin,
            "users": list_users(db),
            "error": error,
            "notice": notice,
        },
        status_code=status,
    )


def _render_new(request: Request, admin: User, *, error=None, form=None, status=200):
    return templates.TemplateResponse(
        request, "admin_user_new.html",
        {"current_user": admin, "roles": list(Role), "error": error, "form": form or {}},
        status_code=status,
    )


@router.get("")
def user_list(request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return _render_list(request, db, admin)


@router.get("/new")
def user_new(request: Request, admin: User = Depends(admin_only)):
    return _render_new(request, admin)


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
        return _render_new(request, admin, error="請選擇角色", form=form, status=400)
    try:
        user = create_user(db, email=email, name=name, password=password, role=role_enum)
    except UserError as exc:
        db.rollback()
        return _render_new(request, admin, error=str(exc), form=form, status=400)
    audit.record(db, request, audit.USER_CREATE, actor=admin, target=user, after=audit.user_snapshot(user))
    db.commit()  # 新增使用者和稽核紀錄在同一個交易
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
    before = audit.user_snapshot(target)
    try:
        set_active(db, target=target, active=active, actor=admin)
    except UserError as exc:
        return _render_list(request, db, admin, error=str(exc), status=400)
    if before["is_active"] != target.is_active:  # 狀態真的有變才記
        action = audit.USER_ACTIVATE if active else audit.USER_DEACTIVATE
        audit.record(db, request, action, actor=admin, target=target,
                     before=before, after=audit.user_snapshot(target))
    db.commit()
    return RedirectResponse("/admin/users", status_code=303)


@router.post("/{user_id}/password")
def user_reset_password(
    request: Request,
    user_id: int,
    new_password: str = Form(""),
    admin: User = Depends(admin_only),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target is None:
        return _render_list(request, db, admin, error="找不到這個使用者", status=404)
    try:
        reset_password(db, target=target, new_password=new_password)
    except UserError as exc:
        return _render_list(request, db, admin, error=str(exc), status=400)
    # 稽核紀錄只記「誰幫誰重設了密碼」，絕不記密碼內容
    audit.record(db, request, audit.USER_PASSWORD_RESET, actor=admin, target=target)
    db.commit()
    if target.id == admin.id:
        # 管理員改自己的密碼：其他裝置登出，但目前這個瀏覽器保持登入
        request.session[SESSION_VERSION_KEY] = target.session_version
    return _render_list(request, db, admin, notice=f"已重設 {target.email} 的密碼，他所有已登入的裝置都已登出")


def _render_edit(request: Request, admin: User, target: User, *, error=None, form=None, status=200):
    form = form or {"email": target.email, "name": target.name, "role": target.role}
    return templates.TemplateResponse(
        request, "admin_user_edit.html",
        {"current_user": admin, "target": target, "roles": list(Role), "error": error, "form": form},
        status_code=status,
    )


@router.get("/{user_id}/edit")
def user_edit(request: Request, user_id: int, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        return _render_list(request, db, admin, error="找不到這個使用者", status=404)
    return _render_edit(request, admin, target)


@router.post("/{user_id}")
def user_update(
    request: Request,
    user_id: int,
    email: str = Form(""),
    name: str = Form(""),
    role: str = Form(""),
    admin: User = Depends(admin_only),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target is None:
        return _render_list(request, db, admin, error="找不到這個使用者", status=404)
    form = {"email": email, "name": name, "role": role}
    before = audit.user_snapshot(target)
    try:
        update_user(db, target=target, email=email, name=name, role=Role(role), actor=admin)
    except ValueError as exc:  # UserError，或 Role() 不認得的角色
        db.rollback()
        db.refresh(target)
        msg = str(exc) if isinstance(exc, UserError) else "請選擇角色"
        return _render_edit(request, admin, target, error=msg, form=form, status=400)
    old, new = audit.changed_only(before, audit.user_snapshot(target))
    if new:
        audit.record(db, request, audit.USER_UPDATE, actor=admin, target=target, before=old, after=new)
    db.commit()
    return RedirectResponse("/admin/users", status_code=303)

"""客戶頁面（≈ Laravel 的 CustomerController）。

權限（ARCHITECTURE.md 第 3 節）：
- 看：所有登入的人（VIEW_ALL）
- 新增／修改／停用：管理員、PM、主管（EDIT_CUSTOMERS）
  工程師、老闆看得到客戶頁，所以改不了時回 403「沒有權限」，不用隱藏（hide=False）
"""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from starlette.exceptions import HTTPException
from sqlalchemy.orm import Session

from app import audit
from app.auth import require_permission
from app.customers import (
    CustomerError, create_customer, list_customers, set_customer_active, update_customer,
)
from app.db import get_db
from app.models import Customer, User
from app.permissions import Permission
from app.templating import templates

viewer = require_permission(Permission.VIEW_ALL)
editor = require_permission(Permission.EDIT_CUSTOMERS)
router = APIRouter(prefix="/customers", include_in_schema=False)


def _render_list(request, db, user, *, q=""):
    return templates.TemplateResponse(
        request, "customers.html",
        {"current_user": user, "customers": list_customers(db, q=q), "q": q},
    )


def _render_new(request, user, *, error=None, form=None, status=200):
    return templates.TemplateResponse(
        request, "customer_new.html",
        {"current_user": user, "error": error, "form": form or {}},
        status_code=status,
    )


def _render_detail(request, user, c: Customer, *, error=None, notice=None, form=None, status=200):
    return templates.TemplateResponse(
        request, "customer_detail.html",
        {"current_user": user, "c": c, "error": error, "notice": notice, "form": form},
        status_code=status,
    )


def _get_or_404(db: Session, customer_id: int) -> Customer:
    c = db.get(Customer, customer_id)
    if c is None:
        raise HTTPException(status_code=404)  # 交給 main.py 統一顯示「找不到頁面」
    return c


@router.get("")
def customer_list(request: Request, q: str = "", user: User = Depends(viewer), db: Session = Depends(get_db)):
    return _render_list(request, db, user, q=q[:100])


# 要放在 /{customer_id} 前面，不然 "new" 會被當成客戶 id
@router.get("/new")
def customer_new(request: Request, user: User = Depends(editor)):
    return _render_new(request, user)


@router.post("")
def customer_create(
    request: Request,
    code: str = Form(""), name: str = Form(""), brand: str = Form(""),
    phone: str = Form(""), address: str = Form(""),
    user: User = Depends(editor), db: Session = Depends(get_db),
):
    form = {"code": code, "name": name, "brand": brand, "phone": phone, "address": address}
    try:
        c = create_customer(db, code=code, name=name, brand=brand, phone=phone, address=address)
    except CustomerError as exc:
        db.rollback()
        return _render_new(request, user, error=str(exc), form=form, status=400)
    audit.record(db, request, audit.CUSTOMER_CREATE, actor=user, target=c, after=audit.customer_snapshot(c))
    db.commit()
    return RedirectResponse(f"/customers/{c.id}", status_code=303)


@router.get("/{customer_id}")
def customer_detail(request: Request, customer_id: int, user: User = Depends(viewer), db: Session = Depends(get_db)):
    return _render_detail(request, user, _get_or_404(db, customer_id))


@router.post("/{customer_id}")
def customer_update(
    request: Request, customer_id: int,
    name: str = Form(""), brand: str = Form(""), phone: str = Form(""), address: str = Form(""),
    user: User = Depends(editor), db: Session = Depends(get_db),
):
    c = _get_or_404(db, customer_id)
    before = audit.customer_snapshot(c)
    try:
        update_customer(db, c, name=name, brand=brand, phone=phone, address=address)
    except CustomerError as exc:
        db.rollback()
        db.refresh(c)
        form = {"name": name, "brand": brand, "phone": phone, "address": address}
        return _render_detail(request, user, c, error=str(exc), form=form, status=400)
    old, new = audit.changed_only(before, audit.customer_snapshot(c))
    if new:  # 真的有改才記，按了「儲存」但沒改任何東西就不記
        audit.record(db, request, audit.CUSTOMER_UPDATE, actor=user, target=c, before=old, after=new)
    db.commit()
    return _render_detail(request, user, c, notice="已儲存" if new else "沒有修改任何欄位")


@router.post("/{customer_id}/active")
def customer_set_active(
    request: Request, customer_id: int, active: bool = Form(...), back: str = Form(""),
    user: User = Depends(editor), db: Session = Depends(get_db),
):
    c = _get_or_404(db, customer_id)
    if c.is_active != active:
        set_customer_active(db, c, active)
        action = audit.CUSTOMER_ACTIVATE if active else audit.CUSTOMER_DEACTIVATE
        audit.record(db, request, action, actor=user, target=c,
                     before={"is_active": not active}, after={"is_active": active})
        db.commit()
    # 從列表按的就回列表。只認固定值 "list"，不接受任意網址（避免被拿來導到別的網站）
    return RedirectResponse("/customers" if back == "list" else f"/customers/{c.id}", status_code=303)

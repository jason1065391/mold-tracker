"""模具專案頁面（≈ Laravel 的 ProjectController）。

權限（ARCHITECTURE.md 第 3 節）：
- 看：所有登入的人（VIEW_ALL）：列表、專案頁（只看得到文字）
- 新增／修改／結案：管理員、PM、主管（EDIT_PROJECTS）；第一版 PM 可以改所有專案

網址（1c-4 改版：查看＋修改同一頁，使用者決定）：
- /projects              列表
- /projects/new          新增
- /projects/{id}         專案頁：有權限的人打開就是表單，改完按一個「儲存」
- POST /projects/{id}    儲存（含預計、實際日期；階段依實際日期自動變）
- POST /projects/{id}/close   結案；/reopen 重新開啟
- /projects/{id}/edit    舊網址，轉到 /projects/{id}
結案後只能看不能改。
"""

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from app import audit
from app.auth import require_permission
from app.db import get_db
from app.deps import get_today
from app.models import PROJECT_ACTUAL_FIELDS, PROJECT_DATE_FIELDS, Molding, Project, Stage, User
from app.permissions import Permission, has_permission
from app.projects import (
    ACTUAL_FIELDS, DATE_FIELDS, ProjectError, ProjectInput, active_contacts, active_customers,
    close_project, create_project, list_projects, next_milestone, pm_candidates, reopen_project,
    update_project,
)
from app.templating import templates

viewer = require_permission(Permission.VIEW_ALL)
editor = require_permission(Permission.EDIT_PROJECTS)
router = APIRouter(prefix="/projects", include_in_schema=False)

TEXT_FIELDS = ["name", "customer_id", "contact_id", "pm_id", "molding", "notes"]


def _get_or_404(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404)
    return p


def _parse_date(value: str, label: str) -> date | None:
    value = (value or "").strip()
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        raise ProjectError(f"{label}格式不正確") from None


def _to_int(value: str) -> int | None:
    value = (value or "").strip()
    return int(value) if value.isdigit() else None


async def _read_form(request: Request, *, with_actuals: bool) -> tuple[ProjectInput | None, dict, str | None]:
    """讀表單。日期和下拉選單一律先當文字收，自己轉換，格式不對時顯示中文錯誤，而不是 422。

    回傳 (資料, 原始值, 錯誤)：原始值用來在出錯時把使用者填的東西放回表單。
    材料＋料號是同名的多個欄位（item_material、item_part_number），一行一組。
    """
    form = await request.form()
    raw: dict = {k: str(form.get(k, "")) for k in TEXT_FIELDS + DATE_FIELDS + ACTUAL_FIELDS}
    materials = [str(v) for v in form.getlist("item_material")]
    parts = [str(v) for v in form.getlist("item_part_number")]
    n = max(len(materials), len(parts))
    raw["items"] = [(materials[i] if i < len(materials) else "", parts[i] if i < len(parts) else "")
                    for i in range(n)]
    try:
        dates = {f: _parse_date(raw[f], label) for f, label in PROJECT_DATE_FIELDS}
        actuals = ({a: _parse_date(raw[a], f"實際{label}") for _, a, label in PROJECT_ACTUAL_FIELDS}
                   if with_actuals else None)
    except ProjectError as exc:
        return None, raw, str(exc)
    data = ProjectInput(
        name=raw["name"], customer_id=_to_int(raw["customer_id"]), contact_id=_to_int(raw["contact_id"]),
        pm_id=_to_int(raw["pm_id"]), molding=raw["molding"], items=raw["items"], notes=raw["notes"],
        dates=dates, actuals=actuals,
    )
    return data, raw, None


def _form_from_project(p: Project) -> dict:
    iso = lambda d: d.isoformat() if d else ""  # noqa: E731
    return {
        "name": p.name, "customer_id": str(p.customer_id), "contact_id": str(p.contact_id or ""),
        "pm_id": str(p.pm_id), "molding": p.molding, "notes": p.notes or "",
        "items": [(i.material, i.part_number) for i in p.items],
        **{f: iso(getattr(p, f)) for f in DATE_FIELDS + ACTUAL_FIELDS},
    }


def _render_page(request, db, user, today: date, *, p: Project | None = None, error=None, form=None, status=200):
    """新增頁和專案頁共用一個樣板。

    editable：有編輯權限、而且（新增 或 專案沒結案）→ 顯示輸入框；否則只顯示文字。
    """
    can_edit = has_permission(user.role, Permission.EDIT_PROJECTS)
    editable = can_edit and (p is None or not p.is_closed)
    if form is None:
        form = _form_from_project(p) if p else {"molding": Molding.SINGLE.value, "items": [("", "")]}
    ctx = {"current_user": user, "p": p, "error": error, "form": form, "today": today,
           "can_edit": can_edit, "editable": editable,
           "date_fields": PROJECT_DATE_FIELDS,
           "actual_of": {f: a for f, a, _ in PROJECT_ACTUAL_FIELDS},
           "milestone": next_milestone(p, today) if p else None,
           "moldings": list(Molding)}
    if editable:
        customers, contacts, pms = active_customers(db), active_contacts(db), pm_candidates(db)
        # 原本選的客戶／聯繫人／PM 就算後來停用了，也要留在選單裡，不然一存檔就被換掉
        if p is not None:
            if p.customer not in customers:
                customers.append(p.customer)
            if p.contact is not None and p.contact not in contacts:
                contacts.append(p.contact)
            if p.pm not in pms:
                pms.append(p.pm)
        ctx |= {"customers": customers, "contacts": contacts, "pms": pms}
    return templates.TemplateResponse(request, "project_page.html", ctx, status_code=status)


@router.get("")
def project_list(
    request: Request, q: str = "", stage: str = "", customer: str = "", molding: str = "", closed: str = "",
    user: User = Depends(viewer), db: Session = Depends(get_db), today: date = Depends(get_today),
):
    q = q[:100]
    include_closed = closed == "1"
    projects = list_projects(db, q=q, stage=stage, customer_id=_to_int(customer), molding=molding,
                             include_closed=include_closed)
    return templates.TemplateResponse(
        request, "projects.html",
        {"current_user": user, "projects": projects,
         "milestones": {p.id: next_milestone(p, today) for p in projects},
         "q": q, "stage": stage, "customer": customer, "molding": molding, "closed": include_closed,
         "stages": list(Stage), "moldings": list(Molding), "customers": active_customers(db)},
    )


# 要放在 /{project_id} 前面，不然 "new" 會被當成專案 id
@router.get("/new")
def project_new(
    request: Request, user: User = Depends(editor), db: Session = Depends(get_db), today: date = Depends(get_today),
):
    return _render_page(request, db, user, today)


@router.post("")
async def project_create(
    request: Request, user: User = Depends(editor),
    db: Session = Depends(get_db), today: date = Depends(get_today),
):
    data, raw, error = await _read_form(request, with_actuals=False)
    try:
        if error:
            raise ProjectError(error)
        p = create_project(db, data, today=today)
    except ProjectError as exc:
        db.rollback()
        return _render_page(request, db, user, today, error=str(exc), form=raw, status=400)
    except IntegrityError:
        # 兩個人同時新增，算到同一個編號：第二個人被資料庫的唯一限制擋下來
        db.rollback()
        return _render_page(request, db, user, today, error="專案編號剛好被別人用掉了，請再按一次「新增」",
                            form=raw, status=409)
    audit.record(db, request, audit.PROJECT_CREATE, actor=user, target=p, after=audit.project_snapshot(p))
    db.commit()
    return RedirectResponse(f"/projects/{p.id}", status_code=303)


@router.get("/{project_id}")
def project_page(
    request: Request, project_id: int,
    user: User = Depends(viewer), db: Session = Depends(get_db), today: date = Depends(get_today),
):
    return _render_page(request, db, user, today, p=_get_or_404(db, project_id))


@router.get("/{project_id}/edit")
def project_edit_redirect(project_id: int, user: User = Depends(editor)):
    """舊的修改頁網址（改版前），轉到專案頁。"""
    return RedirectResponse(f"/projects/{project_id}", status_code=303)


@router.post("/{project_id}")
async def project_update(
    request: Request, project_id: int,
    user: User = Depends(editor), db: Session = Depends(get_db), today: date = Depends(get_today),
):
    p = _get_or_404(db, project_id)
    before = audit.project_snapshot(p)
    data, raw, error = await _read_form(request, with_actuals=True)
    try:
        if error:
            raise ProjectError(error)
        update_project(db, p, data, today=today)
    except ProjectError as exc:
        db.rollback()
        db.refresh(p)
        # 結案的專案不放回使用者填的值（畫面是唯讀）
        return _render_page(request, db, user, today, p=p, error=str(exc),
                            form=None if p.is_closed else raw, status=400)
    old, new = audit.changed_only(before, audit.project_snapshot(p))
    if new:
        audit.record(db, request, audit.PROJECT_UPDATE, actor=user, target=p, before=old, after=new)
    db.commit()
    return RedirectResponse(f"/projects/{p.id}", status_code=303)


@router.post("/{project_id}/close")
def project_close(
    request: Request, project_id: int, reason: str = Form(""),
    user: User = Depends(editor), db: Session = Depends(get_db), today: date = Depends(get_today),
):
    p = _get_or_404(db, project_id)
    try:
        close_project(p, reason=reason, now=datetime.now(timezone.utc))
    except ProjectError as exc:
        db.rollback()
        db.refresh(p)
        return _render_page(request, db, user, today, p=p, error=str(exc), status=400)
    audit.record(db, request, audit.PROJECT_CLOSE, actor=user, target=p,
                 before={"status": "active"}, after={"status": p.status, "reason": p.closed_reason})
    db.commit()
    return RedirectResponse(f"/projects/{p.id}", status_code=303)


@router.post("/{project_id}/reopen")
def project_reopen(
    request: Request, project_id: int,
    user: User = Depends(editor), db: Session = Depends(get_db), today: date = Depends(get_today),
):
    p = _get_or_404(db, project_id)
    old_reason = p.closed_reason
    try:
        reopen_project(p)
    except ProjectError as exc:
        db.rollback()
        db.refresh(p)
        return _render_page(request, db, user, today, p=p, error=str(exc), status=400)
    audit.record(db, request, audit.PROJECT_REOPEN, actor=user, target=p,
                 before={"status": "closed", "reason": old_reason}, after={"status": p.status})
    db.commit()
    return RedirectResponse(f"/projects/{p.id}", status_code=303)

"""模具專案頁面（≈ Laravel 的 ProjectController）。

權限（ARCHITECTURE.md 第 3 節）：
- 看：所有登入的人（VIEW_ALL）：列表、查看
- 新增／修改：管理員、PM、主管（EDIT_PROJECTS）；第一版 PM 可以改所有專案

網址：
- /projects              列表（每列：查看、修改）
- /projects/new          新增
- /projects/{id}         查看
- /projects/{id}/edit    修改
"""

from datetime import date

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from app import audit
from app.auth import require_permission
from app.db import get_db
from app.deps import get_today
from app.models import PROJECT_DATE_FIELDS, Molding, Project, Stage, User
from app.permissions import Permission
from app.projects import (
    ProjectError, ProjectInput, active_contacts, active_customers, create_project,
    list_projects, next_milestone, pm_candidates, update_project,
)
from app.templating import templates

viewer = require_permission(Permission.VIEW_ALL)
editor = require_permission(Permission.EDIT_PROJECTS)
router = APIRouter(prefix="/projects", include_in_schema=False)

# 表單欄位名稱 = 資料表欄位名稱
DATE_FIELDS = [f for f, _ in PROJECT_DATE_FIELDS]


def _get_or_404(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404)
    return p


def _to_int(value: str) -> int | None:
    value = (value or "").strip()
    return int(value) if value.isdigit() else None


async def _read_form(request: Request) -> tuple[ProjectInput, dict]:
    """讀表單。日期和下拉選單一律先當文字收，自己轉換，格式不對時顯示中文錯誤，而不是 422。"""
    form = await request.form()
    raw = {k: str(form.get(k, "")) for k in
           ["name", "customer_id", "contact_id", "pm_id", "part_numbers", "molding",
            "material_1", "material_2", *DATE_FIELDS]}
    dates: dict[str, date | None] = {}
    for field, label in PROJECT_DATE_FIELDS:
        value = raw[field].strip()
        try:
            dates[field] = date.fromisoformat(value) if value else None
        except ValueError:
            raise ProjectError(f"{label}格式不正確") from None
    data = ProjectInput(
        name=raw["name"], customer_id=_to_int(raw["customer_id"]), contact_id=_to_int(raw["contact_id"]),
        pm_id=_to_int(raw["pm_id"]), part_numbers=raw["part_numbers"], molding=raw["molding"],
        material_1=raw["material_1"], material_2=raw["material_2"], **dates,
    )
    return data, raw


def _render_form(request, db, user, *, p=None, error=None, form=None, status=200):
    if form is None:
        if p is None:
            form = {"molding": Molding.SINGLE.value}
        else:
            form = {
                "name": p.name, "customer_id": str(p.customer_id), "contact_id": str(p.contact_id or ""),
                "pm_id": str(p.pm_id), "part_numbers": p.part_numbers or "", "molding": p.molding,
                "material_1": p.material_1 or "", "material_2": p.material_2 or "",
                **{f: (getattr(p, f).isoformat() if getattr(p, f) else "") for f in DATE_FIELDS},
            }
    customers = active_customers(db)
    contacts = active_contacts(db)
    pms = pm_candidates(db)
    # 修改時，原本選的客戶／聯繫人／PM 就算後來停用了，也要留在選單裡，不然一存檔就被換掉
    if p is not None:
        if p.customer not in customers:
            customers.append(p.customer)
        if p.contact is not None and p.contact not in contacts:
            contacts.append(p.contact)
        if p.pm not in pms:
            pms.append(p.pm)
    return templates.TemplateResponse(
        request, "project_form.html",
        {"current_user": user, "p": p, "error": error, "form": form,
         "customers": customers, "contacts": contacts, "pms": pms,
         "moldings": list(Molding), "date_fields": PROJECT_DATE_FIELDS},
        status_code=status,
    )


@router.get("")
def project_list(
    request: Request, q: str = "", stage: str = "", customer: str = "", molding: str = "",
    user: User = Depends(viewer), db: Session = Depends(get_db), today: date = Depends(get_today),
):
    q = q[:100]
    projects = list_projects(db, q=q, stage=stage, customer_id=_to_int(customer), molding=molding)
    return templates.TemplateResponse(
        request, "projects.html",
        {"current_user": user, "projects": projects,
         "milestones": {p.id: next_milestone(p, today) for p in projects},
         "q": q, "stage": stage, "customer": customer, "molding": molding,
         "stages": list(Stage), "moldings": list(Molding), "customers": active_customers(db)},
    )


# 要放在 /{project_id} 前面，不然 "new" 會被當成專案 id
@router.get("/new")
def project_new(request: Request, user: User = Depends(editor), db: Session = Depends(get_db)):
    return _render_form(request, db, user)


@router.post("")
async def project_create(
    request: Request, user: User = Depends(editor),
    db: Session = Depends(get_db), today: date = Depends(get_today),
):
    raw: dict = {}
    try:
        data, raw = await _read_form(request)
        p = create_project(db, data, today=today)
    except ProjectError as exc:
        db.rollback()
        return _render_form(request, db, user, error=str(exc), form=raw or None, status=400)
    except IntegrityError:
        # 兩個人同時新增，算到同一個編號：第二個人被資料庫的唯一限制擋下來
        db.rollback()
        return _render_form(request, db, user, error="專案編號剛好被別人用掉了，請再按一次「新增」",
                            form=raw, status=409)
    audit.record(db, request, audit.PROJECT_CREATE, actor=user, target=p, after=audit.project_snapshot(p))
    db.commit()
    return RedirectResponse(f"/projects/{p.id}", status_code=303)


@router.get("/{project_id}")
def project_detail(
    request: Request, project_id: int,
    user: User = Depends(viewer), db: Session = Depends(get_db), today: date = Depends(get_today),
):
    p = _get_or_404(db, project_id)
    return templates.TemplateResponse(
        request, "project_detail.html",
        {"current_user": user, "p": p, "date_fields": PROJECT_DATE_FIELDS,
         "milestone": next_milestone(p, today), "today": today},
    )


@router.get("/{project_id}/edit")
def project_edit(request: Request, project_id: int, user: User = Depends(editor), db: Session = Depends(get_db)):
    return _render_form(request, db, user, p=_get_or_404(db, project_id))


@router.post("/{project_id}")
async def project_update(
    request: Request, project_id: int, user: User = Depends(editor), db: Session = Depends(get_db),
):
    p = _get_or_404(db, project_id)
    before = audit.project_snapshot(p)
    raw: dict = {}
    try:
        data, raw = await _read_form(request)
        update_project(db, p, data)
    except ProjectError as exc:
        db.rollback()
        db.refresh(p)
        return _render_form(request, db, user, p=p, error=str(exc), form=raw or None, status=400)
    old, new = audit.changed_only(before, audit.project_snapshot(p))
    if new:
        audit.record(db, request, audit.PROJECT_UPDATE, actor=user, target=p, before=old, after=new)
    db.commit()
    return RedirectResponse(f"/projects/{p.id}", status_code=303)

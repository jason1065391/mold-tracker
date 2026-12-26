"""一般頁面。1b-2 只有首頁，1c 之後加專案、任務等頁面。"""

from fastapi import APIRouter, Depends, Request

from app.auth import require_user
from app.models import Role, User
from app.templating import templates

router = APIRouter(include_in_schema=False)


@router.get("/")
def home(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse(
        request, "home.html", {"user": user, "role_label": Role(user.role).label}
    )

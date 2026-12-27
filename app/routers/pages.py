"""一般頁面：首頁。"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.auth import require_user
from app.db import get_db
from app.models import Stage, User
from app.projects import count_by_stage
from app.templating import templates

router = APIRouter(include_in_schema=False)


@router.get("/")
def home(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    counts = count_by_stage(db)
    return templates.TemplateResponse(
        request, "home.html",
        {"current_user": user, "stages": list(Stage), "counts": counts, "total": sum(counts.values())},
    )

"""登入、登出頁面（≈ Laravel 的 LoginController）。"""

import logging

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app import auth
from app.db import get_db
from app.models import User
from app.templating import templates

logger = logging.getLogger(__name__)
router = APIRouter(include_in_schema=False)  # 網頁不放進 /docs 的 API 文件


@router.get("/login")
def login_page(request: Request, next: str = "/", user: User | None = Depends(auth.get_current_user)):
    if user is not None:  # 已經登入就不用再看登入頁
        return RedirectResponse(auth.next_path_for(user, next), status_code=303)
    return templates.TemplateResponse(request, "login.html", {"next": auth.safe_next_path(next)})


@router.post("/login")
def login_submit(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    next: str = Form("/"),
    db: Session = Depends(get_db),
):
    user = auth.authenticate(db, email, password)
    if user is None:
        # log 只記 email 不記密碼；1b-4 會再加稽核紀錄和指標
        logger.info("login failed email=%s", email.strip().lower()[:255])
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "帳號或密碼錯誤", "email": email, "next": auth.safe_next_path(next)},
            status_code=400,
        )
    auth.login(request, user)
    logger.info("login ok user_id=%s", user.id)
    # 303：告訴瀏覽器「改用 GET 去下一頁」，重新整理時才不會再送一次表單
    return RedirectResponse(auth.next_path_for(user, next), status_code=303)


@router.post("/logout")
def logout(
    request: Request,
    user: User | None = Depends(auth.get_current_user),
    db: Session = Depends(get_db),
):
    # 登出用 POST 不用 GET：GET 的話別的網站放一張 <img src="/logout"> 就能把人登出
    auth.logout(request, user)
    db.commit()
    return RedirectResponse("/login", status_code=303)

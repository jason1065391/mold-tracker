"""CSRF 防護（≈ Laravel 的 @csrf ＋ VerifyCsrfToken middleware）。

每次登入（以及還沒登入時）都有一組隨機 token 存在 session 裡，
所有 POST 表單都要帶 <input type="hidden" name="csrf_token">，伺服器比對一致才接受。

擋住兩種情況：
1. CSRF 攻擊：別的網站偷偷用你的登入身分送表單（他拿不到 token）
2. 舊分頁：登出、換帳號之後，舊分頁的表單 token 已經作廢，不會用錯的身分送出去
"""

import logging
import secrets

from fastapi import Request

SESSION_CSRF_KEY = "csrf"
FORM_FIELD = "csrf_token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

security_logger = logging.getLogger("app.security")


class CsrfFailed(Exception):
    """token 不對或沒有。main.py 會轉成「頁面已過期」（≈ Laravel 的 419）。"""


def get_token(request: Request) -> str:
    """取得這個 session 的 token，沒有就產生一個。模板裡用 {{ csrf_input(request) }}。"""
    token = request.session.get(SESSION_CSRF_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        request.session[SESSION_CSRF_KEY] = token
    return token


async def verify_csrf(request: Request) -> None:
    """全站的依賴：所有會改資料的請求（POST 等）都要檢查 token。"""
    if request.method in SAFE_METHODS:
        return
    expected = request.session.get(SESSION_CSRF_KEY)
    form = await request.form()
    sent = form.get(FORM_FIELD)
    # compare_digest：比對時間固定，不讓人從回應快慢一個字一個字猜出 token
    if not expected or not isinstance(sent, str) or not secrets.compare_digest(expected, sent):
        security_logger.warning(
            "csrf check failed method=%s path=%s has_session_token=%s",
            request.method, request.url.path, bool(expected),
        )
        raise CsrfFailed()

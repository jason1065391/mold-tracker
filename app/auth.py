"""登入狀態（≈ Laravel 的 Auth facade）。

登入後只在 session 存使用者 id（session 放在加密簽章的 cookie 裡）：
- 別人改不了 cookie 內容（改了簽章就對不上）
- 每個請求都回資料庫確認帳號還在、還啟用 → 管理員停用帳號後，下一個請求就登不進來
"""

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.security import dummy_verify, verify_password
from app.users import get_user_by_email

SESSION_USER_KEY = "uid"


class LoginRequired(Exception):
    """需要登入。main.py 會把它轉成「導向登入頁」。"""

    def __init__(self, next_path: str = "/"):
        self.next_path = next_path


def authenticate(db: Session, email: str, password: str) -> User | None:
    """檢查帳號密碼（≈ Auth::attempt 的前半段）。成功回傳使用者，失敗回傳 None。

    帳號不存在、密碼錯誤、帳號停用，一律回 None：
    畫面上只說「帳號或密碼錯誤」，不讓人猜出哪些 email 有註冊。
    """
    user = get_user_by_email(db, email)
    if user is None:
        dummy_verify()  # 讓回應時間跟「密碼錯誤」差不多
        return None
    if not verify_password(password, user.password_hash):
        return None
    if not user.is_active:
        return None
    return user


def login(request: Request, user: User) -> None:
    # 先清空舊的 session 再寫入，避免沿用登入前的 session 內容
    request.session.clear()
    request.session[SESSION_USER_KEY] = user.id


def logout(request: Request) -> None:
    request.session.clear()


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """目前登入的使用者；沒登入或帳號已停用回傳 None（≈ Auth::user()）。"""
    uid = request.session.get(SESSION_USER_KEY)
    if uid is None:
        return None
    user = db.get(User, uid)
    if user is None or not user.is_active:
        request.session.clear()  # 帳號被刪或停用：順便把 session 清掉
        return None
    return user


def require_user(request: Request, user: User | None = Depends(get_current_user)) -> User:
    """一定要登入才能看的頁面用這個（≈ Laravel 的 auth middleware）。"""
    if user is None:
        raise LoginRequired(next_path=request.url.path)
    return user


def safe_next_path(value: str | None) -> str:
    """登入後要回到的頁面，只接受站內路徑。

    為什麼：如果接受任意網址，壞人可以寄 /login?next=https://假網站 給同事，
    登入完被導到假網站（開放式重導向漏洞）。
    """
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"

"""登入狀態（≈ Laravel 的 Auth facade）。

登入後只在 session 存使用者 id（session 放在加密簽章的 cookie 裡）：
- 別人改不了 cookie 內容（改了簽章就對不上）
- 每個請求都回資料庫確認帳號還在、還啟用 → 管理員停用帳號後，下一個請求就登不進來
"""

import logging
from collections.abc import Callable

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.permissions import HIDDEN_PATH_PREFIXES, Permission, has_permission
from app.security import dummy_verify, verify_password
from app.users import get_user_by_email

SESSION_USER_KEY = "uid"
SESSION_VERSION_KEY = "ver"

# 安全相關事件（權限不足等）用獨立的 logger，之後在 Loki / Grafana 可以單獨篩出來
security_logger = logging.getLogger("app.security")


class PermissionDenied(Exception):
    """已登入但權限不夠。main.py 會轉成 403；hide=True 時轉成 404「找不到頁面」。"""

    def __init__(self, user: User, hide: bool = False):
        self.user = user  # 頁面上方的選單要用
        self.hide = hide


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
    request.session[SESSION_VERSION_KEY] = user.session_version


def revoke_sessions(user: User) -> None:
    """讓這個使用者所有已發出的 cookie 失效（所有裝置都會被登出）。呼叫的人要自己 commit。"""
    user.session_version += 1


def logout(request: Request, user: User | None) -> None:
    if user is not None:
        # 只刪瀏覽器的 cookie 不夠：cookie 若被偷走複製，還是能用到過期為止
        revoke_sessions(user)
    request.session.clear()


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """目前登入的使用者；沒登入或帳號已停用回傳 None（≈ Auth::user()）。"""
    uid = request.session.get(SESSION_USER_KEY)
    if uid is None:
        return None
    user = db.get(User, uid)
    if (
        user is None
        or not user.is_active
        or request.session.get(SESSION_VERSION_KEY) != user.session_version
    ):
        # 帳號不在、停用、或這個 cookie 已經被作廢（登出過）：當作沒登入
        request.session.clear()
        return None
    return user


def require_user(request: Request, user: User | None = Depends(get_current_user)) -> User:
    """一定要登入才能看的頁面用這個（≈ Laravel 的 auth middleware）。"""
    if user is None:
        raise LoginRequired(next_path=request.url.path)
    return user


def require_permission(permission: Permission, *, hide: bool = False) -> Callable[..., User]:
    """要有某個權限才能用的頁面（≈ Laravel 的 can:xxx middleware）。

    用法：user: User = Depends(require_permission(Permission.MANAGE_USERS))

    hide=True：沒權限的人看到「找不到頁面」(404)，跟打錯網址一樣，
    讓他不知道有這個功能（管理類頁面用）。安全 log 照樣記錄。
    """

    def checker(request: Request, user: User = Depends(require_user)) -> User:
        if not has_permission(user.role, permission):
            # 規則 R-04：越權嘗試要留下安全紀錄（誰、什麼角色、想做什麼）
            security_logger.warning(
                "permission denied user_id=%s role=%s permission=%s method=%s path=%s",
                user.id, user.role, permission.value, request.method, request.url.path,
            )
            raise PermissionDenied(user, hide=hide)
        return user

    return checker


def next_path_for(user: User, value: str | None) -> str:
    """登入後要去的頁面：先檢查是站內路徑，再檢查這個人有沒有權限看。

    沒權限就改去首頁，不要把工程師帶到管理頁再告訴他「找不到」。
    """
    path = safe_next_path(value)
    for prefix, permission in HIDDEN_PATH_PREFIXES.items():
        if (path == prefix or path.startswith(prefix + "/")) and not has_permission(user.role, permission):
            return "/"
    return path


def safe_next_path(value: str | None) -> str:
    """登入後要回到的頁面，只接受站內路徑。

    為什麼：如果接受任意網址，壞人可以寄 /login?next=https://假網站 給同事，
    登入完被導到假網站（開放式重導向漏洞）。
    """
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"

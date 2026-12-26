"""登入狀態（≈ Laravel 的 Auth facade）。

登入後只在 session 存使用者 id（session 放在加密簽章的 cookie 裡）：
- 別人改不了 cookie 內容（改了簽章就對不上）
- 每個請求都回資料庫確認帳號還在、還啟用 → 管理員停用帳號後，下一個請求就登不進來
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.models import User
from app.permissions import HIDDEN_PATH_PREFIXES, Permission, has_permission
from app.security import dummy_verify, verify_password
from app.users import get_user_by_email

SESSION_USER_KEY = "uid"
SESSION_VERSION_KEY = "ver"
SESSION_LOGIN_AT_KEY = "login_at"  # 登入時間（Unix 秒）
SESSION_SEEN_KEY = "seen"  # 最後一次操作時間（Unix 秒）
SESSION_FLASH_KEY = "flash"  # 被登出的原因，登入頁顯示一次後就清掉

# 登入頁要顯示的訊息
TIMEOUT_MESSAGES = {
    "idle": "閒置過久，已自動登出，請重新登入",
    "absolute": "登入時間已超過上限，請重新登入",
}


def _now() -> int:
    """現在時間（Unix 秒）。獨立成函式，測試時可以換成假的時間。"""
    return int(time.time())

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


@dataclass
class LoginResult:
    user: User | None  # 登入成功的使用者；失敗時是 None
    reason: str | None = None  # 失敗原因：unknown_user／bad_password／inactive（只寫進稽核紀錄）
    matched: User | None = None  # 有對到的帳號（帳號存在但密碼錯、或已停用時）


def authenticate(db: Session, email: str, password: str) -> LoginResult:
    """檢查帳號密碼（≈ Auth::attempt 的前半段）。

    帳號不存在、密碼錯誤、帳號停用，畫面上一律只說「帳號或密碼錯誤」，
    不讓人猜出哪些 email 有註冊。真正的原因只寫進稽核紀錄給管理員看。
    """
    user = get_user_by_email(db, email)
    if user is None:
        dummy_verify()  # 讓回應時間跟「密碼錯誤」差不多
        return LoginResult(None, "unknown_user")
    if not verify_password(password, user.password_hash):
        return LoginResult(None, "bad_password", matched=user)
    if not user.is_active:
        return LoginResult(None, "inactive", matched=user)
    return LoginResult(user)


def login(request: Request, user: User) -> None:
    # 先清空舊的 session 再寫入，避免沿用登入前的 session 內容
    request.session.clear()
    request.session[SESSION_USER_KEY] = user.id
    request.session[SESSION_VERSION_KEY] = user.session_version
    now = _now()
    request.session[SESSION_LOGIN_AT_KEY] = now
    request.session[SESSION_SEEN_KEY] = now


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

    reason = _timeout_reason(request)
    if reason is not None:
        # 逾時：記進稽核紀錄、清掉 session，登入頁再告訴使用者為什麼被登出
        audit.record(db, request, audit.SESSION_TIMEOUT, actor=user, target=user, after={"reason": reason})
        db.commit()
        request.session.clear()
        request.session[SESSION_FLASH_KEY] = reason
        return None

    request.session[SESSION_SEEN_KEY] = _now()  # 有操作就更新最後操作時間
    return user


def _timeout_reason(request: Request) -> str | None:
    """檢查閒置／最長登入時間，回傳 "idle"、"absolute" 或 None（沒逾時）。

    時間記在簽章過的 cookie 裡、在伺服器端比對，使用者改不了，改電腦時間也沒用。
    """
    settings = request.app.state.settings
    now = _now()
    login_at = request.session.get(SESSION_LOGIN_AT_KEY)
    seen = request.session.get(SESSION_SEEN_KEY)
    if login_at is None or seen is None:
        return "absolute"  # 加這個功能之前發出的舊 cookie：請他重新登入
    if now - login_at > settings.session_absolute_hours * 3600:
        return "absolute"
    if now - seen > settings.session_idle_minutes * 60:
        return "idle"
    return None


def pop_flash(request: Request) -> str | None:
    """取出並清掉「被登出的原因」訊息（只顯示一次）。"""
    reason = request.session.pop(SESSION_FLASH_KEY, None)
    return TIMEOUT_MESSAGES.get(reason) if reason else None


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

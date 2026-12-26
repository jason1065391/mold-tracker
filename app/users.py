"""使用者相關的商業邏輯（≈ Laravel 的 Service 類別）。

放在這裡而不是直接寫在指令或路由裡：
建立管理員的指令、之後的「使用者管理」頁面都會用到同一套檢查。
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Role, User
from app.security import MIN_PASSWORD_LENGTH, hash_password


class UserError(ValueError):
    """建立／修改使用者時的錯誤（訊息可以直接顯示給使用者看）。"""


def normalize_email(email: str) -> str:
    """去掉前後空白、轉小寫。"""
    return email.strip().lower()


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == normalize_email(email)))


def create_user(db: Session, *, email: str, name: str, password: str, role: Role) -> User:
    """建立使用者。呼叫的人要自己 commit（這樣可以跟稽核紀錄放在同一個交易裡）。"""
    email = normalize_email(email)
    name = name.strip()
    if "@" not in email:
        raise UserError("email 格式不正確")
    if not name:
        raise UserError("姓名不能空白")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise UserError(f"密碼至少要 {MIN_PASSWORD_LENGTH} 個字元")
    if get_user_by_email(db, email) is not None:
        raise UserError(f"{email} 已經有帳號了")

    user = User(
        email=email,
        name=name,
        password_hash=hash_password(password),
        role=Role(role).value,
    )
    db.add(user)
    db.flush()  # 先送到資料庫拿到 id，但還沒 commit
    return user


def list_users(db: Session) -> list[User]:
    """全部使用者：啟用中的排前面，再依 id 排。"""
    return list(db.scalars(select(User).order_by(User.is_active.desc(), User.id)))


def set_active(db: Session, *, target: User, active: bool, actor: User) -> None:
    """啟用／停用帳號（規則 R-07：不刪除，只停用）。呼叫的人要自己 commit。"""
    if target.id == actor.id and not active:
        # 防止管理員把自己停用，結果沒人能登入管理
        raise UserError("不能停用自己的帳號")
    target.is_active = active
    if not active:
        # 停用時讓他已經登入的 cookie 全部失效
        # （get_current_user 本來就會擋停用帳號，這裡是多一層保險，重新啟用後舊 cookie 也不能用）
        target.session_version += 1


def reset_password(db: Session, *, target: User, new_password: str) -> None:
    """管理員幫人設定新密碼。呼叫的人要自己 commit。

    同時讓這個人所有已登入的 cookie 失效：
    密碼外洩時，改完密碼，偷到 cookie 的人也一起被踢出去。
    """
    if len(new_password) < MIN_PASSWORD_LENGTH:
        raise UserError(f"密碼至少要 {MIN_PASSWORD_LENGTH} 個字元")
    target.password_hash = hash_password(new_password)
    target.session_version += 1

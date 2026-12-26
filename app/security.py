"""密碼雜湊（≈ Laravel 的 Hash::make() / Hash::check()）。

用 Argon2：目前業界推薦的密碼雜湊演算法，故意算得慢、又吃記憶體，
就算資料庫外洩，攻擊者也很難用暴力法猜出原本的密碼。
"""

from pwdlib import PasswordHash

# recommended()：用 pwdlib 建議的 Argon2 參數
_hasher = PasswordHash.recommended()

# 密碼最短長度。太短的密碼就算用 Argon2 也很快被猜到
MIN_PASSWORD_LENGTH = 8


def hash_password(password: str) -> str:
    """把密碼變成雜湊值。同一個密碼每次結果都不同（有加鹽），這是正常的。"""
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """檢查密碼對不對。"""
    return _hasher.verify(password, password_hash)


def dummy_verify() -> None:
    """帳號不存在時也跑一次雜湊比對，讓回應時間跟「密碼錯誤」差不多。

    為什麼：如果帳號不存在時立刻回應、存在時要等 Argon2 算完，
    攻擊者可以從回應快慢猜出哪些 email 有註冊（時間差攻擊）。1b-2 登入時會用到。
    """
    _hasher.verify("dummy-password", _DUMMY_HASH)


_DUMMY_HASH = _hasher.hash("dummy-password")

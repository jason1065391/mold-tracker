"""登入、登出的測試。"""

import pytest

from app.config import Settings
from app.main import create_app
from app.models import Role, User
from app.users import create_user


@pytest.fixture
def pm(db):
    user = create_user(db, email="pm@example.com", name="王小明", password="pm-pass-123", role=Role.PM)
    db.commit()
    return user


def _login(client, email="pm@example.com", password="pm-pass-123", next_path="/"):
    return client.post(
        "/login",
        data={"email": email, "password": password, "next": next_path},
        follow_redirects=False,
    )


# ---- 啟動檢查 ----

@pytest.mark.parametrize("key", [None, "too-short", "change-me-to-a-long-random-string-32chars"])
def test_app_refuses_weak_secret_key(key):
    s = Settings(_env_file=None, database_url="sqlite://", secret_key=key)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(s)


# ---- 沒登入 ----

def test_home_redirects_to_login(app_client):
    r = app_client.get("/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login?next=/"


def test_login_page(app_client):
    r = app_client.get("/login")
    assert r.status_code == 200
    assert "登入" in r.text


# ---- 登入 ----

def test_login_success(app_client, pm):
    r = _login(app_client, email="  PM@Example.com ")  # 大小寫、空白都不影響
    assert r.status_code == 303
    assert r.headers["location"] == "/"
    cookie = r.headers["set-cookie"]
    assert "mold_session=" in cookie
    assert "httponly" in cookie.lower()  # JavaScript 讀不到，XSS 偷不走
    assert "samesite=lax" in cookie.lower()

    home = app_client.get("/")
    assert home.status_code == 200
    assert "王小明" in home.text
    assert "PM" in home.text


@pytest.mark.parametrize(
    ("email", "password"),
    [("pm@example.com", "wrong-password"), ("nobody@example.com", "pm-pass-123")],
)
def test_login_failure_same_message(app_client, pm, email, password):
    # 密碼錯、帳號不存在，訊息完全一樣
    r = _login(app_client, email=email, password=password)
    assert r.status_code == 400
    assert "帳號或密碼錯誤" in r.text
    assert "mold_session=" not in r.headers.get("set-cookie", "")


@pytest.mark.parametrize(
    ("email", "password"),
    [
        ("' OR '1'='1", "anything"),  # 經典寫法：讓 WHERE 永遠成立
        ("pm@example.com' --", "anything"),  # 用註解把後面的密碼檢查吃掉
        ("pm@example.com", "' OR '1'='1"),  # 密碼欄位也試一次
        ("x'; DROP TABLE users; --", "anything"),  # 試圖刪表
    ],
)
def test_sql_injection_cannot_login(app_client, db, pm, email, password):
    """SQL injection 防護：SQLAlchemy 用參數化查詢，輸入只會被當成「值」而不是 SQL 指令。

    如果有人之後改成用字串拼接 SQL，這個測試會失敗。
    """
    r = _login(app_client, email=email, password=password)
    assert r.status_code == 400
    assert "mold_session=" not in r.headers.get("set-cookie", "")
    # 資料表還在、資料也沒被動到
    assert db.query(User).count() == 1


def test_inactive_user_cannot_login(app_client, db, pm):
    pm.is_active = False
    db.commit()
    r = _login(app_client)
    assert r.status_code == 400


def test_deactivated_user_kicked_out(app_client, db, pm):
    _login(app_client)
    assert app_client.get("/").status_code == 200
    pm.is_active = False  # 管理員把帳號停用
    db.commit()
    r = app_client.get("/", follow_redirects=False)
    assert r.status_code == 303  # 下一個請求就被請回登入頁


def test_tampered_cookie_rejected(app_client, pm):
    _login(app_client)
    app_client.cookies.set("mold_session", "forged-value")
    r = app_client.get("/", follow_redirects=False)
    assert r.status_code == 303


# ---- 登入後回到原本的頁面 ----

def test_login_returns_to_next(app_client, pm):
    r = _login(app_client, next_path="/projects")
    assert r.headers["location"] == "/projects"


@pytest.mark.parametrize("evil", ["https://evil.example.com", "//evil.example.com", "/\\evil.example.com"])
def test_login_ignores_external_next(app_client, pm, evil):
    r = _login(app_client, next_path=evil)
    assert r.headers["location"] == "/"


def test_login_page_redirects_if_already_logged_in(app_client, pm):
    _login(app_client)
    r = app_client.get("/login", follow_redirects=False)
    assert r.status_code == 303


# ---- 登出 ----

def test_logout(app_client, pm):
    _login(app_client)
    r = app_client.post("/logout", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"
    assert app_client.get("/", follow_redirects=False).status_code == 303


def test_logout_requires_post(app_client):
    assert app_client.get("/logout").status_code == 405

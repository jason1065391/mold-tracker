"""1b-5：CSRF token 與「已登入時不能換帳號」的測試。"""

import re

import pytest

from app.models import AuditLog, Role
from app.users import create_user
from tests.conftest import CsrfTestClient


def _make(db, email, role=Role.ENGINEER, password="pass-word-1"):
    u = create_user(db, email=email, name=email.split("@")[0], password=password, role=role)
    db.commit()
    return u


def _login(client, email, password="pass-word-1", **extra):
    data = {"email": email, "password": password, **extra}
    return client.post("/login", data=data, follow_redirects=False)


def _token_in(html: str) -> str:
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m, "頁面上找不到 csrf_token"
    return m.group(1)


@pytest.fixture
def admin_client(app_client, db):
    _make(db, "admin@example.com", Role.ADMIN)
    assert _login(app_client, "admin@example.com").status_code == 303
    return app_client


# ---------- 表單上有 token ----------

def test_login_page_has_token(app_client):
    r = app_client.get("/login")
    assert _token_in(r.text) == app_client.csrf_token()


def test_every_post_form_has_token(admin_client, db):
    _make(db, "eng@example.com")  # 讓列表上有停用、重設密碼的表單
    html = admin_client.get("/admin/users").text
    forms = re.findall(r'<form method="post".*?</form>', html, flags=re.S)
    assert len(forms) >= 4  # 登出、新增、停用、重設密碼
    for f in forms:
        assert 'name="csrf_token"' in f, f[:80]


# ---------- 沒帶、錯的 token 會被擋 ----------

@pytest.mark.parametrize("token", ["", "wrong-token", "x" * 43])
def test_login_rejected_with_bad_token(app_client, db, token):
    _make(db, "eng@example.com")
    app_client.get("/login")
    r = _login(app_client, "eng@example.com", csrf_token=token)
    assert r.status_code == 403
    assert "頁面已過期" in r.text
    assert app_client.get("/", follow_redirects=False).status_code == 303  # 沒有登入成功


def test_bad_token_rejected_before_any_change(admin_client, db):
    """token 錯誤時，資料不能被改，也不能寫稽核紀錄。"""
    eng = _make(db, "eng@example.com")
    before = db.query(AuditLog).count()
    r = admin_client.post(f"/admin/users/{eng.id}/active", data={"active": "false", "csrf_token": "bad"})
    assert r.status_code == 403
    db.refresh(eng)
    assert eng.is_active
    assert db.query(AuditLog).count() == before


def test_post_without_session_rejected(app_client):
    """完全沒有 session（例如別的網站直接送表單過來）也要擋。"""
    r = app_client.post("/logout", data={"csrf_token": "anything"})
    assert r.status_code == 403


def test_csrf_failure_logged(app_client, caplog):
    app_client.get("/login")
    with caplog.at_level("WARNING", logger="app.security"):
        app_client.post("/login", data={"email": "a@example.com", "password": "x", "csrf_token": "bad"})
    assert any("csrf check failed" in r.getMessage() for r in caplog.records)


def test_get_not_checked(app_client):
    assert app_client.get("/login").status_code == 200
    assert app_client.get("/healthz").status_code == 200


# ---------- 登出／換帳號後，舊分頁的 token 作廢 ----------

def test_old_token_rejected_after_logout_and_relogin(admin_client, db):
    eng = _make(db, "eng@example.com")
    old_token = _token_in(admin_client.get("/admin/users").text)  # 舊分頁上的 token

    admin_client.post("/logout")
    assert _login(admin_client, "admin@example.com").status_code == 303

    r = admin_client.post(
        f"/admin/users/{eng.id}/active", data={"active": "false", "csrf_token": old_token},
    )
    assert r.status_code == 403
    db.refresh(eng)
    assert eng.is_active


def test_token_changes_on_login(app_client, db):
    _make(db, "eng@example.com")
    app_client.get("/login")
    before = app_client.csrf_token()
    _login(app_client, "eng@example.com")
    app_client.get("/")
    assert app_client.csrf_token() and app_client.csrf_token() != before


def test_sessions_have_different_tokens(app_client, db):
    other = CsrfTestClient(app_client.app)
    app_client.get("/login")
    other.get("/login")
    assert app_client.csrf_token() != other.csrf_token()


# ---------- 已登入時不能登入別的帳號 ----------


def test_cannot_switch_account_while_logged_in(admin_client, db):
    _make(db, "eng@example.com")
    before = db.query(AuditLog).count()

    r = _login(admin_client, "eng@example.com")  # 舊的登入頁分頁，用工程師送出
    assert r.status_code == 409
    assert "目前已登入 admin@example.com" in r.text

    # 身分沒有被換掉：還能進管理頁
    assert admin_client.get("/admin/users").status_code == 200
    # 沒有寫登入成功／失敗紀錄
    assert db.query(AuditLog).count() == before


def test_same_account_relogin_also_blocked(admin_client):
    """就算是同一個帳號，也不重新登入（避免 session 被悄悄重置）。"""
    r = _login(admin_client, "admin@example.com")
    assert r.status_code == 409


def test_wrong_password_while_logged_in_does_not_logout(admin_client):
    r = _login(admin_client, "eng@example.com", password="whatever")
    assert r.status_code == 409
    assert admin_client.get("/admin/users").status_code == 200


def test_can_login_other_account_after_logout(admin_client, db):
    _make(db, "eng@example.com")
    admin_client.post("/logout")
    assert _login(admin_client, "eng@example.com").status_code == 303
    assert admin_client.get("/admin/users").status_code == 404  # 已經是工程師

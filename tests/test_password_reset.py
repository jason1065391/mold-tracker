"""管理員重設密碼（網頁＋指令）的測試。"""

import pytest

from app import cli
from app.models import AuditLog, Role, User
from app.security import verify_password
from app.users import create_user

HTML = {"accept": "text/html"}


def _make(db, email, role=Role.ENGINEER, password="old-pass-1"):
    u = create_user(db, email=email, name=email.split("@")[0], password=password, role=role)
    db.commit()
    return u


def _login(client, email, password):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=False)


@pytest.fixture
def admin_client(app_client, db):
    app_client.admin = _make(db, "admin@example.com", Role.ADMIN, "admin-pass-1")
    assert _login(app_client, "admin@example.com", "admin-pass-1").status_code == 303
    return app_client


def test_admin_resets_password(admin_client, db):
    eng = _make(db, "eng@example.com")
    r = admin_client.post(f"/admin/users/{eng.id}/password", data={"new_password": "new-pass-1"})
    assert r.status_code == 200
    assert "已重設 eng@example.com 的密碼" in r.text
    db.refresh(eng)
    assert verify_password("new-pass-1", eng.password_hash)
    assert not verify_password("old-pass-1", eng.password_hash)


def test_reset_logs_out_target_everywhere(admin_client, db):
    eng = _make(db, "eng@example.com")
    from tests.conftest import CsrfTestClient
    eng_browser = CsrfTestClient(admin_client.app)  # 工程師自己的瀏覽器
    _login(eng_browser, "eng@example.com", "old-pass-1")
    assert eng_browser.get("/", follow_redirects=False).status_code == 200

    admin_client.post(f"/admin/users/{eng.id}/password", data={"new_password": "new-pass-1"})
    assert eng_browser.get("/", follow_redirects=False).status_code == 303  # 被踢出
    assert _login(eng_browser, "eng@example.com", "old-pass-1").status_code == 400  # 舊密碼不能用
    assert _login(eng_browser, "eng@example.com", "new-pass-1").status_code == 303  # 新密碼可以


def test_reset_audited_without_password(admin_client, db):
    eng = _make(db, "eng@example.com")
    admin_client.post(f"/admin/users/{eng.id}/password", data={"new_password": "new-pass-1"})
    [log] = db.query(AuditLog).filter_by(action="user.password_reset").all()
    assert log.actor_id == admin_client.admin.id
    assert log.target_id == eng.id
    assert log.before is None and log.after is None  # 不記任何密碼相關內容


def test_reset_too_short(admin_client, db):
    eng = _make(db, "eng@example.com")
    r = admin_client.post(f"/admin/users/{eng.id}/password", data={"new_password": "short"})
    assert r.status_code == 400
    assert "至少要 8" in r.text
    db.refresh(eng)
    assert verify_password("old-pass-1", eng.password_hash)
    assert db.query(AuditLog).filter_by(action="user.password_reset").count() == 0


def test_reset_unknown_user(admin_client):
    r = admin_client.post("/admin/users/9999/password", data={"new_password": "new-pass-1"})
    assert r.status_code == 404


def test_admin_resets_own_password_stays_logged_in(admin_client, db):
    r = admin_client.post(f"/admin/users/{admin_client.admin.id}/password", data={"new_password": "brand-new-1"})
    assert r.status_code == 200
    assert admin_client.get("/", follow_redirects=False).status_code == 200  # 目前這個瀏覽器還在
    admin_client.post("/logout")
    assert _login(admin_client, "admin@example.com", "brand-new-1").status_code == 303


def test_non_admin_cannot_reset(app_client, db):
    eng = _make(db, "eng@example.com")
    other = _make(db, "other@example.com")
    _login(app_client, "eng@example.com", "old-pass-1")
    r = app_client.post(f"/admin/users/{other.id}/password", data={"new_password": "hacked-pass-1"}, headers=HTML)
    assert r.status_code == 404  # 管理頁對他是隱藏的
    db.refresh(other)
    assert verify_password("old-pass-1", other.password_hash)


# ---- 指令 ----

def _fake_getpass(answers):
    it = iter(answers)
    return lambda prompt="": next(it)


def test_cli_reset_password(db, monkeypatch, capsys):
    admin = _make(db, "admin@example.com", Role.ADMIN)
    monkeypatch.setattr(cli.getpass, "getpass", _fake_getpass(["cli-new-pass", "cli-new-pass"]))
    assert cli.main(["reset-password", "--email", "admin@example.com"]) == 0
    assert "已重設 admin@example.com" in capsys.readouterr().out
    db.expire_all()
    assert verify_password("cli-new-pass", db.get(User, admin.id).password_hash)
    log = db.query(AuditLog).filter_by(action="user.password_reset").one()
    assert log.ip == "cli" and log.after == {"via": "cli"}


def test_cli_reset_unknown_email(db, monkeypatch, capsys):
    monkeypatch.setattr(cli.getpass, "getpass", _fake_getpass(["cli-new-pass", "cli-new-pass"]))
    assert cli.main(["reset-password", "--email", "nobody@example.com"]) == 1
    assert "找不到" in capsys.readouterr().err


def test_cli_create_admin_audited(db, monkeypatch):
    monkeypatch.setattr(cli.getpass, "getpass", _fake_getpass(["admin-pass-1", "admin-pass-1"]))
    cli.main(["create-admin", "--email", "boss@example.com", "--name", "Admin"])
    log = db.query(AuditLog).filter_by(action="user.create").one()
    assert log.after["via"] == "cli" and log.after["role"] == "admin"
    assert "password_hash" not in log.after

"""修改使用者（姓名、email、角色）的測試。只用假資料。"""

import pytest

from app import audit
from app.models import AuditLog, Role, User
from app.users import UserError, create_user, update_user

HTML = {"accept": "text/html"}


def _make(db, email, role=Role.ENGINEER, name="王小明"):
    u = create_user(db, email=email, name=name, password="pass-word-1", role=role)
    db.commit()
    return u


def _login(client, email):
    return client.post("/login", data={"email": email, "password": "pass-word-1"}, follow_redirects=False)


@pytest.fixture
def admin(db):
    return _make(db, "admin@example.com", Role.ADMIN, "系統管理員")


@pytest.fixture
def admin_client(app_client, admin):
    assert _login(app_client, "admin@example.com").status_code == 303
    return app_client


# ---------- 服務層 ----------

def test_update_fields(db, admin):
    u = _make(db, "eng@example.com")
    update_user(db, target=u, email=" Chen@Example.COM ", name=" 陳小華 ", role=Role.PM, actor=admin)
    assert (u.email, u.name, u.role) == ("chen@example.com", "陳小華", "pm")


def test_cannot_change_own_role(db, admin):
    with pytest.raises(UserError, match="不能改自己的角色"):
        update_user(db, target=admin, email=admin.email, name="新名字", role=Role.PM, actor=admin)


def test_can_change_own_name_and_email(db, admin):
    update_user(db, target=admin, email="admin2@example.com", name="新名字", role=Role.ADMIN, actor=admin)
    assert admin.email == "admin2@example.com" and admin.name == "新名字"


def test_duplicate_email_rejected(db, admin):
    u = _make(db, "eng@example.com")
    _make(db, "pm@example.com", Role.PM)
    with pytest.raises(UserError, match="已經有帳號"):
        update_user(db, target=u, email="PM@example.com", name="王小明", role=Role.ENGINEER, actor=admin)


@pytest.mark.parametrize("email,name,msg", [("not-email", "王小明", "email"), ("a@example.com", "  ", "姓名"),
                                            ("a@example.com", "王" * 101, "姓名最多")])
def test_validation(db, admin, email, name, msg):
    u = _make(db, "eng@example.com")
    with pytest.raises(UserError, match=msg):
        update_user(db, target=u, email=email, name=name, role=Role.ENGINEER, actor=admin)


# ---------- 頁面 ----------

def test_list_has_edit_link(admin_client, db):
    u = _make(db, "eng@example.com")
    html = admin_client.get("/admin/users").text
    assert f'href="/admin/users/{u.id}/edit"' in html


def test_edit_page_and_save_audited(admin_client, db):
    u = _make(db, "eng@example.com")
    page = admin_client.get(f"/admin/users/{u.id}/edit")
    assert page.status_code == 200 and 'value="eng@example.com"' in page.text
    r = admin_client.post(f"/admin/users/{u.id}", data={"email": "eng@example.com", "name": "王小明", "role": "pm"},
                          follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/users"
    db.refresh(u)
    assert u.role == "pm"
    log = db.query(AuditLog).filter_by(action=audit.USER_UPDATE).one()
    assert log.before == {"role": "engineer"} and log.after == {"role": "pm"}
    assert "password" not in str(log.before) + str(log.after)


def test_no_change_not_audited(admin_client, db):
    u = _make(db, "eng@example.com")
    admin_client.post(f"/admin/users/{u.id}", data={"email": "eng@example.com", "name": "王小明", "role": "engineer"})
    assert db.query(AuditLog).filter_by(action=audit.USER_UPDATE).count() == 0


def test_error_keeps_values_and_rolls_back(admin_client, db):
    u = _make(db, "eng@example.com")
    _make(db, "pm@example.com", Role.PM)
    r = admin_client.post(f"/admin/users/{u.id}", data={"email": "pm@example.com", "name": "改了名字", "role": "manager"})
    assert r.status_code == 400 and "已經有帳號" in r.text and "改了名字" in r.text
    db.refresh(u)
    assert (u.email, u.name, u.role) == ("eng@example.com", "王小明", "engineer")


def test_unknown_role_rejected(admin_client, db):
    u = _make(db, "eng@example.com")
    r = admin_client.post(f"/admin/users/{u.id}", data={"email": "eng@example.com", "name": "王小明", "role": "superadmin"})
    assert r.status_code == 400 and "請選擇角色" in r.text


def test_own_edit_page_locks_role(admin_client, admin):
    html = admin_client.get(f"/admin/users/{admin.id}/edit").text
    assert "不能改自己的角色" in html and '<select id="role" disabled>' in html


def test_own_role_change_blocked_even_if_form_tampered(admin_client, db, admin):
    r = admin_client.post(f"/admin/users/{admin.id}", data={"email": admin.email, "name": admin.name, "role": "engineer"})
    assert r.status_code == 400
    db.refresh(admin)
    assert admin.role == "admin"


def test_role_change_takes_effect_without_relogin(app_client, db, admin):
    """工程師被改成 PM 後，不用重新登入就能新增客戶；改回工程師後馬上又不行。"""
    eng = _make(db, "eng@example.com")
    assert _login(app_client, "eng@example.com").status_code == 303
    assert app_client.get("/customers/new", headers=HTML).status_code == 403
    eng.role = "pm"
    db.commit()
    assert app_client.get("/customers/new").status_code == 200
    eng.role = "engineer"
    db.commit()
    assert app_client.get("/customers/new", headers=HTML).status_code == 403


def test_unknown_user(admin_client):
    assert admin_client.get("/admin/users/9999/edit").status_code == 404
    assert admin_client.post("/admin/users/9999", data={"email": "x@example.com", "name": "x", "role": "pm"}).status_code == 404


@pytest.mark.parametrize("role", [Role.PM, Role.MANAGER, Role.ENGINEER, Role.BOSS])
def test_hidden_from_non_admin(app_client, db, role):
    target = _make(db, "target@example.com")
    _make(db, "me@example.com", role)
    _login(app_client, "me@example.com")
    assert app_client.get(f"/admin/users/{target.id}/edit", headers=HTML).status_code == 404
    r = app_client.post(f"/admin/users/{target.id}", data={"email": "x@example.com", "name": "x", "role": "admin"},
                        headers=HTML)
    assert r.status_code == 404
    db.refresh(target)
    assert target.role == "engineer"  # 不能幫別人（或自己）升成管理員

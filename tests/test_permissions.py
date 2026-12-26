"""角色權限的測試：權限表、403、安全 log、使用者管理頁。"""

import logging

import pytest

from app.models import Role, User
from app.permissions import Permission, has_permission
from app.users import create_user

# ---- 權限表：逐格對照 docs/ARCHITECTURE.md 第 3 節 ----
# 欄位順序：管理員、PM、主管、工程師、老闆
ROLES = [Role.ADMIN, Role.PM, Role.MANAGER, Role.ENGINEER, Role.BOSS]
EXPECTED = {
    Permission.MANAGE_USERS:    [1, 0, 0, 0, 0],
    Permission.EDIT_CUSTOMERS:  [1, 1, 1, 0, 0],
    Permission.EDIT_PROJECTS:   [1, 1, 1, 0, 0],
    Permission.EDIT_TASKS:      [1, 1, 1, 0, 0],
    Permission.UPDATE_OWN_TASK: [1, 1, 1, 1, 0],
    Permission.VIEW_ALL:        [1, 1, 1, 1, 1],
    Permission.APPROVE_CR:      [0, 0, 1, 0, 0],
}


@pytest.mark.parametrize("permission", list(Permission))
def test_permission_table_matches_architecture_doc(permission):
    actual = [int(has_permission(r, permission)) for r in ROLES]
    assert actual == EXPECTED[permission]


def test_unknown_role_has_no_permission():
    assert not has_permission("hacker", Permission.VIEW_ALL)


# ---- 網頁：隱藏的管理頁與安全 log ----

HTML = {"accept": "text/html"}  # 模擬瀏覽器

def _make(db, email, role, password="pass-1234"):
    u = create_user(db, email=email, name=email.split("@")[0], password=password, role=role)
    db.commit()
    return u


def _login(client, email, password="pass-1234"):
    r = client.post("/login", data={"email": email, "password": password}, follow_redirects=False)
    assert r.status_code == 303


@pytest.fixture
def admin(db):
    return _make(db, "admin@example.com", Role.ADMIN)


@pytest.mark.parametrize("role", [Role.PM, Role.MANAGER, Role.ENGINEER, Role.BOSS])
def test_non_admin_sees_not_found_and_security_log(app_client, db, caplog, role):
    user = _make(db, f"{role.value}@example.com", role)
    _login(app_client, user.email)

    with caplog.at_level(logging.WARNING, logger="app.security"):
        r = app_client.get("/admin/users", headers=HTML)
    # 管理頁對沒權限的人「隱藏」：跟打錯網址看到的一模一樣
    assert r.status_code == 404
    assert "找不到頁面" in r.text
    assert "權限" not in r.text
    assert r.text == app_client.get("/no-such-page", headers=HTML).text
    # 安全 log 要記下是誰、什麼角色、想做什麼
    rec = [x for x in caplog.records if x.name == "app.security"]
    assert len(rec) == 1
    msg = rec[0].getMessage()
    assert f"user_id={user.id}" in msg and f"role={role.value}" in msg
    assert "permission=manage_users" in msg and "path=/admin/users" in msg


def test_non_admin_cannot_post_either(app_client, db):
    # 不只頁面看不到，直接送表單也會被擋（不能只靠「隱藏按鈕」）
    _make(db, "eng@example.com", Role.ENGINEER)
    _login(app_client, "eng@example.com")
    r = app_client.post("/admin/users", data={
        "email": "x@example.com", "name": "X", "password": "pass-1234", "role": "admin",
    })
    assert r.status_code == 404
    assert db.query(User).filter_by(email="x@example.com").first() is None


def test_admin_page_requires_login(app_client):
    r = app_client.get("/admin/users", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login?next=/admin/users"


def test_menu_shows_admin_link_only_for_admin(app_client, db, admin):
    _make(db, "pm@example.com", Role.PM)
    _login(app_client, "pm@example.com")
    assert "使用者管理" not in app_client.get("/").text
    app_client.post("/logout")
    _login(app_client, "admin@example.com")
    assert "使用者管理" in app_client.get("/").text


# ---- 使用者管理（管理員） ----

def test_admin_lists_users(app_client, db, admin):
    _make(db, "eng@example.com", Role.ENGINEER)
    _login(app_client, "admin@example.com")
    r = app_client.get("/admin/users")
    assert r.status_code == 200
    assert "eng@example.com" in r.text and "工程師" in r.text


def test_admin_creates_user_who_can_login(app_client, db, admin):
    _login(app_client, "admin@example.com")
    r = app_client.post("/admin/users", data={
        "email": "New@Example.com", "name": "新同事", "password": "new-pass-1", "role": "engineer",
    }, follow_redirects=False)
    assert r.status_code == 303
    new = db.query(User).filter_by(email="new@example.com").one()
    assert new.role == "engineer"

    app_client.post("/logout")
    _login(app_client, "new@example.com", "new-pass-1")


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"email": "a@example.com", "name": "A", "password": "short", "role": "pm"}, "至少要 8"),
        ({"email": "admin@example.com", "name": "A", "password": "pass-1234", "role": "pm"}, "已經有帳號"),
        ({"email": "a@example.com", "name": "A", "password": "pass-1234", "role": "hacker"}, "請選擇角色"),
    ],
)
def test_admin_create_validation(app_client, admin, data, message):
    _login(app_client, "admin@example.com")
    r = app_client.post("/admin/users", data=data)
    assert r.status_code == 400
    assert message in r.text
    assert 'value="a@example.com"' in r.text or data["email"] == "admin@example.com"  # 填過的值帶回去


def test_admin_deactivates_and_reactivates(app_client, db, admin):
    eng = _make(db, "eng@example.com", Role.ENGINEER)
    _login(app_client, "admin@example.com")

    r = app_client.post(f"/admin/users/{eng.id}/active", data={"active": "false"}, follow_redirects=False)
    assert r.status_code == 303
    db.refresh(eng)
    assert eng.is_active is False

    app_client.post(f"/admin/users/{eng.id}/active", data={"active": "true"})
    db.refresh(eng)
    assert eng.is_active is True


def test_admin_cannot_deactivate_self(app_client, db, admin):
    _login(app_client, "admin@example.com")
    r = app_client.post(f"/admin/users/{admin.id}/active", data={"active": "false"})
    assert r.status_code == 400
    assert "不能停用自己" in r.text
    db.refresh(admin)
    assert admin.is_active is True


def test_set_active_unknown_user(app_client, admin):
    _login(app_client, "admin@example.com")
    assert app_client.post("/admin/users/9999/active", data={"active": "false"}).status_code == 404


# ---- 登入後的 next：沒權限的頁面不要帶過去 ----

def test_engineer_not_redirected_to_admin_after_login(app_client, db):
    _make(db, "eng@example.com", Role.ENGINEER)
    r = app_client.post("/login", data={
        "email": "eng@example.com", "password": "pass-1234", "next": "/admin/users",
    }, follow_redirects=False)
    assert r.headers["location"] == "/"


def test_admin_redirected_to_admin_after_login(app_client, admin):
    r = app_client.post("/login", data={
        "email": "admin@example.com", "password": "pass-1234", "next": "/admin/users",
    }, follow_redirects=False)
    assert r.headers["location"] == "/admin/users"


def test_admin_prefix_match_is_exact(app_client, db):
    # /administrator 不是 /admin 底下的頁面，不應該被誤判
    _make(db, "eng@example.com", Role.ENGINEER)
    r = app_client.post("/login", data={
        "email": "eng@example.com", "password": "pass-1234", "next": "/administrator",
    }, follow_redirects=False)
    assert r.headers["location"] == "/administrator"


# ---- 一般 404 ----

def test_unknown_page_html_for_browser(app_client):
    r = app_client.get("/no-such-page", headers=HTML)
    assert r.status_code == 404
    assert "找不到頁面" in r.text


def test_unknown_page_json_for_api(app_client):
    r = app_client.get("/no-such-page")
    assert r.status_code == 404
    assert r.json() == {"detail": "Not Found"}


# ---------- 新增使用者改成獨立頁面 ----------

def _admin(app_client, db):
    from app.users import create_user
    create_user(db, email="boss-admin@example.com", name="管理員", password="pass-word-1", role=Role.ADMIN)
    db.commit()
    app_client.post("/login", data={"email": "boss-admin@example.com", "password": "pass-word-1"})
    return app_client


def test_user_list_has_add_button_not_form(app_client, db):
    html = _admin(app_client, db).get("/admin/users").text
    assert 'href="/admin/users/new"' in html
    assert 'method="post" action="/admin/users">' not in html


def test_user_new_page(app_client, db):
    r = _admin(app_client, db).get("/admin/users/new")
    assert r.status_code == 200 and 'method="post" action="/admin/users">' in r.text


def test_user_create_error_shows_new_page(app_client, db):
    r = _admin(app_client, db).post("/admin/users", data={"email": "new@example.com", "name": "新人", "password": "short", "role": "pm"})
    assert r.status_code == 400 and "新增使用者" in r.text and "new@example.com" in r.text


def test_user_new_page_hidden_from_engineer(app_client, db):
    from app.users import create_user
    create_user(db, email="eng2@example.com", name="工程師", password="pass-word-1", role=Role.ENGINEER)
    db.commit()
    app_client.post("/login", data={"email": "eng2@example.com", "password": "pass-word-1"})
    assert app_client.get("/admin/users/new", headers={"accept": "text/html"}).status_code == 404

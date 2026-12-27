"""稽核紀錄（規則 R-05）與登入指標的測試。"""

import json

import pytest
from prometheus_client import REGISTRY

from app.models import AuditLog, Role
from app.users import create_user

HTML = {"accept": "text/html"}


def _make(db, email, role=Role.PM, password="pass-1234", active=True):
    u = create_user(db, email=email, name=email.split("@")[0], password=password, role=role)
    u.is_active = active
    db.commit()
    return u


def _login(client, email, password="pass-1234", **headers):
    return client.post("/login", data={"email": email, "password": password},
                       headers=headers, follow_redirects=False)


def _logs(db, action=None):
    db.expire_all()
    q = db.query(AuditLog).order_by(AuditLog.id)
    if action:
        q = q.filter(AuditLog.action == action)
    return q.all()


def _metric(result):
    return REGISTRY.get_sample_value("mold_login_attempts_total", {"result": result}) or 0


# ---- 登入／登出 ----

def test_login_success_audited(app_client, db):
    pm = _make(db, "pm@example.com")
    r = _login(app_client, "pm@example.com", **{"x-request-id": "req-abc-123"})
    assert r.status_code == 303
    [log] = _logs(db, "login.success")
    assert log.actor_id == pm.id
    assert (log.target_type, log.target_id) == ("user", pm.id)
    assert log.ip  # TestClient 的 IP 是 testclient
    assert log.request_id == "req-abc-123"  # 可以用 request id 串回 log
    assert log.created_at is not None


@pytest.mark.parametrize(
    ("email", "password", "active", "reason", "has_target"),
    [
        ("nobody@example.com", "pass-1234", True, "unknown_user", False),
        ("pm@example.com", "wrong-pass", True, "bad_password", True),
        ("pm@example.com", "pass-1234", False, "inactive", True),
    ],
)
def test_login_failure_audited_with_reason(app_client, db, email, password, active, reason, has_target):
    pm = _make(db, "pm@example.com", active=active)
    r = _login(app_client, email, password)
    assert r.status_code == 400
    assert "帳號或密碼錯誤" in r.text  # 畫面上不透露原因
    [log] = _logs(db, "login.failure")
    assert log.actor_id is None  # 登入失敗時還不知道是誰
    assert log.after == {"email": email, "reason": reason}
    assert (log.target_id == pm.id) is has_target


def test_password_never_in_audit_log(app_client, db):
    _make(db, "pm@example.com")
    _login(app_client, "pm@example.com", "my-secret-typo")
    _login(app_client, "pm@example.com")
    for log in _logs(db):
        dumped = json.dumps([log.before, log.after])
        assert "my-secret-typo" not in dumped and "pass-1234" not in dumped
        # 不能有密碼雜湊（reason 的 "bad_password" 只是原因代碼，不算）
        assert "password_hash" not in dumped and "argon2" not in dumped


def test_logout_audited(app_client, db):
    pm = _make(db, "pm@example.com")
    _login(app_client, "pm@example.com")
    app_client.post("/logout")
    [log] = _logs(db, "logout")
    assert log.actor_id == pm.id


def test_logout_when_not_logged_in_not_audited(app_client, db):
    app_client.post("/logout")
    assert _logs(db, "logout") == []


# ---- 指標 ----

def test_login_metrics(app_client, db):
    _make(db, "pm@example.com")
    ok, fail = _metric("success"), _metric("failure")
    _login(app_client, "pm@example.com", "wrong")
    _login(app_client, "nobody@example.com")
    _login(app_client, "pm@example.com")
    assert _metric("failure") == fail + 2
    assert _metric("success") == ok + 1
    assert 'mold_login_attempts_total{result="failure"}' in app_client.get("/metrics").text


# ---- 使用者管理 ----

@pytest.fixture
def admin_client(app_client, db):
    admin = _make(db, "admin@example.com", Role.ADMIN)
    _login(app_client, "admin@example.com")
    app_client.admin = admin
    return app_client


def test_user_create_audited(admin_client, db):
    admin_client.post("/admin/users", data={
        "email": "eng@example.com", "name": "陳工程師", "password": "eng-pass-1", "role": "engineer",
    })
    [log] = _logs(db, "user.create")
    assert log.actor_id == admin_client.admin.id
    assert log.target_type == "user"
    assert log.before is None
    assert log.after == {"email": "eng@example.com", "name": "陳工程師", "role": "engineer", "is_active": True}


def test_failed_user_create_not_audited(admin_client, db):
    admin_client.post("/admin/users", data={
        "email": "eng@example.com", "name": "X", "password": "short", "role": "engineer",
    })
    assert _logs(db, "user.create") == []


def test_deactivate_and_activate_audited(admin_client, db):
    eng = _make(db, "eng@example.com", Role.ENGINEER)
    admin_client.post(f"/admin/users/{eng.id}/active", data={"active": "false"})
    admin_client.post(f"/admin/users/{eng.id}/active", data={"active": "true"})
    off, on = _logs(db, "user.deactivate"), _logs(db, "user.activate")
    assert len(off) == 1 and len(on) == 1
    assert off[0].before["is_active"] is True and off[0].after["is_active"] is False
    assert on[0].after["is_active"] is True
    assert off[0].target_id == eng.id


def test_no_change_not_audited(admin_client, db):
    eng = _make(db, "eng@example.com", Role.ENGINEER)
    admin_client.post(f"/admin/users/{eng.id}/active", data={"active": "true"})  # 本來就是啟用
    assert _logs(db, "user.activate") == []


def test_self_deactivate_rejected_not_audited(admin_client, db):
    admin_client.post(f"/admin/users/{admin_client.admin.id}/active", data={"active": "false"})
    assert _logs(db, "user.deactivate") == []


# ---- 稽核紀錄頁 ----

def test_audit_page_for_admin(admin_client, db):
    admin_client.post("/logout")  # 已登入時不能登入別的帳號（1b-5），先登出
    _login(admin_client, "nobody@example.com")  # 製造一筆登入失敗
    _login(admin_client, "admin@example.com")
    r = admin_client.get("/admin/audit-logs")
    assert r.status_code == 200
    assert "登入失敗" in r.text and "nobody@example.com" in r.text
    assert "原因：帳號不存在" in r.text and "unknown_user" not in r.text  # 內容是中文，不是代碼
    assert "Request ID" not in r.text  # 只存資料庫，畫面不顯示


def test_audit_page_filter(admin_client, db):
    admin_client.post("/logout")
    _login(admin_client, "nobody@example.com")
    _login(admin_client, "admin@example.com")
    r = admin_client.get("/admin/audit-logs?action=login.success")
    assert "登入成功" in r.text
    assert "nobody@example.com" not in r.text
    # 不認得的篩選值當作沒篩選，不會出錯
    assert admin_client.get("/admin/audit-logs?action=' OR 1=1 --").status_code == 200


def test_audit_page_hidden_from_non_admin(app_client, db):
    _make(db, "eng@example.com", Role.ENGINEER)
    _login(app_client, "eng@example.com")
    r = app_client.get("/admin/audit-logs", headers=HTML)
    assert r.status_code == 404
    assert "找不到頁面" in r.text
    assert "稽核紀錄" not in app_client.get("/").text  # 選單也看不到


def test_audit_logs_are_read_only(app_client):
    # 稽核紀錄只能新增：不存在任何修改或刪除稽核紀錄的網址
    for route in app_client.app.routes:
        if getattr(route, "path", "").startswith("/admin/audit-logs"):
            assert route.methods <= {"GET", "HEAD"}


def test_audit_page_readable_project_changes(admin_client, db):
    """專案的新增、修改顯示成中文：欄位名稱、值都翻譯，修改只列有改的，舊 → 新。"""
    from datetime import date
    from app.models import AuditLog, Customer, Project
    c = Customer(code="C001", brand="Alpha")
    db.add(c)
    db.flush()
    p = Project(code="P2026-001", name="上蓋", customer_id=c.id, pm_id=admin_client.admin.id,
                molding="single", stage="REQ", status="active", inquiry_date=date(2026, 12, 1))
    db.add(p)
    db.flush()
    db.add(AuditLog(action="project.create", actor_id=admin_client.admin.id, target_type="project", target_id=p.id,
                    after={"code": "P2026-001", "name": "上蓋", "customer_id": c.id, "molding": "single",
                           "stage": "REQ", "notes": None, "items": ["PC / DEMO-1"]}))
    db.add(AuditLog(action="project.update", actor_id=admin_client.admin.id, target_type="project", target_id=p.id,
                    before={"stage": "REQ", "t1_trial_actual": None},
                    after={"stage": "TRIAL", "t1_trial_actual": "2026-12-20"}))
    db.add(AuditLog(action="project.update", target_type="project", target_id=p.id,  # 舊版階段代碼
                    before={"stage": "RFQ"}, after={"stage": "T1"}))
    db.commit()
    html = admin_client.get("/admin/audit-logs").text
    assert "專案 P2026-001" in html and "project #" not in html
    assert "品牌：Alpha" in html and "成型方式：單料" in html and "材料／料號：PC / DEMO-1" in html
    assert "備註：" not in html  # 沒填的欄位不列
    assert "階段：需求確認 → 試模" in html and "實際T1 試模日：（空） → 2026-12-20" in html
    assert "階段：詢價 → T1 試模" in html  # 舊紀錄也看得懂
    assert '"stage"' not in html and "{&#34;" not in html  # 不再出現 JSON

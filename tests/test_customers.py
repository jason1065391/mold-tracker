"""1c-1：客戶（列表、新增、修改、停用）的測試。只用假資料。"""

import pytest

from app import audit
from app.customers import CustomerError, create_customer, list_customers
from app.models import AuditLog, Customer, Role
from app.users import create_user

HTML = {"accept": "text/html"}


def _login_as(client, db, role, email=None):
    email = email or f"{role.value}@example.com"
    create_user(db, email=email, name=role.label, password="pass-word-1", role=role)
    db.commit()
    r = client.post("/login", data={"email": email, "password": "pass-word-1"}, follow_redirects=False)
    assert r.status_code == 303
    return client


def _make(db, code="C001", name="東昇塑膠", brand="Alpha", **kw):
    c = create_customer(db, code=code, name=name, brand=brand, **kw)
    db.commit()
    return c


@pytest.fixture
def pm_client(app_client, db):
    return _login_as(app_client, db, Role.PM)


# ---------- 服務層 ----------

def test_code_normalized_to_upper(db):
    c = _make(db, code="  c001 ")
    assert c.code == "C001"


@pytest.mark.parametrize("code", ["", "C", "C 01", "中文", "-C01", "C" * 21, "C01;DROP"])
def test_bad_code_rejected(db, code):
    with pytest.raises(CustomerError):
        create_customer(db, code=code, name="測試公司")


def test_duplicate_code_rejected_case_insensitive(db):
    _make(db, code="C001")
    with pytest.raises(CustomerError, match="已經有人用了"):
        create_customer(db, code="c001", name="另一家")


def test_name_required_and_blank_fields_become_none(db):
    with pytest.raises(CustomerError, match="公司名稱"):
        create_customer(db, code="C002", name="   ")
    c = create_customer(db, code="C003", name="測試", brand="  ", phone="")
    assert c.brand is None and c.phone is None


def test_too_long_rejected_not_truncated(db):
    with pytest.raises(CustomerError, match="品牌最多 100"):
        create_customer(db, code="C004", name="測試", brand="x" * 101)


def test_search_by_code_name_brand(db):
    _make(db, code="C001", name="東昇塑膠", brand="Alpha")
    _make(db, code="C002", name="北辰精密", brand="Beta")
    assert [c.code for c in list_customers(db, q="alpha")] == ["C001"]
    assert [c.code for c in list_customers(db, q="北辰")] == ["C002"]
    assert [c.code for c in list_customers(db, q="c00")] == ["C001", "C002"]


def test_search_wildcards_are_literal(db):
    """搜尋 % 或 _ 不能變成「全部符合」。"""
    _make(db, code="C001")
    assert list_customers(db, q="%") == []
    assert list_customers(db, q="_") == []
    assert list_customers(db, q="' OR 1=1 --") == []


def test_inactive_listed_last(db):
    a = _make(db, code="C001")
    _make(db, code="C002")
    a.is_active = False
    db.commit()
    assert [c.code for c in list_customers(db)] == ["C002", "C001"]


# ---------- 頁面：新增 ----------

def test_pm_creates_customer_with_audit(pm_client, db):
    r = pm_client.post("/customers", data={"code": "c010", "name": "南方模具", "brand": "Gamma", "phone": "02-1234-5678"},
                       follow_redirects=False)
    assert r.status_code == 303
    c = db.query(Customer).filter_by(code="C010").one()
    assert r.headers["location"] == f"/customers/{c.id}"
    log = db.query(AuditLog).filter_by(action=audit.CUSTOMER_CREATE).one()
    assert log.target_type == "customer" and log.target_id == c.id
    assert log.after["brand"] == "Gamma"


def test_create_error_keeps_form_values(pm_client, db):
    _make(db, code="C001")
    r = pm_client.post("/customers", data={"code": "C001", "name": "重複公司", "brand": "Delta"})
    assert r.status_code == 400
    assert "已經有人用了" in r.text and "重複公司" in r.text and "Delta" in r.text
    assert db.query(AuditLog).filter_by(action=audit.CUSTOMER_CREATE).count() == 0


def test_html_escaped(pm_client, db):
    pm_client.post("/customers", data={"code": "C020", "name": "<script>alert(1)</script>"})
    r = pm_client.get("/customers")
    assert "<script>alert(1)</script>" not in r.text
    assert "&lt;script&gt;" in r.text


# ---------- 頁面：修改 ----------

def test_update_records_only_changed_fields(pm_client, db):
    c = _make(db, phone="02-0000-0000")
    r = pm_client.post(f"/customers/{c.id}", data={"name": "東昇塑膠", "brand": "Beta", "phone": "02-0000-0000", "address": ""})
    assert r.status_code == 200 and "已儲存" in r.text
    log = db.query(AuditLog).filter_by(action=audit.CUSTOMER_UPDATE).one()
    assert log.before == {"brand": "Alpha"} and log.after == {"brand": "Beta"}


def test_update_without_change_not_audited(pm_client, db):
    c = _make(db)
    r = pm_client.post(f"/customers/{c.id}", data={"name": "東昇塑膠", "brand": "Alpha", "phone": "", "address": ""})
    assert "沒有修改任何欄位" in r.text
    assert db.query(AuditLog).filter_by(action=audit.CUSTOMER_UPDATE).count() == 0


def test_code_cannot_be_changed(pm_client, db):
    c = _make(db)
    pm_client.post(f"/customers/{c.id}", data={"code": "HACK", "name": "東昇塑膠", "brand": "Alpha"})
    db.refresh(c)
    assert c.code == "C001"


def test_update_error_rolls_back(pm_client, db):
    c = _make(db)
    r = pm_client.post(f"/customers/{c.id}", data={"name": "", "brand": "Beta"})
    assert r.status_code == 400 and "公司名稱不能空白" in r.text
    db.refresh(c)
    assert c.name == "東昇塑膠" and c.brand == "Alpha"


def test_unknown_customer_404(pm_client):
    assert pm_client.get("/customers/9999", headers=HTML).status_code == 404
    assert pm_client.post("/customers/9999", data={"name": "x"}).status_code == 404


# ---------- 頁面：停用／啟用 ----------

def test_deactivate_and_activate_audited(pm_client, db):
    c = _make(db)
    pm_client.post(f"/customers/{c.id}/active", data={"active": "false"})
    db.refresh(c)
    assert not c.is_active
    pm_client.post(f"/customers/{c.id}/active", data={"active": "false"})  # 重複按不重複記
    pm_client.post(f"/customers/{c.id}/active", data={"active": "true"})
    db.refresh(c)
    assert c.is_active
    actions = [l.action for l in db.query(AuditLog).filter(AuditLog.action.like("customer.%")).order_by(AuditLog.id)]
    assert actions == [audit.CUSTOMER_DEACTIVATE, audit.CUSTOMER_ACTIVATE]


def test_no_delete_route(pm_client, db):
    """規則 R-07：沒有刪除功能。"""
    c = _make(db)
    assert pm_client.delete(f"/customers/{c.id}").status_code == 405
    assert db.get(Customer, c.id) is not None


# ---------- 權限 ----------

@pytest.mark.parametrize("role", [Role.ADMIN, Role.PM, Role.MANAGER])
def test_editors_see_forms(app_client, db, role):
    _login_as(app_client, db, role)
    c = _make(db)
    assert "新增客戶" in app_client.get("/customers").text
    assert "儲存" in app_client.get(f"/customers/{c.id}").text


@pytest.mark.parametrize("role", [Role.ENGINEER, Role.BOSS])
def test_viewers_can_read_but_not_edit(app_client, db, role):
    _login_as(app_client, db, role)
    c = _make(db)
    lst = app_client.get("/customers")
    assert lst.status_code == 200 and "C001" in lst.text and "新增客戶" not in lst.text
    detail = app_client.get(f"/customers/{c.id}")
    assert detail.status_code == 200 and "Alpha" in detail.text and "儲存" not in detail.text

    assert app_client.post("/customers", data={"code": "C099", "name": "x"}).status_code == 403
    assert app_client.post(f"/customers/{c.id}", data={"name": "被改了"}).status_code == 403
    assert app_client.post(f"/customers/{c.id}/active", data={"active": "false"}).status_code == 403
    db.refresh(c)
    assert c.name == "東昇塑膠" and c.is_active
    assert db.query(Customer).filter_by(code="C099").count() == 0


def test_not_logged_in_redirected(app_client):
    r = app_client.get("/customers", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_nav_has_customers_link(pm_client):
    assert 'href="/customers"' in pm_client.get("/").text


def test_audit_page_shows_chinese_readably(app_client, db):
    """稽核紀錄頁的中文要看得懂，不能變成 \\u6771 這種編碼。"""
    _login_as(app_client, db, Role.ADMIN)
    app_client.post("/customers", data={"code": "C030", "name": "東昇塑膠"})
    r = app_client.get("/admin/audit-logs")
    assert "東昇塑膠" in r.text


def test_audit_page_escapes_html(app_client, db):
    """稽核紀錄顯示使用者輸入的內容時，<script> 只能當文字顯示。"""
    _login_as(app_client, db, Role.ADMIN)
    app_client.post("/customers", data={"code": "C031", "name": "<script>alert(1)</script>"})
    r = app_client.get("/admin/audit-logs")
    assert "<script>alert(1)</script>" not in r.text
    assert "&lt;script&gt;" in r.text


def test_list_has_edit_and_toggle_buttons(pm_client, db):
    c = _make(db)
    html = pm_client.get("/customers").text
    assert f'href="/customers/{c.id}"' in html and ">修改<" in html and ">停用<" in html


def test_toggle_from_list_returns_to_list(pm_client, db):
    c = _make(db)
    r = pm_client.post(f"/customers/{c.id}/active", data={"active": "false", "back": "list"}, follow_redirects=False)
    assert r.headers["location"] == "/customers"
    assert ">啟用<" in pm_client.get("/customers").text


def test_back_param_cannot_redirect_elsewhere(pm_client, db):
    c = _make(db)
    r = pm_client.post(f"/customers/{c.id}/active", data={"active": "false", "back": "https://evil.example"},
                       follow_redirects=False)
    assert r.headers["location"] == f"/customers/{c.id}"


@pytest.mark.parametrize("role", [Role.ENGINEER, Role.BOSS])
def test_viewers_have_no_action_column(app_client, db, role):
    _login_as(app_client, db, role)
    _make(db)
    html = app_client.get("/customers").text
    assert "<th>操作</th>" not in html and ">停用<" not in html


# ---------- 新增改成獨立頁面 ----------

def test_list_has_add_button_not_form(pm_client):
    html = pm_client.get("/customers").text
    assert 'href="/customers/new"' in html
    assert 'method="post" action="/customers"' not in html


def test_new_page_for_editor(pm_client):
    r = pm_client.get("/customers/new")
    assert r.status_code == 200 and 'method="post" action="/customers"' in r.text


@pytest.mark.parametrize("role", [Role.ENGINEER, Role.BOSS])
def test_new_page_forbidden_for_viewers(app_client, db, role):
    _login_as(app_client, db, role)
    assert app_client.get("/customers/new", headers=HTML).status_code == 403


def test_create_error_shows_new_page(pm_client, db):
    r = pm_client.post("/customers", data={"code": "X", "name": "測試公司"})
    assert r.status_code == 400
    assert "<h1" in r.text and "新增客戶" in r.text and "測試公司" in r.text

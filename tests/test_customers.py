"""客戶（代碼＋品牌）的測試。只用假資料。"""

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


def _make(db, code="C001", brand="Alpha"):
    c = create_customer(db, code=code, brand=brand)
    db.commit()
    return c


@pytest.fixture
def pm_client(app_client, db):
    return _login_as(app_client, db, Role.PM)


# ---------- 服務層 ----------

def test_code_normalized_to_upper(db):
    assert _make(db, code="  c001 ").code == "C001"


@pytest.mark.parametrize("code", ["", "C", "C 01", "中文", "-C01", "C" * 21, "C01;DROP"])
def test_bad_code_rejected(db, code):
    with pytest.raises(CustomerError):
        create_customer(db, code=code, brand="Alpha")


def test_duplicate_code_rejected_case_insensitive(db):
    _make(db, code="C001")
    with pytest.raises(CustomerError, match="已經有人用了"):
        create_customer(db, code="c001", brand="Beta")


def test_brand_required(db):
    with pytest.raises(CustomerError, match="品牌不能空白"):
        create_customer(db, code="C002", brand="   ")


def test_duplicate_brand_rejected_case_insensitive(db):
    _make(db, code="C001", brand="Alpha")
    with pytest.raises(CustomerError, match="品牌 alpha 已經有了"):
        create_customer(db, code="C002", brand="alpha")


def test_brand_too_long_rejected_not_truncated(db):
    with pytest.raises(CustomerError, match="品牌最多 100"):
        create_customer(db, code="C004", brand="x" * 101)


def test_search_by_code_brand(db):
    _make(db, code="C001", brand="Alpha")
    _make(db, code="C002", brand="北辰")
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
    a = _make(db, code="C001", brand="Alpha")
    _make(db, code="C002", brand="Beta")
    a.is_active = False
    db.commit()
    assert [c.code for c in list_customers(db)] == ["C002", "C001"]


# ---------- 列表 ----------

def test_list_columns_and_actions(pm_client, db):
    c = _make(db)
    html = pm_client.get("/customers").text
    assert "<th>代碼</th><th>品牌</th><th>狀態</th><th>操作</th>" in html
    assert "公司名稱" not in html and "電話" not in html
    assert f'href="/customers/{c.id}"' in html  # 修改
    assert f'href="/customers/{c.id}/contacts"' in html  # 聯繫人
    assert ">修改<" in html and ">停用<" in html and ">聯繫人<" in html
    assert 'href="/customers/new"' in html


def test_code_not_a_link(pm_client, db):
    _make(db)
    assert "<td>C001</td>" in pm_client.get("/customers").text


def test_html_escaped(pm_client, db):
    pm_client.post("/customers", data={"code": "C020", "brand": "<script>alert(1)</script>"})
    r = pm_client.get("/customers")
    assert "<script>alert(1)</script>" not in r.text and "&lt;script&gt;" in r.text


# ---------- 新增 ----------

def test_new_page_for_editor(pm_client):
    r = pm_client.get("/customers/new")
    assert r.status_code == 200 and 'method="post" action="/customers"' in r.text


def test_create_goes_to_contacts_and_audited(pm_client, db):
    r = pm_client.post("/customers", data={"code": "c010", "brand": "Gamma"}, follow_redirects=False)
    assert r.status_code == 303
    c = db.query(Customer).filter_by(code="C010").one()
    assert r.headers["location"] == f"/customers/{c.id}/contacts"
    log = db.query(AuditLog).filter_by(action=audit.CUSTOMER_CREATE).one()
    assert log.target_type == "customer" and log.target_id == c.id
    assert log.after == {"code": "C010", "brand": "Gamma", "is_active": True}


def test_create_error_keeps_form_values(pm_client, db):
    _make(db, code="C001")
    r = pm_client.post("/customers", data={"code": "C001", "brand": "Delta"})
    assert r.status_code == 400
    assert "已經有人用了" in r.text and "Delta" in r.text and "新增品牌" in r.text
    assert db.query(AuditLog).filter_by(action=audit.CUSTOMER_CREATE).count() == 0


# ---------- 修改 ----------

def test_edit_page_shows_code_readonly(pm_client, db):
    c = _make(db)
    html = pm_client.get(f"/customers/{c.id}").text
    assert 'value="C001" disabled' in html and 'value="Alpha"' in html


def test_update_brand_audited(pm_client, db):
    c = _make(db)
    r = pm_client.post(f"/customers/{c.id}", data={"brand": "Beta"})
    assert r.status_code == 200 and "已儲存" in r.text
    log = db.query(AuditLog).filter_by(action=audit.CUSTOMER_UPDATE).one()
    assert log.before == {"brand": "Alpha"} and log.after == {"brand": "Beta"}


def test_update_same_brand_not_audited(pm_client, db):
    c = _make(db)
    r = pm_client.post(f"/customers/{c.id}", data={"brand": "Alpha"})
    assert "沒有修改任何欄位" in r.text
    assert db.query(AuditLog).filter_by(action=audit.CUSTOMER_UPDATE).count() == 0


def test_update_to_other_customers_brand_rejected(pm_client, db):
    _make(db, code="C001", brand="Alpha")
    b = _make(db, code="C002", brand="Beta")
    r = pm_client.post(f"/customers/{b.id}", data={"brand": "ALPHA"})
    assert r.status_code == 400 and "已經有了" in r.text
    db.refresh(b)
    assert b.brand == "Beta"


def test_code_cannot_be_changed(pm_client, db):
    c = _make(db)
    pm_client.post(f"/customers/{c.id}", data={"code": "HACK", "brand": "Alpha"})
    db.refresh(c)
    assert c.code == "C001"


def test_update_error_rolls_back(pm_client, db):
    c = _make(db)
    r = pm_client.post(f"/customers/{c.id}", data={"brand": ""})
    assert r.status_code == 400 and "品牌不能空白" in r.text
    db.refresh(c)
    assert c.brand == "Alpha"


def test_unknown_customer_404(pm_client):
    assert pm_client.get("/customers/9999", headers=HTML).status_code == 404
    assert pm_client.post("/customers/9999", data={"brand": "x"}).status_code == 404


# ---------- 停用／啟用 ----------

def test_deactivate_and_activate_audited_and_back_to_list(pm_client, db):
    c = _make(db)
    r = pm_client.post(f"/customers/{c.id}/active", data={"active": "false"}, follow_redirects=False)
    assert r.headers["location"] == "/customers"
    db.refresh(c)
    assert not c.is_active
    pm_client.post(f"/customers/{c.id}/active", data={"active": "false"})  # 重複按不重複記
    pm_client.post(f"/customers/{c.id}/active", data={"active": "true"})
    db.refresh(c)
    assert c.is_active
    actions = [l.action for l in db.query(AuditLog).filter(AuditLog.action.like("customer.%")).order_by(AuditLog.id)]
    assert actions == [audit.CUSTOMER_DEACTIVATE, audit.CUSTOMER_ACTIVATE]


def test_redirect_target_cannot_be_chosen(pm_client, db):
    """停用後一律回列表，傳什麼網址都沒用（不會 open redirect）。"""
    c = _make(db)
    r = pm_client.post(f"/customers/{c.id}/active",
                       data={"active": "false", "back": "https://evil.example", "next": "https://evil.example"},
                       follow_redirects=False)
    assert r.headers["location"] == "/customers"


def test_no_delete_route(pm_client, db):
    """規則 R-07：沒有刪除功能。"""
    c = _make(db)
    assert pm_client.delete(f"/customers/{c.id}").status_code == 405
    assert db.get(Customer, c.id) is not None


# ---------- 權限 ----------

@pytest.mark.parametrize("role", [Role.ADMIN, Role.PM, Role.MANAGER])
def test_editors_can_open_forms(app_client, db, role):
    _login_as(app_client, db, role)
    c = _make(db)
    assert "＋ 新增品牌" in app_client.get("/customers").text
    assert app_client.get(f"/customers/{c.id}").status_code == 200


@pytest.mark.parametrize("role", [Role.ENGINEER, Role.BOSS])
def test_viewers_can_read_but_not_edit(app_client, db, role):
    _login_as(app_client, db, role)
    c = _make(db)
    html = app_client.get("/customers").text
    assert "C001" in html and "Alpha" in html
    assert "新增品牌" not in html and ">修改<" not in html and ">停用<" not in html
    assert ">聯繫人<" in html  # 聯繫人按鈕大家都看得到

    assert app_client.get("/customers/new", headers=HTML).status_code == 403
    assert app_client.get(f"/customers/{c.id}", headers=HTML).status_code == 403
    assert app_client.post("/customers", data={"code": "C099", "brand": "x"}).status_code == 403
    assert app_client.post(f"/customers/{c.id}", data={"brand": "被改了"}).status_code == 403
    assert app_client.post(f"/customers/{c.id}/active", data={"active": "false"}).status_code == 403
    db.refresh(c)
    assert c.brand == "Alpha" and c.is_active
    assert db.query(Customer).filter_by(code="C099").count() == 0


def test_not_logged_in_redirected(app_client):
    r = app_client.get("/customers", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_nav_has_customers_link(pm_client):
    assert 'href="/customers"' in pm_client.get("/").text


# ---------- 稽核紀錄頁 ----------

def test_audit_page_shows_chinese_readably(app_client, db):
    """稽核紀錄頁的中文要看得懂，不能變成 \\u6771 這種編碼。"""
    _login_as(app_client, db, Role.ADMIN)
    app_client.post("/customers", data={"code": "C030", "brand": "東昇"})
    assert "東昇" in app_client.get("/admin/audit-logs").text


def test_audit_page_escapes_html(app_client, db):
    """稽核紀錄顯示使用者輸入的內容時，<script> 只能當文字顯示。"""
    _login_as(app_client, db, Role.ADMIN)
    app_client.post("/customers", data={"code": "C031", "brand": "<script>alert(1)</script>"})
    r = app_client.get("/admin/audit-logs")
    assert "<script>alert(1)</script>" not in r.text and "&lt;script&gt;" in r.text

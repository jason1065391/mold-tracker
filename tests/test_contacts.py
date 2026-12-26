"""客戶聯繫人的測試。只用假資料。"""

import pytest

from app import audit
from app.customers import CustomerError, create_contact, create_customer, list_contacts
from app.models import AuditLog, CustomerContact, JobTitle, Role
from app.users import create_user

HTML = {"accept": "text/html"}


def _login_as(client, db, role):
    email = f"{role.value}@example.com"
    create_user(db, email=email, name=role.label, password="pass-word-1", role=role)
    db.commit()
    assert client.post("/login", data={"email": email, "password": "pass-word-1"},
                       follow_redirects=False).status_code == 303
    return client


def _customer(db, code="C001", brand="Alpha"):
    c = create_customer(db, code=code, brand=brand)
    db.commit()
    return c


def _contact(db, c, name="王小明", title="engineer", **kw):
    ct = create_contact(db, c, name=name, title=title, **kw)
    db.commit()
    return ct


@pytest.fixture
def pm_client(app_client, db):
    return _login_as(app_client, db, Role.PM)


# ---------- 服務層 ----------

def test_create_contact_cleans_fields(db):
    c = _customer(db)
    ct = _contact(db, c, name="  王小明 ", title="sales", email=" Wang@Example.COM ", phone="",
                  address=" 台中市測試路 1 號 ")
    assert ct.name == "王小明" and ct.email == "wang@example.com" and ct.phone is None
    assert ct.address == "台中市測試路 1 號"


@pytest.mark.parametrize("kw,msg", [
    ({"name": "", "title": "sales"}, "姓名"),
    ({"name": "王小明", "title": ""}, "職位"),
    ({"name": "王小明", "title": "ceo"}, "職位"),
    ({"name": "王小明", "title": "sales", "email": "not-an-email"}, "email"),
    ({"name": "王小明", "title": "sales", "email": "@example.com"}, "email"),
    ({"name": "王" * 101, "title": "sales"}, "姓名最多"),
    ({"name": "王小明", "title": "sales", "address": "路" * 256}, "地址最多"),
])
def test_contact_validation(db, kw, msg):
    c = _customer(db)
    with pytest.raises(CustomerError, match=msg):
        create_contact(db, c, **kw)


def test_same_title_allowed_multiple_times(db):
    c = _customer(db)
    _contact(db, c, name="王小明", title="sales")
    _contact(db, c, name="林小美", title="sales")
    assert len(list_contacts(db, c, title="sales")) == 2


def test_all_job_titles_accepted(db):
    c = _customer(db)
    for t in JobTitle:
        _contact(db, c, name=f"測試{t.label}", title=t.value)
    assert len(list_contacts(db, c)) == len(JobTitle)


def test_list_filter_by_title_and_customer(db):
    a, b = _customer(db, "C001"), _customer(db, "C002", "Beta")
    _contact(db, a, name="王小明", title="engineer")
    _contact(db, a, name="陳小華", title="finance")
    _contact(db, b, name="林小美", title="finance")
    assert [x.name for x in list_contacts(db, a, title="finance")] == ["陳小華"]
    assert len(list_contacts(db, a)) == 2
    assert len(list_contacts(db, a, title="不存在的職位")) == 2  # 不認得就不篩選


# ---------- 頁面 ----------

def test_contacts_page_shows_fields(pm_client, db):
    c = _customer(db)
    _contact(db, c, name="陳小華", title="finance", phone="02-0000-0001", address="台中市測試路 2 號")
    html = pm_client.get(f"/customers/{c.id}/contacts").text
    assert "陳小華" in html and "財務" in html and "02-0000-0001" in html and "台中市測試路 2 號" in html
    assert "Alpha" in html
    assert f'href="/customers/{c.id}/contacts/new"' in html


def test_detail_filter(pm_client, db):
    c = _customer(db)
    _contact(db, c, name="王小明", title="engineer")
    _contact(db, c, name="陳小華", title="finance")
    html = pm_client.get(f"/customers/{c.id}/contacts?title=finance").text
    assert "陳小華" in html and "王小明" not in html


def test_create_contact_page_and_audit(pm_client, db):
    c = _customer(db)
    assert pm_client.get(f"/customers/{c.id}/contacts/new").status_code == 200
    r = pm_client.post(f"/customers/{c.id}/contacts",
                       data={"name": "林小美", "title": "purchasing", "email": "lin@example.com",
                             "address": "台中市測試路 3 號"},
                       follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/customers/{c.id}/contacts"
    ct = db.query(CustomerContact).one()
    assert ct.customer_id == c.id and ct.title == "purchasing"
    log = db.query(AuditLog).filter_by(action=audit.CONTACT_CREATE).one()
    assert log.target_type == "customer_contact" and log.target_id == ct.id
    assert log.after["customer_id"] == c.id and log.after["address"] == "台中市測試路 3 號"


def test_create_error_keeps_values(pm_client, db):
    c = _customer(db)
    r = pm_client.post(f"/customers/{c.id}/contacts", data={"name": "林小美", "title": "", "phone": "02-0000-0002"})
    assert r.status_code == 400 and "請選擇職位" in r.text and "林小美" in r.text and "02-0000-0002" in r.text
    assert db.query(CustomerContact).count() == 0


def test_update_contact_audits_changes_only(pm_client, db):
    c = _customer(db)
    ct = _contact(db, c, title="engineer")
    r = pm_client.post(f"/customers/{c.id}/contacts/{ct.id}",
                       data={"name": "王小明", "title": "manager", "phone": "", "email": ""}, follow_redirects=False)
    assert r.status_code == 303
    log = db.query(AuditLog).filter_by(action=audit.CONTACT_UPDATE).one()
    assert log.before == {"title": "engineer"} and log.after == {"title": "manager"}


def test_update_error_rolls_back(pm_client, db):
    c = _customer(db)
    ct = _contact(db, c)
    r = pm_client.post(f"/customers/{c.id}/contacts/{ct.id}", data={"name": "", "title": "sales"})
    assert r.status_code == 400 and "姓名不能空白" in r.text
    db.refresh(ct)
    assert ct.name == "王小明" and ct.title == "engineer"


def test_deactivate_and_activate(pm_client, db):
    c = _customer(db)
    ct = _contact(db, c)
    pm_client.post(f"/customers/{c.id}/contacts/{ct.id}/active", data={"active": "false"})
    pm_client.post(f"/customers/{c.id}/contacts/{ct.id}/active", data={"active": "false"})  # 重複按不重複記
    db.refresh(ct)
    assert not ct.is_active
    assert "停用" in pm_client.get(f"/customers/{c.id}/contacts").text
    pm_client.post(f"/customers/{c.id}/contacts/{ct.id}/active", data={"active": "true"})
    actions = [l.action for l in db.query(AuditLog).filter(AuditLog.action.like("contact.%")).order_by(AuditLog.id)]
    # _contact() 直接用服務層建立，沒有寫稽核紀錄，所以只有停用、啟用兩筆
    assert actions == [audit.CONTACT_DEACTIVATE, audit.CONTACT_ACTIVATE]


def test_no_delete_route(pm_client, db):
    c = _customer(db)
    ct = _contact(db, c)
    assert pm_client.delete(f"/customers/{c.id}/contacts/{ct.id}").status_code == 405


# ---------- IDOR：不能從別的客戶的網址動到這個聯繫人 ----------

def test_cannot_touch_contact_via_other_customer_url(pm_client, db):
    a, b = _customer(db, "C001"), _customer(db, "C002", "Beta")
    ct = _contact(db, a)  # 屬於 A
    assert pm_client.get(f"/customers/{b.id}/contacts/{ct.id}", headers=HTML).status_code == 404
    assert pm_client.post(f"/customers/{b.id}/contacts/{ct.id}", data={"name": "被改了", "title": "sales"}).status_code == 404
    assert pm_client.post(f"/customers/{b.id}/contacts/{ct.id}/active", data={"active": "false"}).status_code == 404
    db.refresh(ct)
    assert ct.name == "王小明" and ct.is_active and ct.customer_id == a.id


def test_unknown_customer_or_contact_404(pm_client, db):
    c = _customer(db)
    assert pm_client.get("/customers/9999/contacts/new", headers=HTML).status_code == 404
    assert pm_client.get(f"/customers/{c.id}/contacts/9999", headers=HTML).status_code == 404


# ---------- 權限 ----------

@pytest.mark.parametrize("role", [Role.ENGINEER, Role.BOSS])
def test_viewers_see_contacts_but_cannot_edit(app_client, db, role):
    _login_as(app_client, db, role)
    c = _customer(db)
    ct = _contact(db, c, name="陳小華", title="finance")
    html = app_client.get(f"/customers/{c.id}/contacts").text
    assert "陳小華" in html and "新增聯繫人" not in html and "<th>操作</th>" not in html
    assert app_client.get(f"/customers/{c.id}/contacts/new", headers=HTML).status_code == 403
    assert app_client.post(f"/customers/{c.id}/contacts", data={"name": "x", "title": "sales"}).status_code == 403
    assert app_client.post(f"/customers/{c.id}/contacts/{ct.id}", data={"name": "被改了", "title": "sales"}).status_code == 403
    assert app_client.post(f"/customers/{c.id}/contacts/{ct.id}/active", data={"active": "false"}).status_code == 403
    db.refresh(ct)
    assert ct.name == "陳小華" and ct.is_active
    assert db.query(CustomerContact).count() == 1


def test_contact_repr_has_no_personal_data(db):
    c = _customer(db)
    ct = _contact(db, c, name="王小明", phone="02-0000-0003")
    assert "王小明" not in repr(ct) and "02-0000-0003" not in repr(ct)

"""1c-3／1c-4：模具專案（列表、專案頁、新增、修改）的測試。只用假資料。"""

from datetime import date

import pytest

from app import audit
from app.customers import create_contact, create_customer
from app.deps import get_today
from app.models import AuditLog, Molding, Project, Role
from app.projects import (
    DATE_FIELDS, ProjectError, ProjectInput, check_date_order, clean_items, create_project,
    list_projects, next_milestone, next_project_code, update_project,
)
from app.users import create_user

HTML = {"accept": "text/html"}
TODAY = date(2026, 12, 26)


def _user(db, role, email=None, active=True):
    u = create_user(db, email=email or f"{role.value}@example.com", name=f"{role.label}王", password="pass-word-1", role=role)
    u.is_active = active
    db.commit()
    return u


def _login_as(client, db, role):
    u = _user(db, role)
    client.app.dependency_overrides[get_today] = lambda: TODAY  # 固定「今天」
    assert client.post("/login", data={"email": u.email, "password": "pass-word-1"},
                       follow_redirects=False).status_code == 303
    return u


@pytest.fixture
def base(db):
    """一個客戶、一位聯繫人、一位 PM。"""
    c = create_customer(db, code="C001", brand="Alpha")
    db.flush()
    ct = create_contact(db, c, name="王小明", title="engineer", phone="02-0000-0001", address="台中市測試路 1 號")
    pm = _user(db, Role.PM, email="pm1@example.com")
    db.commit()
    return {"customer": c, "contact": ct, "pm": pm}


def _input(base, **kw):
    """服務層用的資料。日期可以直接寫成參數（inquiry_date=...），實際日期用 actuals={...}。"""
    dates = {"inquiry_date": date(2026, 12, 1)}
    dates.update({f: kw.pop(f) for f in DATE_FIELDS if f in kw})
    data = dict(name="手機殼上蓋", customer_id=base["customer"].id, contact_id=base["contact"].id,
                pm_id=base["pm"].id, molding="single", items=[("PC", "DEMO-1001")])
    data.update(kw)
    return ProjectInput(dates=dates, **data)


def _form(base, items=(("PC", "DEMO-1001"), ("TPE", "DEMO-1001")), **kw):
    """頁面表單：材料＋料號是同名的多個欄位，一行一組。預設雙料兩行。"""
    data = {"name": "手機殼上蓋", "customer_id": str(base["customer"].id), "contact_id": str(base["contact"].id),
            "pm_id": str(base["pm"].id), "molding": "double",
            "item_material": [m for m, _ in items], "item_part_number": [pn for _, pn in items],
            "inquiry_date": "2026-12-01", "t1_trial_date": "2027-01-15"}
    data.update(kw)
    return data


@pytest.fixture
def pm_client(app_client, db, base):
    _login_as(app_client, db, Role.MANAGER)
    yield app_client
    app_client.app.dependency_overrides.pop(get_today, None)


# ---------- 編號 ----------

def test_code_starts_at_001_each_year(db, base):
    assert next_project_code(db, TODAY) == "P2026-001"
    create_project(db, _input(base), today=TODAY)
    create_project(db, _input(base), today=TODAY)
    assert next_project_code(db, TODAY) == "P2026-003"
    assert next_project_code(db, date(2027, 1, 2)) == "P2027-001"


def test_code_goes_past_999(db, base):
    p = create_project(db, _input(base), today=TODAY)
    p.code = "P2026-999"
    db.flush()
    assert next_project_code(db, TODAY) == "P2026-1000"


def test_code_uses_creation_year_not_inquiry_date(db, base):
    p = create_project(db, _input(base, inquiry_date=date(2027, 3, 1)), today=TODAY)
    assert p.code == "P2026-001" and p.stage == "REQ" and p.status == "active"


# ---------- 檢查 ----------

def test_items_cleaned():
    rows = [(" PC ", " DEMO-1001 "), ("", ""), ("PC", "DEMO-1001"), ("TPE", "DEMO-1001")]
    assert clean_items(rows, Molding.DOUBLE) == [("PC", "DEMO-1001"), ("TPE", "DEMO-1001")]


@pytest.mark.parametrize("rows,molding,msg", [
    ([("", "")], Molding.SINGLE, "請填材料和料號"),
    ([("PC", "")], Molding.SINGLE, "第 1 行要填料號"),
    ([("PC", "DEMO-1"), ("", "DEMO-2")], Molding.SINGLE, "第 2 行要填材料"),
    ([("PC", "DEMO-1")], Molding.DOUBLE, "雙料至少要 2 行"),
    ([("X" * 101, "DEMO-1")], Molding.SINGLE, "材料最多 100"),
    ([("PC", "X" * 51)], Molding.SINGLE, "料號最多 50"),
    ([("PC", f"P{i}") for i in range(21)], Molding.SINGLE, "最多 20 行"),
])
def test_items_validation(rows, molding, msg):
    with pytest.raises(ProjectError, match=msg):
        clean_items(rows, molding)


def test_left_right_parts_can_add_rows(db, base):
    """左右件：單料也可以有 2 行（同材料、不同料號）。"""
    p = create_project(db, _input(base, items=[("PC", "DEMO-L"), ("PC", "DEMO-R")]), today=TODAY)
    assert [(i.position, i.material, i.part_number) for i in p.items] == [(0, "PC", "DEMO-L"), (1, "PC", "DEMO-R")]
    assert p.part_number_list == ["DEMO-L", "DEMO-R"]


def test_date_order():
    check_date_order({"inquiry_date": date(2026, 1, 1), "t1_trial_date": date(2026, 2, 1), "mp_date": date(2026, 5, 1)})
    check_date_order({"t1_trial_date": date(2026, 2, 1), "t1_sample_date": date(2026, 2, 1)})  # 同一天可以
    with pytest.raises(ProjectError, match="T1 樣品寄送日.*不能早於T1 試模日"):
        check_date_order({"t1_trial_date": date(2026, 2, 10), "t1_sample_date": date(2026, 2, 1)})
    with pytest.raises(ProjectError, match="量產日.*不能早於詢價日"):  # 中間沒填也會比
        check_date_order({"inquiry_date": date(2026, 3, 1), "mp_date": date(2026, 1, 1)})


@pytest.mark.parametrize("kw,msg", [
    ({"name": "  "}, "專案名稱"),
    ({"name": "x" * 201}, "專案名稱最多"),
    ({"inquiry_date": None}, "詢價日"),
    ({"customer_id": None}, "請選擇品牌"),
    ({"customer_id": 9999}, "請選擇品牌"),
    ({"pm_id": None}, "請選擇 PM"),
    ({"molding": "triple"}, "成型方式"),
])
def test_validation(db, base, kw, msg):
    with pytest.raises(ProjectError, match=msg):
        create_project(db, _input(base, **kw), today=TODAY)


def test_contact_must_belong_to_customer(db, base):
    other = create_customer(db, code="C002", brand="Beta")
    db.flush()
    other_ct = create_contact(db, other, name="林小美", title="sales")
    db.flush()
    with pytest.raises(ProjectError, match="不屬於這個品牌"):
        create_project(db, _input(base, contact_id=other_ct.id), today=TODAY)


def test_contact_optional(db, base):
    assert create_project(db, _input(base, contact_id=None), today=TODAY).contact_id is None


@pytest.mark.parametrize("role,active,ok", [
    (Role.PM, True, True), (Role.MANAGER, True, True),
    (Role.ENGINEER, True, False), (Role.ADMIN, True, False), (Role.BOSS, True, False),
    (Role.PM, False, False),
])
def test_pm_candidates(db, base, role, active, ok):
    u = _user(db, role, email=f"cand-{role.value}-{active}@example.com", active=active)
    if ok:
        assert create_project(db, _input(base, pm_id=u.id), today=TODAY).pm_id == u.id
    else:
        with pytest.raises(ProjectError, match="PM 只能選"):
            create_project(db, _input(base, pm_id=u.id), today=TODAY)


def test_inactive_customer_or_contact_rejected_for_new(db, base):
    base["contact"].is_active = False
    db.flush()
    with pytest.raises(ProjectError, match="聯繫人 王小明 已停用"):
        create_project(db, _input(base), today=TODAY)
    base["customer"].is_active = False
    db.flush()
    with pytest.raises(ProjectError, match="品牌 Alpha 已停用"):
        create_project(db, _input(base, contact_id=None), today=TODAY)


def test_existing_project_keeps_deactivated_links(db, base):
    """客戶、聯繫人、PM 後來停用了，修改專案其他欄位時不會被擋。"""
    p = create_project(db, _input(base), today=TODAY)
    base["customer"].is_active = base["contact"].is_active = base["pm"].is_active = False
    db.flush()
    update_project(db, p, _input(base, name="改名"), today=TODAY)
    assert p.name == "改名"


# ---------- 查詢 ----------

def test_list_filters_and_search(db, base):
    a = create_project(db, _input(base, name="上蓋"), today=TODAY)
    b = create_project(db, _input(base, name="下蓋", molding="double",
                                  items=[("PC", "DEMO-2001"), ("TPE", "DEMO-2001")]), today=TODAY)
    b.stage = "TRIAL"
    db.flush()
    assert [p.id for p in list_projects(db)] == [b.id, a.id]  # 新的在前
    assert [p.id for p in list_projects(db, q="2001")] == [b.id]  # 搜料號
    assert [p.id for p in list_projects(db, q="p2026-001")] == [a.id]
    assert [p.id for p in list_projects(db, stage="TRIAL")] == [b.id]
    assert [p.id for p in list_projects(db, molding="double")] == [b.id]
    assert list_projects(db, customer_id=9999) == []
    assert list_projects(db, q="%") == [] and list_projects(db, q="_") == []


def test_next_milestone(db, base):
    p = create_project(db, _input(base, inquiry_date=date(2026, 12, 1), t1_trial_date=date(2027, 1, 15),
                                  mp_date=date(2027, 4, 1)), today=TODAY)
    assert next_milestone(p, TODAY) == ("T1 試模日", date(2027, 1, 15))
    assert next_milestone(p, date(2027, 1, 15)) == ("T1 試模日", date(2027, 1, 15))  # 當天也算
    assert next_milestone(p, date(2027, 5, 1)) is None


# ---------- 頁面 ----------

def test_create_via_page(pm_client, db, base):
    assert pm_client.get("/projects/new").status_code == 200
    r = pm_client.post("/projects", data=_form(base), follow_redirects=False)
    assert r.status_code == 303
    p = db.query(Project).one()
    assert r.headers["location"] == f"/projects/{p.id}"
    assert p.code == "P2026-001" and p.molding == "double"
    assert [(i.material, i.part_number) for i in p.items] == [("PC", "DEMO-1001"), ("TPE", "DEMO-1001")]
    assert p.t1_trial_date == date(2027, 1, 15)
    log = db.query(AuditLog).filter_by(action=audit.PROJECT_CREATE).one()
    assert log.target_type == "project" and log.after["code"] == "P2026-001"
    assert log.after["t1_trial_date"] == "2027-01-15"
    assert log.after["items"] == ["PC / DEMO-1001", "TPE / DEMO-1001"]


def test_create_error_keeps_values(pm_client, db, base):
    r = pm_client.post("/projects", data=_form(base, items=[("PC", "DEMO-1001"), ("TPE", "DEMO-1002")],
                                               t1_sample_date="2027-01-01"))  # 早於 T1 試模
    assert r.status_code == 400 and "不能早於" in r.text
    assert "手機殼上蓋" in r.text and 'value="DEMO-1002"' in r.text and 'value="2027-01-01"' in r.text
    assert db.query(Project).count() == 0


def test_bad_date_format_shows_error_not_422(pm_client, base):
    r = pm_client.post("/projects", data=_form(base, inquiry_date="2026/13/40"))
    assert r.status_code == 400 and "詢價日格式不正確" in r.text


def test_tampered_contact_rejected(pm_client, db, base):
    """就算繞過畫面的 JavaScript，送出別家客戶的聯繫人也會被伺服器擋下來。"""
    other = create_customer(db, code="C002", brand="Beta")
    db.flush()
    other_ct = create_contact(db, other, name="林小美", title="sales")
    db.commit()
    r = pm_client.post("/projects", data=_form(base, contact_id=str(other_ct.id)))
    assert r.status_code == 400 and "不屬於這個品牌" in r.text


def test_list_page(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    html = pm_client.get("/projects").text
    assert "P2026-001" in html and "手機殼上蓋" in html and "Alpha" in html and "雙料" in html
    assert "T1 試模日 01/15" in html  # 下一個日期
    assert ">開啟<" in html and ">修改<" not in html and 'href="/projects/new"' in html


def test_project_page_shows_contact_without_phone_or_address(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    p = db.query(Project).one()
    html = pm_client.get(f"/projects/{p.id}").text
    assert "王小明" in html
    # 使用者決定：電話、寄樣品地址不顯示在專案頁（到客戶的聯繫人頁找）
    assert "台中市測試路 1 號" not in html and "02-0000-0001" not in html
    assert 'value="DEMO-1001"' in html and 'value="TPE"' in html and 'value="2027-01-15"' in html and "下一個" in html
    assert 'id="project_form"' in html  # 有權限的人打開就是表單


def test_update_audits_changes_only(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    p = db.query(Project).one()
    r = pm_client.post(f"/projects/{p.id}", data=_form(base, mp_date="2027-04-01"), follow_redirects=False)
    assert r.status_code == 303
    log = db.query(AuditLog).filter_by(action=audit.PROJECT_UPDATE).one()
    assert log.before == {"mp_date": None} and log.after == {"mp_date": "2027-04-01"}


def test_update_cannot_change_code_or_stage(pm_client, db, base):
    """編號、狀態不能從表單改；階段只跟著實際日期走，表單送 stage 也沒用。"""
    pm_client.post("/projects", data=_form(base))
    p = db.query(Project).one()
    pm_client.post(f"/projects/{p.id}", data=_form(base, code="HACK", stage="MP", status="closed"))
    db.refresh(p)
    assert p.code == "P2026-001" and p.stage == "REQ" and p.status == "active"


def test_update_error_rolls_back(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    p = db.query(Project).one()
    r = pm_client.post(f"/projects/{p.id}", data=_form(base, name=""))
    assert r.status_code == 400
    db.refresh(p)
    assert p.name == "手機殼上蓋"


def test_unknown_project_404(pm_client):
    assert pm_client.get("/projects/9999", headers=HTML).status_code == 404


def test_old_edit_url_redirects(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    p = db.query(Project).one()
    r = pm_client.get(f"/projects/{p.id}/edit", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/projects/{p.id}"


def test_no_delete_route(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    p = db.query(Project).one()
    assert pm_client.delete(f"/projects/{p.id}").status_code == 405


def test_nav_has_projects_link(pm_client):
    assert 'href="/projects"' in pm_client.get("/").text


# ---------- 權限 ----------

@pytest.mark.parametrize("role", [Role.ENGINEER, Role.BOSS])
def test_viewers_read_only(app_client, db, base, role):
    p = create_project(db, _input(base), today=TODAY)
    db.commit()
    _login_as(app_client, db, role)
    html = app_client.get("/projects").text
    assert "P2026-001" in html and ">查看<" in html and ">開啟<" not in html and "新增專案" not in html
    detail = app_client.get(f"/projects/{p.id}")
    assert detail.status_code == 200 and "王小明" in detail.text and "DEMO-1001" in detail.text
    assert "02-0000-0001" not in detail.text  # 唯讀畫面也不顯示電話
    body = detail.text.split("← 專案列表")[1]  # 只看頁面本體（上方的登出按鈕也有 input）
    assert 'id="project_form"' not in body and "<input" not in body and "<select" not in body

    assert app_client.get("/projects/new", headers=HTML).status_code == 403
    assert app_client.post("/projects", data=_form(base)).status_code == 403
    assert app_client.post(f"/projects/{p.id}", data=_form(base, name="被改了")).status_code == 403
    db.refresh(p)
    assert p.name == "手機殼上蓋" and db.query(Project).count() == 1
    app_client.app.dependency_overrides.pop(get_today, None)


def test_code_collision_asks_to_retry(pm_client, db, base, monkeypatch):
    """兩個人同時新增、算到同一個編號：第二個人看到「請再按一次」，不會壞掉也不會重複。"""
    pm_client.post("/projects", data=_form(base))
    monkeypatch.setattr("app.projects.next_project_code", lambda db, today: "P2026-001")
    r = pm_client.post("/projects", data=_form(base, name="另一個專案"))
    assert r.status_code == 409 and "請再按一次" in r.text and "另一個專案" in r.text
    assert db.query(Project).count() == 1


# ---------- 材料＋料號、備註 ----------

def test_items_replaced_on_update_and_audited(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    p = db.query(Project).one()
    r = pm_client.post(f"/projects/{p.id}", data=_form(base, molding="single", items=[("ABS", "DEMO-9")],
                                                      notes="客戶改材料"), follow_redirects=False)
    assert r.status_code == 303
    db.refresh(p)
    assert [(i.material, i.part_number) for i in p.items] == [("ABS", "DEMO-9")]
    log = db.query(AuditLog).filter_by(action=audit.PROJECT_UPDATE).one()
    assert log.after["items"] == ["ABS / DEMO-9"] and log.after["notes"] == "客戶改材料"


def test_same_items_not_audited(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    p = db.query(Project).one()
    pm_client.post(f"/projects/{p.id}", data=_form(base))
    assert db.query(AuditLog).filter_by(action=audit.PROJECT_UPDATE).count() == 0


def test_double_needs_two_rows_on_page(pm_client, db, base):
    r = pm_client.post("/projects", data=_form(base, items=[("PC", "DEMO-1001")]))
    assert r.status_code == 400 and "雙料至少要 2 行" in r.text
    assert db.query(Project).count() == 0


def test_notes_too_long(db, base):
    with pytest.raises(ProjectError, match="備註最多"):
        create_project(db, _input(base, notes="x" * 2001), today=TODAY)


def test_search_by_part_number_no_duplicates(db, base):
    """雙料兩行同一個料號，搜尋時專案只出現一次。"""
    create_project(db, _input(base, molding="double", items=[("PC", "DEMO-7"), ("TPE", "DEMO-7")]), today=TODAY)
    assert len(list_projects(db, q="DEMO-7")) == 1

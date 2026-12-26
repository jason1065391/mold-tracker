"""1c-3：模具專案（列表、查看、新增、修改）的測試。只用假資料。"""

from datetime import date

import pytest

from app import audit
from app.customers import create_contact, create_customer
from app.deps import get_today
from app.models import AuditLog, Project, Role
from app.projects import (
    ProjectError, ProjectInput, check_date_order, clean_part_numbers, create_project,
    list_projects, next_milestone, next_project_code,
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
    data = dict(name="手機殼上蓋", customer_id=base["customer"].id, contact_id=base["contact"].id,
                pm_id=base["pm"].id, part_numbers="DEMO-1001", molding="single", inquiry_date=date(2026, 12, 1),
                material_1="PC")
    data.update(kw)
    return ProjectInput(**data)


def _form(base, **kw):
    data = {"name": "手機殼上蓋", "customer_id": str(base["customer"].id), "contact_id": str(base["contact"].id),
            "pm_id": str(base["pm"].id), "part_numbers": "DEMO-1001\nDEMO-1002", "molding": "double",
            "material_1": "PC", "material_2": "TPE",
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
    assert p.code == "P2026-001" and p.stage == "RFQ" and p.status == "active"


# ---------- 檢查 ----------

def test_part_numbers_cleaned():
    assert clean_part_numbers("  DEMO-1001 \n\nDEMO-1002\nDEMO-1001\n") == "DEMO-1001\nDEMO-1002"
    assert clean_part_numbers("  \n ") is None


def test_part_numbers_limits():
    with pytest.raises(ProjectError, match="最多 50"):
        clean_part_numbers("X" * 51)
    with pytest.raises(ProjectError, match="最多 20 個"):
        clean_part_numbers("\n".join(f"P{i}" for i in range(21)))


def test_date_order():
    check_date_order({"inquiry_date": date(2026, 1, 1), "t1_trial_date": date(2026, 2, 1), "mp_date": date(2026, 5, 1)})
    check_date_order({"t1_trial_date": date(2026, 2, 1), "t1_sample_date": date(2026, 2, 1)})  # 同一天可以
    with pytest.raises(ProjectError, match="T1 樣品寄送日.*不能早於T1 試模日"):
        check_date_order({"t1_trial_date": date(2026, 2, 10), "t1_sample_date": date(2026, 2, 1)})
    with pytest.raises(ProjectError, match="預計量產日.*不能早於詢價日"):  # 中間沒填也會比
        check_date_order({"inquiry_date": date(2026, 3, 1), "mp_date": date(2026, 1, 1)})


@pytest.mark.parametrize("kw,msg", [
    ({"name": "  "}, "專案名稱"),
    ({"name": "x" * 201}, "專案名稱最多"),
    ({"inquiry_date": None}, "詢價日"),
    ({"customer_id": None}, "請選擇客戶"),
    ({"customer_id": 9999}, "請選擇客戶"),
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
    with pytest.raises(ProjectError, match="不屬於這個客戶"):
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
    with pytest.raises(ProjectError, match="客戶 Alpha 已停用"):
        create_project(db, _input(base, contact_id=None), today=TODAY)


def test_existing_project_keeps_deactivated_links(db, base):
    """客戶、聯繫人、PM 後來停用了，修改專案其他欄位時不會被擋。"""
    from app.projects import update_project
    p = create_project(db, _input(base), today=TODAY)
    base["customer"].is_active = base["contact"].is_active = base["pm"].is_active = False
    db.flush()
    update_project(db, p, _input(base, name="改名"))
    assert p.name == "改名"


# ---------- 查詢 ----------

def test_list_filters_and_search(db, base):
    a = create_project(db, _input(base, name="上蓋", part_numbers="DEMO-1001"), today=TODAY)
    b = create_project(db, _input(base, name="下蓋", part_numbers="DEMO-2001", molding="double", material_2="TPE"), today=TODAY)
    b.stage = "T1"
    db.flush()
    assert [p.id for p in list_projects(db)] == [b.id, a.id]  # 新的在前
    assert [p.id for p in list_projects(db, q="2001")] == [b.id]  # 搜料號
    assert [p.id for p in list_projects(db, q="p2026-001")] == [a.id]
    assert [p.id for p in list_projects(db, stage="T1")] == [b.id]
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
    assert p.code == "P2026-001" and p.molding == "double" and p.part_number_list == ["DEMO-1001", "DEMO-1002"]
    assert p.t1_trial_date == date(2027, 1, 15)
    log = db.query(AuditLog).filter_by(action=audit.PROJECT_CREATE).one()
    assert log.target_type == "project" and log.after["code"] == "P2026-001"
    assert log.after["t1_trial_date"] == "2027-01-15"


def test_create_error_keeps_values(pm_client, db, base):
    r = pm_client.post("/projects", data=_form(base, t1_sample_date="2027-01-01"))  # 早於 T1 試模
    assert r.status_code == 400 and "不能早於" in r.text
    assert "手機殼上蓋" in r.text and "DEMO-1002" in r.text and 'value="2027-01-01"' in r.text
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
    assert r.status_code == 400 and "不屬於這個客戶" in r.text


def test_list_page(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    html = pm_client.get("/projects").text
    assert "P2026-001" in html and "手機殼上蓋" in html and "Alpha" in html and "雙料" in html
    assert "T1 試模日 01/15" in html  # 下一個日期
    assert ">查看<" in html and ">修改<" in html and 'href="/projects/new"' in html


def test_detail_page_shows_contact_for_samples(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    p = db.query(Project).one()
    html = pm_client.get(f"/projects/{p.id}").text
    assert "王小明" in html and "台中市測試路 1 號" in html and "02-0000-0001" in html
    assert "DEMO-1001" in html and "DEMO-1002" in html and "2027-01-15" in html and "下一個" in html


def test_update_audits_changes_only(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    p = db.query(Project).one()
    r = pm_client.post(f"/projects/{p.id}", data=_form(base, mp_date="2027-04-01"), follow_redirects=False)
    assert r.status_code == 303
    log = db.query(AuditLog).filter_by(action=audit.PROJECT_UPDATE).one()
    assert log.before == {"mp_date": None} and log.after == {"mp_date": "2027-04-01"}


def test_update_cannot_change_code_or_stage(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    p = db.query(Project).one()
    pm_client.post(f"/projects/{p.id}", data=_form(base, code="HACK", stage="MP", status="closed"))
    db.refresh(p)
    assert p.code == "P2026-001" and p.stage == "RFQ" and p.status == "active"


def test_update_error_rolls_back(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    p = db.query(Project).one()
    r = pm_client.post(f"/projects/{p.id}", data=_form(base, name=""))
    assert r.status_code == 400
    db.refresh(p)
    assert p.name == "手機殼上蓋"


def test_unknown_project_404(pm_client):
    assert pm_client.get("/projects/9999", headers=HTML).status_code == 404
    assert pm_client.get("/projects/9999/edit", headers=HTML).status_code == 404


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
    assert "P2026-001" in html and ">查看<" in html and ">修改<" not in html and "新增專案" not in html
    detail = app_client.get(f"/projects/{p.id}")
    assert detail.status_code == 200 and "王小明" in detail.text and f'/projects/{p.id}/edit' not in detail.text

    assert app_client.get("/projects/new", headers=HTML).status_code == 403
    assert app_client.get(f"/projects/{p.id}/edit", headers=HTML).status_code == 403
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


# ---------- 材料（單料一格、雙料兩格）----------

def test_single_molding_ignores_material_2(db, base):
    p = create_project(db, _input(base, molding="single", material_1=" PC ", material_2="ABS"), today=TODAY)
    assert p.material_1 == "PC" and p.material_2 is None


def test_double_molding_keeps_both_materials(db, base):
    p = create_project(db, _input(base, molding="double", material_1="PC", material_2="TPE"), today=TODAY)
    assert (p.material_1, p.material_2) == ("PC", "TPE")


def test_switch_to_single_clears_material_2(db, base):
    from app.projects import update_project
    p = create_project(db, _input(base, molding="double", material_1="PC", material_2="TPE"), today=TODAY)
    update_project(db, p, _input(base, molding="single", material_1="PC", material_2="TPE"))
    assert p.material_2 is None


def test_material_too_long(db, base):
    with pytest.raises(ProjectError, match="材料 1最多 100"):
        create_project(db, _input(base, material_1="X" * 101), today=TODAY)


def test_materials_on_pages(pm_client, db, base):
    pm_client.post("/projects", data=_form(base, molding="double", material_1="PC", material_2="TPE"))
    p = db.query(Project).one()
    assert "PC" in pm_client.get(f"/projects/{p.id}").text and "TPE" in pm_client.get(f"/projects/{p.id}").text
    form = pm_client.get(f"/projects/{p.id}/edit").text
    assert 'id="material_2_box"' in form and 'value="TPE"' in form
    log = db.query(AuditLog).filter_by(action=audit.PROJECT_CREATE).one()
    assert log.after["material_2"] == "TPE"


@pytest.mark.parametrize("kw,msg", [
    ({"material_1": "  "}, "請填材料 1"),
    ({"molding": "double", "material_2": ""}, "雙料要填材料 2"),
])
def test_materials_required(db, base, kw, msg):
    with pytest.raises(ProjectError, match=msg):
        create_project(db, _input(base, **kw), today=TODAY)


def test_material_required_on_page(pm_client, db, base):
    r = pm_client.post("/projects", data=_form(base, material_2=""))
    assert r.status_code == 400 and "雙料要填材料 2" in r.text
    assert db.query(Project).count() == 0

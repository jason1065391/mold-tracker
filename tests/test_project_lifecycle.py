"""1c-4：階段依實際日期自動判斷、實際日期檢查、結案、重新開啟的測試。只用假資料。"""

from datetime import date, datetime, timezone

import pytest

from app import audit
from app.models import AuditLog, Role, Stage
from app.projects import (
    ProjectError, close_project, create_project, derive_stage, list_projects, next_milestone,
    reopen_project, update_project,
)
from tests.test_projects import HTML, TODAY, _form, _input, _login_as, base, pm_client  # noqa: F401（fixture）


def _now():
    return datetime(2026, 12, 26, 3, 0, tzinfo=timezone.utc)


@pytest.fixture
def proj(db, base):
    p = create_project(db, _input(base, t1_trial_date=date(2026, 12, 20), t1_sample_date=date(2026, 12, 22),
                                  mp_date=date(2027, 3, 1)), today=TODAY)
    db.commit()
    return p


def _save(db, base, p, **actuals):
    """用「一次存全部」的方式只改實際日期（其他欄位照舊）。"""
    update_project(db, p, _input(base, t1_trial_date=p.t1_trial_date, t1_sample_date=p.t1_sample_date,
                                 mp_date=p.mp_date, actuals=actuals), today=TODAY)


# ---------- 階段自動判斷 ----------

def test_new_project_is_req(proj):
    assert proj.stage == "REQ"


@pytest.mark.parametrize("actuals,stage", [
    ({}, "REQ"),
    ({"quote_actual": date(2026, 12, 2), "drawing_actual": date(2026, 12, 3)}, "REQ"),  # 報價、圖面還在需求確認
    ({"drawing_actual": date(2026, 12, 3), "dfm_actual": date(2026, 12, 5)}, "DESIGN"),
    ({"dfm_actual": date(2026, 12, 5), "dfm_confirm_actual": date(2026, 12, 6)}, "DESIGN"),
    ({"tooling_actual": date(2026, 12, 10)}, "TOOLING"),  # 可以跳過前面的
    ({"t1_trial_actual": date(2026, 12, 20)}, "TRIAL"),
    ({"t1_sample_actual": date(2026, 12, 21), "fai_confirm_actual": date(2026, 12, 22)}, "TRIAL"),  # FAI 確認還是試模
    ({"t2_trial_actual": date(2026, 12, 24)}, "REWORK"),  # T2 以後都是修模
    ({"t2_sample_actual": date(2026, 12, 24), "fai2_confirm_actual": date(2026, 12, 25)}, "REWORK"),  # T2 FAI 確認還是修模
    ({"approval_actual": date(2026, 12, 25)}, "MP"),  # 承認樣品簽核就算量產階段
    ({"mp_actual": date(2026, 12, 25)}, "MP"),  # 不試模直接量產
])
def test_stage_follows_last_actual(db, base, proj, actuals, stage):
    _save(db, base, proj, **actuals)
    assert proj.stage == stage == derive_stage(proj)


def test_clearing_actual_moves_stage_back(db, base, proj):
    """實際日期填錯時清掉，階段就跟著回去（取代原本的「更正」）。"""
    _save(db, base, proj, t1_trial_actual=date(2026, 12, 20))
    assert proj.stage == "TRIAL"
    _save(db, base, proj)
    assert proj.stage == "REQ"


def test_stages_are_the_six_steps():
    """階段＝使用者提供的模具開發 6 步驟，順序就是流程。"""
    assert [s.label for s in Stage] == ["需求確認", "模具設計", "開模加工", "試模", "修模", "量產"]


def test_new_dates_in_order():
    """圖面提供在報價後、DFM 前；三個聯繫人確認日期各在送出之後。"""
    from app.models import PROJECT_DATE_FIELDS
    order = [f for f, _ in PROJECT_DATE_FIELDS]
    assert order.index("quote_date") < order.index("drawing_date") < order.index("dfm_date")
    assert order.index("dfm_date") < order.index("dfm_confirm_date") < order.index("tooling_date")
    assert order.index("t1_sample_date") < order.index("fai_confirm_date") < order.index("t2_trial_date")
    assert order.index("t2_sample_date") < order.index("fai2_confirm_date") < order.index("approval_date")
    assert order.index("approval_date") < order.index("mp_date")


# ---------- 實際日期 ----------

def test_actual_cannot_be_future(db, base, proj):
    with pytest.raises(ProjectError, match="不能是未來"):
        _save(db, base, proj, t1_trial_actual=date(2026, 12, 27))


def test_actual_today_is_ok(db, base, proj):
    _save(db, base, proj, t1_trial_actual=TODAY)
    assert proj.t1_trial_actual == TODAY


def test_actual_order(db, base, proj):
    with pytest.raises(ProjectError, match="實際T1 樣品寄送日.*不能早於實際T1 試模日"):
        _save(db, base, proj, t1_trial_actual=date(2026, 12, 20), t1_sample_actual=date(2026, 12, 19))


def test_error_changes_nothing(db, base, proj):
    """有一個錯，整筆都不存（不會只存一半）。"""
    with pytest.raises(ProjectError):
        update_project(db, proj, _input(base, name="改了名字", actuals={"mp_actual": date(2027, 1, 1)}), today=TODAY)
    assert proj.name == "手機殼上蓋" and proj.mp_actual is None


def test_milestone_skips_done_items(db, base, proj):
    proj.t2_trial_date = date(2027, 1, 10)
    assert next_milestone(proj, TODAY) == ("T2 試模日", date(2027, 1, 10))
    update_project(db, proj, _input(base, t1_trial_date=proj.t1_trial_date, t1_sample_date=proj.t1_sample_date,
                                    t2_trial_date=date(2027, 1, 10), mp_date=proj.mp_date,
                                    actuals={"t2_trial_actual": TODAY}), today=TODAY)
    assert next_milestone(proj, TODAY) == ("量產日", date(2027, 3, 1))


# ---------- 結案、重新開啟 ----------

def test_close_blocks_changes(db, base, proj):
    close_project(proj, reason=" 客戶取消 ", now=_now())
    assert proj.is_closed and proj.closed_reason == "客戶取消" and proj.closed_at is not None
    assert next_milestone(proj, TODAY) is None
    with pytest.raises(ProjectError, match="已結案"):
        update_project(db, proj, _input(base), today=TODAY)
    with pytest.raises(ProjectError, match="已結案"):
        close_project(proj, reason="", now=_now())


def test_close_reason_too_long(proj):
    with pytest.raises(ProjectError, match="原因最多"):
        close_project(proj, reason="x" * 201, now=_now())


def test_reopen(proj):
    with pytest.raises(ProjectError, match="沒有結案"):
        reopen_project(proj)
    close_project(proj, reason="", now=_now())
    assert proj.closed_reason is None
    reopen_project(proj)
    assert not proj.is_closed and proj.closed_at is None


def test_list_hides_closed_by_default(db, base, proj):
    other = create_project(db, _input(base, name="下蓋"), today=TODAY)
    close_project(other, reason="", now=_now())
    db.flush()
    assert [p.name for p in list_projects(db)] == ["手機殼上蓋"]
    assert len(list_projects(db, include_closed=True)) == 2


# ---------- 頁面 ----------

def test_page_save_actual_changes_stage_and_audits(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    from app.models import Project
    p = db.query(Project).one()
    html = pm_client.get(f"/projects/{p.id}").text
    assert 'name="t1_trial_actual"' in html and 'name="inquiry_actual"' not in html
    assert f'max="{TODAY.isoformat()}"' in html and 'name="stage"' not in html  # 沒有「改階段」
    r = pm_client.post(f"/projects/{p.id}", data=_form(base, tooling_actual="2026-12-10"), follow_redirects=False)
    assert r.status_code == 303
    db.refresh(p)
    assert p.stage == "TOOLING"
    log = db.query(AuditLog).filter_by(action=audit.PROJECT_UPDATE).one()
    assert log.before == {"stage": "REQ", "tooling_actual": None}
    assert log.after == {"stage": "TOOLING", "tooling_actual": "2026-12-10"}


def test_page_actual_errors_keep_values(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    from app.models import Project
    p = db.query(Project).one()
    r = pm_client.post(f"/projects/{p.id}", data=_form(base, name="新名字", mp_actual="2027-01-01"))
    assert r.status_code == 400 and "不能是未來" in r.text
    assert 'value="2027-01-01"' in r.text and 'value="新名字"' in r.text
    r = pm_client.post(f"/projects/{p.id}", data=_form(base, t1_trial_actual="abc"))
    assert r.status_code == 400 and "實際T1 試模日格式不正確" in r.text
    db.refresh(p)
    assert p.mp_actual is None and p.name == "手機殼上蓋"


def test_no_diff_column(pm_client, db, base):
    """使用者決定：不顯示差幾天、逾期。"""
    pm_client.post("/projects", data=_form(base, t1_trial_date="2026-12-20", t1_sample_date="2026-12-21"))
    from app.models import Project
    p = db.query(Project).one()
    html = pm_client.get(f"/projects/{p.id}").text
    assert "差幾天" not in html and "逾期" not in html and "晚 " not in html


def test_close_and_reopen_pages(pm_client, db, base):
    pm_client.post("/projects", data=_form(base))
    from app.models import Project
    p = db.query(Project).one()
    r = pm_client.post(f"/projects/{p.id}/close", data={"reason": "量產移交"}, follow_redirects=False)
    assert r.status_code == 303
    html = pm_client.get(f"/projects/{p.id}").text
    assert "已結案" in html and "量產移交" in html and "重新開啟專案" in html
    assert 'id="project_form"' not in html
    r = pm_client.post(f"/projects/{p.id}", data=_form(base, name="偷改"))
    assert r.status_code == 400 and "已結案" in r.text
    assert "手機殼上蓋" not in pm_client.get("/projects").text
    assert "手機殼上蓋" in pm_client.get("/projects?closed=1").text
    r = pm_client.post(f"/projects/{p.id}/reopen", follow_redirects=False)
    assert r.status_code == 303
    db.refresh(p)
    assert p.name == "手機殼上蓋" and not p.is_closed
    log = db.query(AuditLog).filter_by(action=audit.PROJECT_CLOSE).one()
    assert log.after == {"status": "closed", "reason": "量產移交"}
    assert db.query(AuditLog).filter_by(action=audit.PROJECT_REOPEN).count() == 1


@pytest.mark.parametrize("role", [Role.ENGINEER, Role.BOSS])
def test_viewers_cannot_change(app_client, db, proj, role):
    _login_as(app_client, db, role)
    html = app_client.get(f"/projects/{proj.id}").text
    assert 'id="project_form"' not in html and "/close" not in html and 'name="t1_trial_actual"' not in html
    for path in (f"/projects/{proj.id}", f"/projects/{proj.id}/close", f"/projects/{proj.id}/reopen"):
        assert app_client.post(path, data={"mp_actual": "2026-12-25"}, headers=HTML).status_code == 403
    db.refresh(proj)
    assert proj.stage == "REQ" and not proj.is_closed

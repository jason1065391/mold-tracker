"""1c-4 第二段：首頁各階段專案數、mold_projects_by_stage 指標的測試。只用假資料。"""

import re
from datetime import datetime, timezone

from app.models import Role
from app.projects import close_project, count_by_stage, create_project
from tests.test_projects import TODAY, _input, _login_as, base  # noqa: F401（fixture）


def _make(db, base, stage="REQ", closed=False):
    # 階段是依實際日期自動判斷的；測試只需要某個階段的專案，直接設定欄位就好
    p = create_project(db, _input(base), today=TODAY)
    if stage != "REQ":
        p.stage = stage
    if closed:
        close_project(p, reason="", now=datetime(2026, 12, 26, tzinfo=timezone.utc))
    db.commit()
    return p


def _metric(body: str, stage: str) -> float:
    m = re.search(rf'^mold_projects_by_stage{{stage="{stage}"}} (\S+)$', body, re.M)
    assert m, f"找不到 stage={stage}"
    return float(m.group(1))


def test_count_by_stage_ignores_closed_and_lists_all(db, base):
    _make(db, base)
    _make(db, base, "TRIAL")
    _make(db, base, "TRIAL")
    _make(db, base, "TRIAL", closed=True)
    counts = count_by_stage(db)
    assert counts["REQ"] == 1 and counts["TRIAL"] == 2 and counts["MP"] == 0
    assert set(counts) == {"REQ", "DESIGN", "TOOLING", "TRIAL", "REWORK", "MP"}


def test_home_shows_counts_with_links(app_client, db, base):
    _make(db, base, "REWORK")
    _make(db, base, "REWORK")
    _make(db, base, "MP", closed=True)
    _login_as(app_client, db, Role.ENGINEER)  # 所有登入的人都看得到
    html = app_client.get("/").text
    assert "進行中的專案：2 個" in html
    assert 'href="/projects?stage=REWORK"' in html and "需求確認" in html and "修模" in html
    block = html.split('href="/projects?stage=REWORK"')[1].split("</a>")[0]
    assert ">2</div>" in block


def test_metric_from_database(app_client, db, base):
    _make(db, base, "TRIAL")
    _make(db, base, "REWORK")
    _make(db, base, "REWORK", closed=True)
    body = app_client.get("/metrics").text
    assert _metric(body, "TRIAL") == 1 and _metric(body, "REWORK") == 1 and _metric(body, "MP") == 0
    assert "mold_business_metrics_up 1.0" in body
    # 改階段後，下一次抓就變了（不是程式裡記的數字）
    p = _make(db, base)
    p.stage = "TRIAL"
    db.commit()
    assert _metric(app_client.get("/metrics").text, "TRIAL") == 2


def test_metric_down_when_db_broken(client):
    """client 的資料庫沒有建表 → 查詢失敗：業務指標回報 0，但 /metrics 和其他指標照常。"""
    r = client.get("/metrics")
    assert r.status_code == 200
    assert "mold_business_metrics_up 0.0" in r.text
    assert 'mold_projects_by_stage{' not in r.text
    assert "mold_http_requests_total" in r.text


def test_metric_labels_are_only_stages(app_client, db, base):
    """標籤只有 stage，而且只有 6 種（不會因為專案變多而變多：避免高基數）。"""
    for _ in range(5):
        _make(db, base)
    lines = [l for l in app_client.get("/metrics").text.splitlines() if l.startswith("mold_projects_by_stage{")]
    assert len(lines) == 6
    assert all(re.fullmatch(r'mold_projects_by_stage\{stage="[A-Z0-9]+"\} \S+', l) for l in lines)

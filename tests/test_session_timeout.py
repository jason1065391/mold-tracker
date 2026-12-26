"""閒置逾時（預設 60 分鐘）與最長登入時間（預設 12 小時）的測試。

用假的時間（monkeypatch auth._now）模擬「過了 N 分鐘」，不用真的等。
"""

import pytest

from app import auth
from app.config import Settings
from app.models import AuditLog, Role
from app.users import create_user

MIN = 60
HOUR = 3600


class FakeClock:
    def __init__(self, start=1_800_000_000):
        self.t = start

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


@pytest.fixture
def clock(monkeypatch):
    c = FakeClock()
    monkeypatch.setattr(auth, "_now", c)
    return c


@pytest.fixture
def logged_in(app_client, db, clock):
    user = create_user(db, email="pm@example.com", name="王小明", password="pass-1234", role=Role.PM)
    db.commit()
    r = app_client.post("/login", data={"email": "pm@example.com", "password": "pass-1234"},
                        follow_redirects=False)
    assert r.status_code == 303
    app_client.user = user
    return app_client


def _home(client):
    return client.get("/", follow_redirects=False)


def test_defaults():
    s = Settings(_env_file=None, database_url="sqlite://")
    assert s.session_idle_minutes == 60
    assert s.session_absolute_hours == 12


def test_active_within_idle_limit(logged_in, clock):
    clock.advance(59 * MIN)
    assert _home(logged_in).status_code == 200


def test_idle_timeout_logs_out(logged_in, clock, db):
    clock.advance(61 * MIN)
    r = _home(logged_in)
    assert r.status_code == 303
    assert r.headers["location"] == "/login?next=/"  # 重新登入後回到原本的頁面

    page = logged_in.get(r.headers["location"])
    assert "閒置過久" in page.text
    # 訊息只顯示一次
    assert "閒置過久" not in logged_in.get("/login").text

    [log] = db.query(AuditLog).filter_by(action="session.timeout").all()
    assert log.actor_id == logged_in.user.id
    assert log.after == {"reason": "idle"}


def test_activity_keeps_session_alive(logged_in, clock):
    # 每 50 分鐘操作一次，持續 5 小時都不會被登出（閒置時間會被重新計算）
    for _ in range(6):
        clock.advance(50 * MIN)
        assert _home(logged_in).status_code == 200


def test_absolute_timeout_even_when_active(logged_in, clock, db):
    # 一直有在用，超過 12 小時還是要重新登入
    for _ in range(14):
        clock.advance(55 * MIN)
        r = _home(logged_in)
        if r.status_code != 200:
            break
    assert r.status_code == 303
    assert "登入時間已超過上限" in logged_in.get("/login").text
    assert db.query(AuditLog).filter_by(action="session.timeout").one().after == {"reason": "absolute"}


def test_login_again_after_timeout(logged_in, clock):
    clock.advance(2 * HOUR)
    assert _home(logged_in).status_code == 303
    logged_in.post("/login", data={"email": "pm@example.com", "password": "pass-1234"})
    assert _home(logged_in).status_code == 200


def test_timeout_is_configurable(app_client, db, clock, monkeypatch):
    # 環境變數改成 15 分鐘就照 15 分鐘
    monkeypatch.setattr(app_client.app.state.settings, "session_idle_minutes", 15)
    create_user(db, email="pm@example.com", name="A", password="pass-1234", role=Role.PM)
    db.commit()
    app_client.post("/login", data={"email": "pm@example.com", "password": "pass-1234"})
    clock.advance(16 * MIN)
    assert _home(app_client).status_code == 303


def test_cookie_expiry_matches_absolute_limit(app_client, db, clock):
    create_user(db, email="pm@example.com", name="A", password="pass-1234", role=Role.PM)
    db.commit()
    r = app_client.post("/login", data={"email": "pm@example.com", "password": "pass-1234"},
                        follow_redirects=False)
    assert f"Max-Age={12 * HOUR}" in r.headers["set-cookie"]

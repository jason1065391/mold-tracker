"""維運端點的測試：/healthz、/readyz、/metrics、request id。"""

from fastapi.testclient import TestClient

from app import __version__
from app.config import Settings
from app.main import create_app
from tests.conftest import TEST_SECRET


def test_healthz(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": __version__}


def test_readyz_ok_when_db_up(client):
    r = client.get("/readyz")
    assert r.status_code == 200
    assert r.json()["database"] == "up"


def test_readyz_503_and_healthz_200_when_db_down():
    # 指向一個不存在的資料夾 → 資料庫一定連不上
    s = Settings(_env_file=None, database_url="sqlite:////nonexistent/dir/x.db", log_level="ERROR",
                 secret_key=TEST_SECRET)
    with TestClient(create_app(s)) as c:
        r = c.get("/readyz")
        assert r.status_code == 503
        assert r.json()["database"] == "down"
        # 資料庫掛了，程式本身還活著 → /healthz 仍是 200，K8s 不會一直重啟它
        assert c.get("/healthz").status_code == 200


def test_metrics_counts_requests_with_route_template(client):
    client.get("/healthz")
    body = client.get("/metrics").text
    assert 'mold_http_requests_total{method="GET",path="/healthz",status="200"}' in body
    assert f'mold_app_info{{version="{__version__}"}} 1.0' in body


def test_unknown_path_uses_fixed_label(client):
    # 亂打的網址不能各自變成一條時間序列（高基數問題）
    client.get("/no-such-page-12345")
    body = client.get("/metrics").text
    assert 'path="unmatched",status="404"' in body
    assert "no-such-page-12345" not in body


def test_request_id_generated(client):
    rid = client.get("/healthz").headers["X-Request-ID"]
    assert len(rid) == 32


def test_request_id_passed_through(client):
    r = client.get("/healthz", headers={"X-Request-ID": "abc-123"})
    assert r.headers["X-Request-ID"] == "abc-123"


def test_bad_request_id_replaced(client):
    # 含空白、換行等字元的不接受，避免被塞奇怪的東西進 log
    r = client.get("/healthz", headers={"X-Request-ID": "bad id; drop"})
    assert r.headers["X-Request-ID"] != "bad id; drop"


def test_docs_uses_its_own_path_label(settings):
    # /docs 是 Starlette 一般路由，以前會被記成 unmatched
    # 說明頁預設關掉（S-19），這裡開起來測
    with TestClient(create_app(settings.model_copy(update={"enable_docs": True}))) as c:
        c.get("/docs")
        body = c.get("/metrics").text
    assert 'path="/docs",status="200"' in body

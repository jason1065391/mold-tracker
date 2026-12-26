"""程式進入點。

啟動：uv run uvicorn app.main:create_app --factory --reload --no-access-log

用「工廠函式」create_app() 而不是全域的 app：
測試時可以傳入不同設定（例如換成 SQLite），每個測試拿到乾淨的系統。

資料表不在這裡建，一律用 Alembic（uv run alembic upgrade head）。
原因：程式啟動時自動改資料表，多個副本同時啟動會互相打架。
"""

import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from app import __version__
from app.config import Settings
from app.db import init_engine
from app.logging_setup import request_id_var, setup_logging
from app.metrics import HTTP_LATENCY, HTTP_REQUESTS
from app.routers import ops

logger = logging.getLogger("app.access")

# 這些路徑每幾秒就被 K8s / Prometheus 呼叫一次，記成 DEBUG 避免洗版
QUIET_PATHS = {"/healthz", "/readyz", "/metrics"}
# 外部傳進來的 request id 只接受安全的字元和長度，避免被塞奇怪的東西進 log
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _route_path(request: Request) -> str:
    """取路由樣板（/tasks/{task_id}）而不是實際網址（/tasks/42）。

    為什麼：Prometheus 每種標籤值都是一條獨立的時間序列，
    放實際網址的話 id 越多序列越多，會把 Prometheus 撐爆（高基數問題）。

    路由比對完成後，FastAPI 會把對到的路由放在 scope["route"]，
    所以這個函式要在 call_next() 之後呼叫；沒對到任何路由（404）就回 "unmatched"。
    """
    route = request.scope.get("route")
    return getattr(route, "path", None) or "unmatched"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    setup_logging(settings.log_level)
    init_engine(settings.sqlalchemy_url())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logging.getLogger("app").info("app started version=%s", __version__)
        yield
        logging.getLogger("app").info("app stopped")

    app = FastAPI(title="模具開發進度追蹤", version=__version__, lifespan=lifespan)
    app.state.settings = settings

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        # 1. request id：沿用上游（例如 Nginx / Ingress）給的，沒有就自己產生
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(rid)

        start = time.perf_counter()
        status = 500  # 沒拿到回應（程式丟例外）就算 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = rid
            return response
        finally:
            elapsed = time.perf_counter() - start
            path = _route_path(request)
            # 2. 指標
            HTTP_LATENCY.labels(request.method, path).observe(elapsed)
            HTTP_REQUESTS.labels(request.method, path, str(status)).inc()
            # 3. 存取 log（自己記，才會帶 request id；uvicorn 的請用 --no-access-log 關掉）
            level = logging.DEBUG if request.url.path in QUIET_PATHS else logging.INFO
            logger.log(level, "%s %s status=%d duration_ms=%.1f",
                       request.method, request.url.path, status, elapsed * 1000)
            request_id_var.reset(token)

    app.include_router(ops.router)
    return app

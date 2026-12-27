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
from urllib.parse import quote
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.routing import Match

from app import __version__
from app.config import Settings
from app.db import init_engine
from app.logging_setup import request_id_var, setup_logging
from app.metrics import HTTP_LATENCY, HTTP_REQUESTS
from app.auth import LoginRequired, PermissionDenied
from app.csrf import CsrfFailed, verify_csrf
from app.routers import admin_audit, admin_users, auth, customers, ops, pages, projects
from app.templating import templates

logger = logging.getLogger("app.access")

# 這些路徑每幾秒就被 K8s / Prometheus 呼叫一次，記成 DEBUG 避免洗版
QUIET_PATHS = {"/healthz", "/readyz", "/metrics"}

# 安全標頭（資安紀錄 S-18）
SECURITY_HEADERS = {
    # 不准別的網站把我們放進 iframe：擋「透明 iframe 騙你點結案」這種點擊劫持
    # 兩個都寫：X-Frame-Options 給舊瀏覽器，frame-ancestors 是新標準
    "X-Frame-Options": "DENY",
    # 只設 frame-ancestors：頁面裡有自己寫的小段 <script>，限制 script 來源要另外改寫，之後再做
    "Content-Security-Policy": "frame-ancestors 'none'",
    # 瀏覽器不要自己猜檔案類型（避免把文字當成程式執行）
    "X-Content-Type-Options": "nosniff",
    # 連到別的網站時，不帶我們的網址（網址裡可能有專案編號、搜尋字）
    "Referrer-Policy": "same-origin",
}
# 外部傳進來的 request id 只接受安全的字元和長度，避免被塞奇怪的東西進 log
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _route_path(request: Request) -> str:
    """取路由樣板（/tasks/{task_id}）而不是實際網址（/tasks/42）。

    為什麼：Prometheus 每種標籤值都是一條獨立的時間序列，
    放實際網址的話 id 越多序列越多，會把 Prometheus 撐爆（高基數問題）。

    路由比對完成後，FastAPI 會把對到的路由放在 scope["route"]，
    所以這個函式要在 call_next() 之後呼叫；沒對到任何路由（404）就回 "unmatched"。

    例外：/docs、/openapi.json 是 Starlette 的一般路由，不會寫入 scope["route"]，
    所以再逐一比對最外層的路由補上（只比對最外層，不會碰到 _IncludedRouter 的問題）。
    """
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if path:
        return path
    for r in request.app.router.routes:
        match, _ = r.matches(request.scope)
        if match == Match.FULL and getattr(r, "path", None):
            return r.path
    return "unmatched"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    key = settings.secret_key.get_secret_value() if settings.secret_key else ""
    if len(key) < 32 or key.startswith("change-me"):
        # 沒有密鑰、太短、或還是範本的值，都無法安全地簽章 cookie。
        # 寧可啟動失敗，也不要用弱密鑰上線
        raise RuntimeError("請設定 SECRET_KEY（至少 32 字元），產生方式見 .env.example")
    setup_logging(settings.log_level)
    init_engine(settings.sqlalchemy_url())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logging.getLogger("app").info("app started version=%s", __version__)
        yield
        logging.getLogger("app").info("app stopped")

    # dependencies：全站每個路由都先檢查 CSRF（GET 會直接放行）
    # 說明頁預設關掉（S-19）：網址設成 None，FastAPI 就不會建這三個頁面，打開會是 404
    docs = settings.enable_docs
    app = FastAPI(
        title="模具開發進度追蹤", version=__version__, lifespan=lifespan,
        dependencies=[Depends(verify_csrf)],
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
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
            # 安全標頭（S-18），每個回應都帶（≈ Laravel 在 middleware 加 header）
            for name, value in SECURITY_HEADERS.items():
                response.headers.setdefault(name, value)
            if response.headers.get("content-type", "").startswith("text/html"):
                # 網頁一律不讓瀏覽器存：登出後按「上一頁」才不會看到舊畫面
                # （公用電腦上，下一個人按上一頁就能看到前一個人的資料）
                response.headers["Cache-Control"] = "no-store"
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

    # session：存在加密簽章的 cookie 裡（≈ Laravel 的 cookie session driver）
    # 中介層順序：後加的在外層，所以 session 包在 request_context 外面，
    # 路由裡一定拿得到 request.session
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key.get_secret_value(),
        session_cookie="mold_session",
        # cookie 本身的有效期＝最長登入時間；閒置／最長時間的檢查在 auth.get_current_user（伺服器端）
        max_age=settings.session_absolute_hours * 60 * 60,
        same_site="lax",  # 別的網站發出的 POST 不會帶這個 cookie（擋掉大部分 CSRF）
        https_only=settings.session_https_only,
    )

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, exc: LoginRequired):
        # 沒登入 → 導向登入頁，登入後再回到原本要去的頁面
        return RedirectResponse(f"/login?next={quote(exc.next_path)}", status_code=303)

    def _not_found(request: Request):
        """「找不到」的回應。打錯網址、和隱藏頁面被沒權限的人打開，都用這一個，
        兩者看起來完全一樣，才不會洩漏「這個網址其實存在」。"""
        if "text/html" in request.headers.get("accept", ""):
            return templates.TemplateResponse(request, "not_found.html", {}, status_code=404)
        return JSONResponse({"detail": "Not Found"}, status_code=404)  # API／curl 維持 JSON

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404:
            return _not_found(request)
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(CsrfFailed)
    async def _csrf_failed(request: Request, exc: CsrfFailed):
        # ≈ Laravel 的 419 Page Expired。這裡用 403，419 不是標準的 HTTP 狀態碼
        return templates.TemplateResponse(request, "csrf_failed.html", {}, status_code=403)

    @app.exception_handler(PermissionDenied)
    async def _permission_denied(request: Request, exc: PermissionDenied):
        # 安全 log 在 require_permission 裡已經記了
        if exc.hide:
            return _not_found(request)  # 管理類頁面：假裝不存在
        return templates.TemplateResponse(
            request, "forbidden.html", {"current_user": exc.user}, status_code=403
        )

    app.include_router(ops.router)
    app.include_router(auth.router)
    app.include_router(pages.router)
    app.include_router(admin_users.router)
    app.include_router(admin_audit.router)
    app.include_router(customers.router)
    app.include_router(projects.router)
    return app

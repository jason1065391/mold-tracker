"""維運用端點：給 K8s 探針和 Prometheus 用，不需要登入。

/healthz：程式活著嗎？（liveness）  → 失敗時 K8s 會重啟容器
/readyz ：能接流量嗎？（readiness）→ 失敗時 K8s 先不把流量導過來，但不重啟

為什麼分兩個：資料庫掛掉時，重啟網站也沒用。
如果 /healthz 也檢查資料庫，K8s 會一直重啟網站，反而把問題放大。
"""

import logging

from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from app import __version__
from app.db import SessionLocal

logger = logging.getLogger(__name__)
router = APIRouter(tags=["ops"])


@router.get("/healthz")
def healthz():
    return {"status": "ok", "version": __version__}


@router.get("/readyz")
def readyz(response: Response):
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 —— 任何資料庫錯誤都算「還沒準備好」
        logger.warning("readiness check failed: %s", exc.__class__.__name__)
        response.status_code = 503
        return {"status": "unavailable", "database": "down"}
    return {"status": "ok", "database": "up"}


@router.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

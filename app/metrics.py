"""Prometheus 指標（1a 先放系統層級的，業務指標之後的步驟再加）。

指標名稱都加 mold_ 前綴，在 Grafana 裡很好找。
"""

import logging

from prometheus_client import REGISTRY, Counter, Gauge, Histogram
from prometheus_client.core import GaugeMetricFamily

from app import __version__

# RED 方法：Rate（請求數）、Errors（status 5xx）、Duration（延遲）
HTTP_REQUESTS = Counter(
    "mold_http_requests_total",
    "HTTP 請求數",
    ["method", "path", "status"],
)

HTTP_LATENCY = Histogram(
    "mold_http_request_duration_seconds",
    "HTTP 請求處理時間（秒）",
    ["method", "path"],
)

# 版本資訊：值永遠是 1，重點在 version 標籤。
# 在 Grafana 可以看到「哪個時間點換了版本」，部署後出問題時很好對照。
APP_INFO = Gauge("mold_app_info", "系統版本資訊", ["version"])
APP_INFO.labels(version=__version__).set(1)

# 登入次數（result=success／failure）。
# 第 5 步在 Grafana 做告警：失敗次數突然變多 → 可能有人在猜密碼
LOGIN_ATTEMPTS = Counter("mold_login_attempts_total", "登入次數", ["result"])
# 先把兩種標籤建出來：還沒有人登入失敗時也會顯示 0，Grafana 的 rate() 才算得出來
LOGIN_ATTEMPTS.labels(result="success")
LOGIN_ATTEMPTS.labels(result="failure")


# ---------- 業務指標（1c-4）----------

logger = logging.getLogger(__name__)


class ProjectStageCollector:
    """mold_projects_by_stage：每個階段有幾個進行中的專案。

    做法：Prometheus 每次來抓 /metrics 時才查資料庫（≈ 即時算），
    不是在程式裡加加減減，所以網站重啟、開好幾個 Pod 數字都不會錯。

    資料庫掛掉時：這個指標不出現，改成 mold_business_metrics_up 0，
    其他指標（請求數、延遲）照常，/metrics 本身不會壞。之後可以拿來練告警。
    標籤只有 stage（8 種），不會高基數。
    """

    def describe(self):
        # 註冊時 prometheus_client 會呼叫這個；有它就不會在啟動時（資料庫還沒設定好）去查資料庫
        return [
            GaugeMetricFamily("mold_projects_by_stage", "各階段進行中的專案數", labels=["stage"]),
            GaugeMetricFamily("mold_business_metrics_up", "業務指標能不能從資料庫查到（1=可以，0=查不到）"),
        ]

    def collect(self):
        # 放在這裡 import：避免 metrics → projects → models 的循環匯入
        from app.db import SessionLocal
        from app.projects import count_by_stage

        up = GaugeMetricFamily("mold_business_metrics_up", "業務指標能不能從資料庫查到（1=可以，0=查不到）")
        try:
            with SessionLocal() as db:
                counts = count_by_stage(db)
        except Exception as exc:  # noqa: BLE001 —— 查不到就回報 0，不能讓 /metrics 整個壞掉
            logger.warning("business metrics query failed: %s", exc.__class__.__name__)
            up.add_metric([], 0)
            yield up
            return
        family = GaugeMetricFamily("mold_projects_by_stage", "各階段進行中的專案數", labels=["stage"])
        for stage, n in counts.items():
            family.add_metric([stage], n)
        yield family
        up.add_metric([], 1)
        yield up


REGISTRY.register(ProjectStageCollector())

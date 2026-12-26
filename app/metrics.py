"""Prometheus 指標（1a 先放系統層級的，業務指標之後的步驟再加）。

指標名稱都加 mold_ 前綴，在 Grafana 裡很好找。
"""

from prometheus_client import Counter, Gauge, Histogram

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

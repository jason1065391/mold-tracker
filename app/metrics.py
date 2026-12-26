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

# 登入次數（result=success／failure）。
# 第 5 步在 Grafana 做告警：失敗次數突然變多 → 可能有人在猜密碼
LOGIN_ATTEMPTS = Counter("mold_login_attempts_total", "登入次數", ["result"])
# 先把兩種標籤建出來：還沒有人登入失敗時也會顯示 0，Grafana 的 rate() 才算得出來
LOGIN_ATTEMPTS.labels(result="success")
LOGIN_ATTEMPTS.labels(result="failure")

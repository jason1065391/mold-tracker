"""Log 設定。

1. 一律輸出到 stdout：容器裡不該寫 log 檔，K8s 會收集 stdout，
   之後送進 Elasticsearch / Loki 也是從這裡拿。
2. 每一行都帶 request_id：一個請求跑過的所有 log 可以串起來查，
   使用者回報問題時，只要給回應標頭裡的 X-Request-ID 就找得到。
"""

import logging
import sys
from contextvars import ContextVar

# ContextVar：每個請求各自一份，同時處理多個請求也不會互相蓋掉
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(logging.Formatter(
        "%(asctime)s level=%(levelname)s logger=%(name)s request_id=%(request_id)s msg=%(message)s"
    ))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())

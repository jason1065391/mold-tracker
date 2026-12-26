"""共用的 FastAPI 依賴。"""

from fastapi import Request

from app.config import Settings


def get_settings(request: Request) -> Settings:
    # 設定放在 app.state，測試時可以塞入不同的設定
    return request.app.state.settings


def get_today(request: Request):
    """規則 R-06：「今天」一律用台灣時區判斷（設定 APP_TIMEZONE）。

    測試時可以用 app.dependency_overrides 換成固定日期。
    """
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo(get_settings(request).app_timezone)).date()

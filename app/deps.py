"""共用的 FastAPI 依賴。"""

from fastapi import Request

from app.config import Settings


def get_settings(request: Request) -> Settings:
    # 設定放在 app.state，測試時可以塞入不同的設定
    return request.app.state.settings

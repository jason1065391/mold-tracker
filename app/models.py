"""資料表模型。

1a 還沒有資料表；1b 開始依序加入 users、audit_logs、customers、projects、tasks、notifications。
新增或修改資料表後，用下面指令產生 migration（類似 php artisan make:migration）：
    uv run alembic revision --autogenerate -m "說明"
"""

from app.db import Base  # noqa: F401

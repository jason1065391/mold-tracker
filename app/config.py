"""設定：全部從環境變數（或 .env）讀取，程式裡不寫死任何密碼。

為什麼這樣做：之後放進 Docker / K8s 時，同一個映像可以靠不同的
環境變數（K8s 的 ConfigMap / Secret）跑在開發、測試、正式環境。
"""

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # 有設定就直接用（測試換 SQLite 時用）；正式環境不設，改用下面幾個 DB_*
    database_url: str | None = None

    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "mold_tracker"
    db_user: str = "mold"
    # SecretStr：印出設定時顯示 **********，避免密碼跑進 log
    db_password: SecretStr | None = None

    # 登入用：替 session cookie 簽章的密鑰。到 K8s 跟 DB_PASSWORD 一樣放 Secret。
    # 這裡不設成必填，因為跑 alembic 不需要它；網站啟動時（create_app）才檢查
    secret_key: SecretStr | None = None
    # 正式環境（HTTPS）設成 true：cookie 只走 HTTPS，不會在明文連線被偷看
    session_https_only: bool = False
    # 登入後多久要重新登入（秒），預設 8 小時＝一個工作天
    session_max_age: int = 8 * 60 * 60

    app_timezone: str = "Asia/Taipei"
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _need_db_password(self):
        # 沒給連線字串也沒給密碼 → 直接啟動失敗，比啟動後才連不上更好查
        if not self.database_url and not self.db_password:
            raise ValueError("請設定 DB_PASSWORD（或 DATABASE_URL）")
        return self

    def sqlalchemy_url(self) -> URL | str:
        """組出 SQLAlchemy 用的連線網址。"""
        if self.database_url:
            return self.database_url
        # URL.create 會自動處理密碼裡的特殊符號，不用自己編碼
        return URL.create(
            "postgresql+psycopg",
            username=self.db_user,
            password=self.db_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )

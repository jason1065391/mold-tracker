# 專案進度紀錄

> 最後更新：2026-12-26
> 這份記錄「做到哪、每一步做了什麼、為什麼這樣設計」。
> 系統規格（版本範圍、資料表、角色、規則）見 `docs/ARCHITECTURE.md`。

---

## 1. 目前在哪一步

| 大步驟 | 狀態 |
|---|---|
| **1. 系統在本機跑起來（v1.0）** | 🔄 進行中 |
| 2. Docker：打包系統＋資料庫 | ⏳ |
| 3. K8s：用 kind 部署，故意弄壞再修 | ⏳ |
| 4. GitLab：自動部署 | ⏳ |
| 5. Prometheus＋Grafana：面板＋一個告警 | ⏳ |
| 6. PowerShell：資料夾有新檔就呼叫 API 建任務 | ⏳ |
| 7. 寫 3 篇故障紀錄 | ⏳ |
| v1.1：事件管理＋CR 審核 | ⏳（第 7 步之後） |

### 第 1 步的小步驟

| 小步驟 | 內容 | 狀態 |
|---|---|---|
| **1a** | 專案骨架、連 PostgreSQL、Alembic、`/healthz` `/readyz` `/metrics`、request id | ✅ 程式完成，13 個測試通過（SQLite）<br>⚠️ 還沒在 PostgreSQL 上實際跑過（見第 4 節） |
| 1b | 使用者、登入登出、角色權限、稽核紀錄 | ⏳ 下一步 |
| 1c | 客戶、模具專案 | ⏳ |
| 1d | 任務（優先度、卡關原因、工程師只能改自己的任務） | ⏳ |
| 1e | 鈴鐺通知、每日排程、email 逾期名單 | ⏳ |
| 1f | API＋token | ⏳ |
| 1g | 假資料、README、完整測試 | ⏳ |

每個小步驟做完要停下來確認，再做下一步。

---

## 2. 各小步驟紀錄

每一步照「做了什麼／設計決定／踩到的坑／驗收」四段記錄。

### 1a 專案骨架 ✅

**做了什麼**
- FastAPI 專案骨架（工廠函式 `create_app()`），連 PostgreSQL，Alembic 建立 baseline 版本
- `/healthz`、`/readyz`、`/metrics` 三個維運端點
- 每個請求帶 request id（回應標頭 `X-Request-ID`），並寫進每一行 log

**設計決定（為什麼這樣做）**

| 決定 | 原因 |
|---|---|
| 資料表只用 Alembic 建，不在啟動時 `create_all` | 結構變更要可追蹤、可退回；多個副本同時啟動時也不會搶著改資料表 |
| 設定一律從環境變數讀；`DATABASE_URL` 優先，否則用 `DB_*` 組 | 同一個映像靠不同環境變數跑在各環境；到 K8s 時只有 `DB_PASSWORD` 放 Secret，其他放 ConfigMap |
| 密碼用 `SecretStr` | 印出設定或連線網址時顯示 `**********`，避免密碼跑進 log |
| `/healthz` 不查 DB、`/readyz` 查 DB | DB 掛掉時重啟網站沒用。liveness 只看程式活著沒，readiness 才看能不能接流量 |
| 指標加 `mold_` 前綴，路徑標籤用路由樣板 | Grafana 裡好找；用 `/tasks/{id}` 而不是 `/tasks/1`、`/tasks/2`…，避免高基數拖垮 Prometheus |
| log 輸出到 stdout，每行帶 `request_id` | 容器不寫 log 檔，由 K8s 收集；出事時用 id 串起同一個請求的所有 log |
| 用工廠函式 `create_app()` 而不是全域 `app` | 測試時可以塞不同設定，每個測試拿到乾淨的系統 |
| 測試本機用 SQLite 記憶體、CI 用真的 PostgreSQL | 本機跑得快、不碰真資料；CI 抓出兩種資料庫的差異 |

**檔案**
```
mold-tracker/
├── pyproject.toml / uv.lock     套件與鎖定版本
├── .env.example                 設定範本（DB_HOST、DB_PASSWORD…）
├── alembic.ini
├── migrations/
│   ├── env.py                   從 app.config.Settings 讀連線
│   └── versions/2026_12_26_1419-1ceee1aae09d_baseline.py（空的起點版本）
├── app/
│   ├── __init__.py              __version__ = "0.1.0"
│   ├── config.py                Settings（DATABASE_URL 優先，否則用 DB_* 組）
│   ├── db.py                    build_engine / init_engine / get_db
│   ├── logging_setup.py         stdout、每行帶 request_id
│   ├── metrics.py               mold_http_requests_total、..._duration_seconds、mold_app_info
│   ├── deps.py                  get_settings
│   ├── models.py                目前只有 Base（1b 起加資料表）
│   ├── main.py                  create_app()、request id／指標／存取 log 中介層
│   └── routers/ops.py           /healthz、/readyz、/metrics
├── tests/                       conftest、test_config、test_ops、test_migrations
└── docs/                        ARCHITECTURE.md、PROGRESS.md
```

**踩到的坑**（之後寫故障紀錄可用）
- 新版 FastAPI 把 include 進來的 router 包成 `_IncludedRouter`，原本「逐一比對 `app.router.routes`」取路由樣板的方法拿到 `unknown`。
  改成在 `call_next()` 之後讀 `request.scope["route"].path`。

**驗收**
- ✅ 13 個測試通過（SQLite）
- ⏳ 在 PostgreSQL 上實際執行（見第 4 節）

### 1b 使用者、登入、角色權限、稽核紀錄 ⏳
（開始做時補上）

---

## 3. 常用指令

```bash
uv run pytest                                   # 跑測試
uv run alembic upgrade head                     # 套用 migration（= php artisan migrate）
uv run alembic current                          # 看目前版本
uv run alembic revision --autogenerate -m "說明" # 產生新 migration
uv run uvicorn app.main:create_app --factory --reload --no-access-log   # 啟動
sudo service postgresql start                   # WSL 重開後要手動啟動 PostgreSQL
```

---

## 4. 待處理

1. **確認 1a 在 PostgreSQL 上能跑**
   - `cp .env.example .env`，把 `DB_PASSWORD` 改成資料庫帳號的密碼
   - `uv run alembic upgrade head` → `uv run alembic current` 應顯示 `1ceee1aae09d (head)`
   - 啟動後開 http://localhost:8000/healthz、/readyz、/metrics、/docs
   - 小實驗：`sudo service postgresql stop` → /readyz 變 503、/healthz 仍 200 → `start` 後不重啟網站也會恢復
2. httpx 淘汰警告：測試時 Starlette 提示 `httpx` 將淘汰，不影響功能，之後處理

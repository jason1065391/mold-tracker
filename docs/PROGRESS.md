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
| **1a** | 專案骨架、連 PostgreSQL、Alembic、`/healthz` `/readyz` `/metrics`、request id | ✅ 完成：13 個測試通過（SQLite）、PostgreSQL 上實際驗證通過 |
| 1b | 使用者、登入登出、角色權限、稽核紀錄 | ✅ 完成 |
| **1c** | 客戶、模具專案（拆 4 步：1c-1 客戶 → 1c-2 聯絡人 → 1c-3 專案 → 1c-4 改階段／結案／首頁統計） | 🔨 進行中：1c-1 ✅、1c-2 ✅（含客戶改版）、1c-3 ✅、1c-4 程式完成：專案頁改版（查看＋修改同一頁、材料＋料號一行一組、備註）、階段改成 6 步驟並依實際日期自動判斷（加圖面提供、DFM 確認、T1／T2 FAI 確認、承認樣品簽核日期）、結案／重新開啟、首頁統計＋指標、畫面用詞統一為「品牌」「聯繫人」＋資安修正（安全標頭、`ENABLE_DOCS` 預設關），**都還沒 commit，等瀏覽器實測** |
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
│   ├── models.py                資料表模型（1a 只有 Base）
│   ├── main.py                  create_app()、request id／指標／存取 log 中介層
│   └── routers/ops.py           /healthz、/readyz、/metrics
├── tests/                       conftest、test_config、test_ops、test_migrations
└── docs/                        ARCHITECTURE.md、PROGRESS.md
```

**踩到的坑**（之後寫故障紀錄可用）
- 新版 FastAPI 把 include 進來的 router 包成 `_IncludedRouter`，原本「逐一比對 `app.router.routes`」取路由樣板的方法拿到 `unknown`。
  改成在 `call_next()` 之後讀 `request.scope["route"].path`。
- 終端機出現 `Command 'uv' not found`，提示要裝 snap 版：其實 uv 已經裝在 `~/.local/bin`，是終端機在裝 uv 之前就開著、PATH 沒重新載入。
  `source ~/.bashrc` 或開新終端機即可，**不要另外裝 snap 版**（會變成兩份 uv）。
- 驗證「資料庫恢復」時看到 `up`，但其實資料庫又被停掉了：連續下了 stop → start → stop，看到的是中間那次的結果。
  教訓：驗證時用 `pg_isready` 確認實際狀態，不要只憑印象。

**驗收**
- ✅ 13 個測試通過（SQLite）
- ✅ PostgreSQL 上實際執行（2026-12-26）：
  - `alembic upgrade head` 成功，`alembic current` 顯示 `1ceee1aae09d (head)`
  - `/healthz` 200、`/readyz` 200（database up）、`/metrics` 有 `mold_` 指標、`/docs` 正常，回應都帶 `X-Request-ID`
  - 停掉 PostgreSQL：`/readyz` 變 503（database down）、`/healthz` 仍 200；log 出現一行帶 request_id 的 WARNING，只寫錯誤類型、不洩漏連線資訊
  - 啟動 PostgreSQL：**網站不重啟**，`/readyz` 自動恢復 200

### 1b 使用者、登入、角色權限、稽核紀錄 ✅

拆成 5 個小步驟：1b-1 users 表＋密碼＋建管理員指令 → 1b-2 登入登出 → 1b-3 角色權限 → 1b-4 稽核紀錄＋登入指標 → 1b-5 CSRF＋禁止已登入時換帳號（1b-4 驗收後使用者發現的問題）

#### 1b-1 users 表、密碼雜湊、建立管理員指令 ✅

**做了什麼**
- `users` 資料表（migration `642b87db8861`）與 `User` 模型、5 種角色 `Role`
- 密碼雜湊 `app/security.py`（Argon2，套件 `pwdlib[argon2]`）
- 建立使用者的檢查 `app/users.py`（email 轉小寫、不可重複、密碼至少 8 字）
- 管理指令 `uv run python -m app.cli create-admin`

**設計決定**

| 決定 | 原因 |
|---|---|
| 密碼用 Argon2 雜湊 | 業界推薦；故意算得慢又吃記憶體，資料外洩也很難暴力破解；有加鹽，同密碼雜湊值不同 |
| 角色用字串欄位＋CHECK 限制，不用 PostgreSQL ENUM | 之後加角色只要改限制；ENUM 型別修改很麻煩。繞過程式直接寫 DB 也會被擋 |
| email 一律存小寫 | 避免 `A@x.com` 和 `a@x.com` 變成兩個帳號 |
| 使用者不刪除，只停用（`is_active`） | 規則 R-07：舊任務、稽核紀錄才找得到是誰 |
| 第一個管理員用指令建立，密碼用 `getpass` 輸入 | 系統一開始沒有帳號；密碼不顯示、不留在 shell 歷史 |
| 建立使用者的邏輯放在 `app/users.py`，呼叫端自己 commit | 指令和之後的使用者管理頁共用；之後可以跟稽核紀錄放同一個交易 |
| 測試用 Alembic 建表（`migrated_db_url` fixture），不用 `create_all` | 每次測試順便驗證 migration 本身 |
| 預先準備 `dummy_verify()` | 1b-2 登入時，帳號不存在也跑一次比對，避免從回應快慢猜出哪些 email 有註冊 |

**踩到的坑**
- `alembic revision --autogenerate` 產生的預設值 `'true'`、`now()` 只適用 PostgreSQL，在 SQLite（測試）會出錯或存成文字。
  改成 `sa.true()`、`sa.func.now()`，由 SQLAlchemy 依資料庫產生正確語法。教訓：autogenerate 產生後一定要打開檢查

**驗收**
- ✅ 27 個測試通過（新增 14 個）；`alembic check` 確認模型與 migration 一致
- ✅ PostgreSQL：`alembic current` = `642b87db8861 (head)`；建立管理員 id=1，密碼欄位是 `$argon2id$…`（97 字）

#### 1b-2 登入、登出 ✅

**做了什麼**
- 登入頁 `GET/POST /login`、登出 `POST /logout`、需要登入的首頁 `/`（Jinja2 模板 `app/templates/`）
- `app/auth.py`：`authenticate`、`login`、`logout`、`get_current_user`、`require_user`（沒登入 → 導向 `/login?next=原頁面`）
- session 放在加密簽章的 cookie（Starlette `SessionMiddleware`），新設定 `SECRET_KEY`、`SESSION_HTTPS_ONLY`（1b-4 起改成閒置／最長時間兩個設定）
- 修好 `/docs`、`/openapi.json` 指標路徑被記成 `unmatched`

**設計決定**

| 決定 | 原因 |
|---|---|
| session 存在簽章 cookie，不建 sessions 表 | K8s 多副本不用共用 session；cookie 被改簽章就對不上。密鑰放環境變數（K8s Secret） |
| session 只存使用者 id，每個請求回 DB 查帳號 | 帳號停用後下一個請求就失效 |
| `SECRET_KEY` 沒設、少於 32 字、或還是範本值 → 網站拒絕啟動 | 寧可啟動失敗，也不要用弱密鑰上線。只在 `create_app` 檢查，跑 alembic 不需要它 |
| 帳號不存在／密碼錯／已停用，都回「帳號或密碼錯誤」，且帳號不存在時也跑一次 Argon2 | 不讓人從訊息或回應時間猜出哪些 email 有註冊 |
| cookie 設 `HttpOnly`、`SameSite=Lax` | JavaScript 讀不到（XSS 偷不走）；別的網站送來的 POST 不帶 cookie（擋大部分 CSRF） |
| 登出用 POST | GET 的話別的網站放 `<img src="/logout">` 就能把人登出 |
| `next` 只接受站內路徑 | 避免 `?next=https://假網站` 的開放式重導向 |
| 登入成功先清空舊 session 再寫入 | 不沿用登入前的 session 內容 |
| 查詢一律用 SQLAlchemy（參數化），不拼接 SQL | 防 SQL injection；有測試用 4 種注入字串嘗試登入 |

**踩到的坑**
- `/docs` 指標標籤是 `unmatched`：FastAPI 的 `APIRoute` 會寫入 `scope["route"]`，但 `/docs` 是 Starlette 一般 `Route`，不會寫。
  改成拿不到時再比對最外層路由補上
- 網站開著 `--reload` 時改了程式，又還沒設 `SECRET_KEY` → 自動重啟後啟動失敗。這是預期行為（啟動檢查有效）

**驗收**
- ✅ 50 個測試通過（新增 23 個，含 SQL injection、竄改 cookie、停用帳號被踢出、外部 next 被忽略）
- ✅ 瀏覽器實測：沒登入導向登入頁、打錯密碼顯示錯誤、登入成功看到首頁、登出回登入頁
- ✅ 指標看得到 `POST /login` 400（失敗）、303（成功）、`POST /logout` 303

#### 1b-3 角色權限 ✅

**做了什麼**
- `app/permissions.py`：權限表（7 種權限 → 角色），測試逐格對照 ARCHITECTURE.md 第 3 節
- `require_permission(perm, hide=False)`：權限不足寫安全 log（logger `app.security`，規則 R-04）並回 403；`hide=True` 回 404
- 使用者管理 `/admin/users`（管理員限定）：列表、新增、停用／啟用（不能停用自己）
- 使用者實測後回報的修正：
  - 網頁加 `Cache-Control: no-store`
  - users 新增 `session_version`（migration `2fd6b6ce31e9`）：登出／停用時 +1，舊 cookie 全部失效
  - 管理頁對非管理員回「找不到頁面」(404)，與打錯網址完全相同；登入後 `next` 指向沒權限的頁面改回首頁
  - 中文 404 頁（瀏覽器）／JSON（API）

**踩到的坑**
- Alembic `fileConfig()` 預設 `disable_existing_loggers=True`：同一個程式裡跑過 migration 後，`app.security` 被靜音、什麼都不記也不報錯。改成 `disable_existing_loggers=False`
- cookie session 無法「作廢」：登出後拿舊 cookie 重送仍是登入狀態 → 加 `session_version`
- 登出後按上一頁看到舊畫面（見待處理）

**驗收**
- ✅ 83 個測試通過；PostgreSQL 已升級到 `2fd6b6ce31e9`；登出確實讓 `session_version` +1
- ✅ 瀏覽器（使用者實測）：工程師看不到使用者管理、手動輸入網址顯示「找不到頁面」、終端機有 `app.security` 安全 log、工程師停用後無法登入
- ⏸ 登出後按上一頁的問題再測一次沒出現（擱置，見待處理）

#### 1b-4 稽核紀錄、登入指標、自動登出、重設密碼 ✅

**做了什麼**
- `audit_logs` 表（migration `7f5818dbaa28`）＋ `app/audit.py` 的 `record()`；稽核紀錄頁 `/admin/audit-logs`（管理員限定、對其他人隱藏、可依動作篩選）
- 記錄：登入成功／失敗（含真正原因 unknown_user／bad_password／inactive）、登出、逾時登出、新增使用者、停用／啟用、重設密碼
- 指標 `mold_login_attempts_total{result=success|failure}`
- 自動登出（使用者決定）：閒置 60 分鐘、最長 12 小時；`SESSION_IDLE_MINUTES`、`SESSION_ABSOLUTE_HOURS`
- 管理員重設密碼：網頁（使用者管理每列）＋ 指令 `uv run python -m app.cli reset-password`（唯一管理員忘記密碼時用）

**設計決定**

| 決定 | 原因 |
|---|---|
| 稽核紀錄跟修改放同一個交易 | 不會「改成功但沒紀錄」或反過來，紀錄才可信 |
| 稽核紀錄只能新增：沒有修改／刪除的網址（有測試） | 規則 R-05；之後可再加 PostgreSQL trigger 從資料庫層擋 UPDATE／DELETE |
| 登入失敗的真正原因只寫進稽核紀錄，畫面一律「帳號或密碼錯誤」 | 管理員查得到原因，外人猜不出哪些帳號存在 |
| 稽核紀錄不放密碼、雜湊值（有測試，連打錯的密碼都檢查） | 稽核紀錄本身外洩也不會洩漏密碼 |
| 記錄 request_id、IP | 可以從稽核紀錄串回同一個請求的 log。到 K8s 要加 `--proxy-headers` 才拿得到真正 IP |
| before／after 用 JSON（PostgreSQL 用 JSONB） | 不同對象欄位不同，不用每種都開欄位；JSONB 之後可以查詢 |
| 指標只有 result 一個標籤，不放 email、原因 | 避免高基數；細節看稽核紀錄 |
| 閒置／最長時間存在簽章 cookie、伺服器端比對；可用假時鐘測試 | 使用者改不了；不用真的等 60 分鐘測 |
| 重設密碼同時 `session_version +1` | 密碼外洩時，偷到 cookie 的人也一起被踢出 |
| 指令操作也寫稽核紀錄（IP 記 `cli`） | 不論從哪裡改，紀錄都完整 |

**踩到的坑**
- autogenerate 又把 `created_at` 預設值寫成 `now()`（同 1b-1），SQLite 不支援，改 `sa.func.now()`
- 測試寫太嚴：檢查稽核紀錄不含 "password" 字樣，結果原因代碼 `bad_password` 被誤判。改成檢查真正的密碼和 `password_hash`
- 網站重啟後 `mold_login_attempts_total` 歸零：counter 存在記憶體裡。第 5 步 Prometheus 用 `rate()`／`increase()` 會自動處理重啟歸零

**驗收**
- ✅ 118 個測試通過；`alembic check` 一致；PostgreSQL 升級到 `7f5818dbaa28`
- ✅ 瀏覽器（使用者實測）：稽核紀錄頁顯示登入失敗原因、啟用前後狀態、重設密碼；工程師用新密碼登入成功；`/metrics` 有登入次數

#### 1b-5 CSRF token、已登入時不能換帳號 ✅

**為什麼做**：同一個瀏覽器只有一份 cookie。分頁 A 是 admin、分頁 B 留著舊登入頁，有人在 B 用工程師登入，A 的表單就會用工程師的身分送出（反過來會用 admin 權限送出），稽核紀錄也記錯人。

**做了什麼**
- `app/csrf.py`：session 裡放隨機 token；全站依賴 `verify_csrf` 檢查所有非 GET 請求（≈ Laravel 的 `VerifyCsrfToken`）
- 模板函式 `{{ csrf_input(request) }}`（≈ Blade `@csrf`），所有 POST 表單都加上
- token 錯誤 → 403「頁面已過期，請重新整理」（`csrf_failed.html`）＋安全 log
- `POST /login` 已登入時回 409「目前已登入 xxx，請先登出再登入其他帳號」，不寫登入紀錄
- 測試用 `CsrfTestClient`（conftest）：自動帶 token，測試照舊好讀

**設計決定**

| 決定 | 原因 |
|---|---|
| token 存在 session、登入／登出時跟著換 | 舊分頁的表單自動作廢，不會用錯的身分送出 |
| 比對用 `secrets.compare_digest` | 比對時間固定，不能從回應快慢猜 token |
| 失敗回 403 不用 419 | 419 是 Laravel 自訂的，不是標準狀態碼 |
| 已登入時連同一個帳號也不能重新登入 | 避免 session 被悄悄重置；要換人就先登出 |
| 在 `SameSite=Lax` 之外再加 token | SameSite 只擋跨站，擋不住「同一個瀏覽器的舊分頁」 |

**踩到的坑**
- 加上 token 後，測試大約一半機率失敗（`SignatureExpired: Signature age -16 < 0`）。原因是 WSL 時鐘每幾秒往回跳約 16 秒：WSL 從 Windows 同步時間，WSL 內的 `systemd-timesyncd` 又另外校時，兩邊互搶。使用者執行 `sudo systemctl disable --now systemd-timesyncd` 後，40 秒內往回跳從 8 次變 0 次（復原：`enable --now`）
- 舊測試在已登入狀態下又登入別的帳號，1b-5 後會被擋，改成先登出

**驗收**
- ✅ 134 個測試通過（新增 16 個），完整測試連跑 3 次穩定；把兩個保護分別拿掉時測試會失敗
- ✅ 瀏覽器（使用者實測）：舊登入頁換帳號被擋、換帳號後舊分頁按「停用」顯示頁面已過期且沒有停用

### 1c 客戶、模具專案 🔨

使用者決定（2026-12-26）：
- 一個客戶只屬於一個品牌；**改版後客戶就是品牌**：只留代碼＋品牌，不記公司名稱、電話、地址
- 一個客戶可以有多個聯繫人（`customer_contacts`），職位從清單選且可以重複：工程師／業務／採購／經理／財務／其他；每位聯繫人有電話、地址（寄樣品用）
- 專案編號由系統自動產生（P2026-001…）；階段可以跳、也可以退，每次都寫稽核紀錄
- 新增客戶／使用者改成獨立頁面，列表右上角放「＋ 新增」按鈕（資料多時新增表單不會被擠到最下面）

#### 1c-1 客戶 ✅

**做了什麼**
- `customers` 表（migration `2db3fcc30fea`）、`app/customers.py`（檢查、搜尋）、`app/routers/customers.py`
- 頁面：列表（搜尋代碼／名稱／品牌；每列有「修改」「停用／啟用」）、新增頁 `/customers/new`、詳情兼修改頁
- 稽核紀錄：`customer.create`／`update`／`deactivate`／`activate`
- 使用者管理也改成新增頁 `/admin/users/new`
- ARCHITECTURE.md 資料表改成 7 張（加 `customer_contacts`、客戶加品牌）

**設計決定**

| 決定 | 原因 |
|---|---|
| 客戶代碼建立後不能改，存大寫 | 專案、文件、溝通都用代碼稱呼客戶，改了會對不起來；`c001` 和 `C001` 不會變兩家 |
| 品牌可以空白 | 還不確定品牌的客戶也能先建 |
| 修改只記有變的欄位，沒改就不記 | 稽核紀錄一眼看出改了什麼 |
| 工程師、老闆改客戶回 403，不隱藏 | 他們本來就看得到客戶頁，隱藏沒有意義 |
| 搜尋跳脫 `%`、`_` | 搜尋 `%` 不會變成「全部符合」 |
| 列表停用後回列表：只接受固定值 `back=list` | 不接受任意網址，避免 open redirect |
| 太長的輸入直接報錯，不偷偷截斷 | 使用者知道資料沒存完整 |

**踩到的坑**
- autogenerate 用 SQLite 產生的預設值 `1`、`CURRENT_TIMESTAMP` 在 PostgreSQL 不能用（同 1b-1），改 `sa.true()`、`sa.func.now()`
- 稽核紀錄頁用 `tojson` 會把中文變成 `\u6771`（1b-4 就有，當時內容都是英文沒發現），改用 `json.dumps(ensure_ascii=False)`，並測試 `<script>` 仍會被跳脫
- 用腳本搬模板時找錯 `{% endblock %}`（找到第 2 行標題的），頁面內容重複；測試立刻抓到，從 git 還原後重改

**驗收**
- ✅ 181 個測試通過；`alembic check` 一致；PostgreSQL 升級到 `2db3fcc30fea`
- ✅ 瀏覽器（使用者實測）：新增、重複代碼、修改、停用／啟用、搜尋、工程師唯讀、新增頁

#### 1c-2 客戶聯絡人 ✅

**做了什麼**
- `customer_contacts` 表（migration `9327d139f6d9`）：客戶、姓名、職位、電話、email、是否啟用；`JobTitle` 職位清單（工程師／業務／採購／經理／財務／其他）
- 客戶詳情頁下方的聯絡人區塊：依職位篩選、每列「修改」「停用／啟用」；新增／修改是獨立頁面 `/customers/{id}/contacts/new`、`/customers/{id}/contacts/{cid}`
- 稽核紀錄：`contact.create`／`update`／`deactivate`／`activate`（含 customer_id）

**設計決定**

| 決定 | 原因 |
|---|---|
| 職位跟角色一樣用字串＋CHECK 限制 | 加職位只要改限制，不用處理 PostgreSQL ENUM |
| 聯絡人網址放在客戶底下，並檢查「聯絡人屬於這個客戶」 | 防 IDOR：改網址 `/customers/2/contacts/5` 動不到 1 號客戶的聯絡人（有測試，拿掉檢查時測試會失敗） |
| 聯絡人不能換到別的客戶 | 要換就停用舊的、在新客戶新增，紀錄才清楚 |
| `repr` 不印姓名、電話 | 聯絡人是個人資料，不要跑進 log |
| email 存小寫 | 跟使用者 email 一致 |

**驗收**
- ✅ 203 個測試通過；`alembic check` 一致；PostgreSQL 升級到 `9327d139f6d9`
- ✅ 瀏覽器（使用者實測）：新增、依職位篩選、修改、停用、必填檢查、工程師唯讀

#### 客戶改版（1c-2 之後，使用者實際看畫面後調整）✅

**改了什麼**
- 客戶只留代碼＋品牌（品牌必填、不重複，大小寫視為相同）；刪掉公司名稱、電話、地址（migration `5c1e8a7d3b20`，品牌空白的先用公司名稱補上；使用者同意刪資料）
- 聯繫人加地址（寄樣品用）；畫面用詞「聯絡人」改成「聯繫人」
- 客戶列表：代碼不能點；操作欄放「修改」「停用／啟用」「聯繫人」（工程師、老闆只看得到「聯繫人」）
- 頁面拆開：`/customers/{id}` 只改品牌、`/customers/{id}/contacts` 聯繫人列表；新增客戶後直接到聯繫人頁

**設計決定**

| 決定 | 原因 |
|---|---|
| 品牌不能重複 | 客戶用品牌稱呼，兩個 Alpha 開專案時會選錯 |
| 停用／啟用只在列表，做完固定回列表 | 拿掉 `back` 參數，open redirect 風險直接消失 |
| migration 用 `batch_alter_table` | SQLite 不能直接刪欄位、改 NOT NULL；PostgreSQL 照常 ALTER |
| migration 先補資料再加 NOT NULL | 已經有空白品牌的資料不會讓升級失敗；有用假資料測過升級、退版、再升級 |

**驗收**
- ✅ 202 個測試通過；`alembic check` 一致；PostgreSQL 升級到 `5c1e8a7d3b20`
- ✅ 瀏覽器（使用者實測）：列表欄位、品牌重複檢查、兩位同職位聯繫人含地址、新增後跳聯繫人頁、工程師只看得到聯繫人

#### 補：修改使用者 ✅

- 管理員在使用者管理列表按「修改」，可以改姓名、Email、角色（密碼仍用「重設密碼」）
- 不能改自己的角色（避免沒人能管理）；畫面鎖住，伺服器也擋（改表單也沒用）
- 角色改了不用重新登入：權限每個請求都從資料庫讀，下一個動作就生效
- Email 重複檢查（大小寫視為相同）；稽核紀錄 `user.update` 只記有改的欄位
- 驗收：✅ 270 個測試通過；✅ 瀏覽器（使用者實測）：改角色、不重新登入就生效、自己的角色鎖住、重複 email

#### 1c-3 模具專案 ✅

**使用者決定**
- 專案編號自動產生 `P{建立那年}-001`，每年從 001 開始，產生後不變
- 專案有客戶（品牌）＋**聯繫人**（選填，這個專案的客戶窗口）；PM 可選 PM 或主管
- 料號一行一個；成型方式單料／雙料；**材料必填**（單料 1 個、雙料 2 個，可先填暫定，因為不同材料報價不同）
- 預計日期：詢價日（必填）、確定開模日、T1 試模日、T1 樣品寄送日、T2 試模日、T2 樣品寄送日、預計量產日

**做了什麼**
- `projects` 表（migration `fbf407edc4e3`、`34c27039d6f6` 加材料）、`app/projects.py`、`app/routers/projects.py`
- 列表：編號、名稱、客戶、PM、階段、**下一個日期**（今天以後最近的預計日期）；依階段、客戶、成型方式篩選，搜尋編號／名稱／料號
- 查看頁（所有人）：聯繫人電話與寄樣品地址、材料、料號、時程（標示「下一個」「已過」）；新增／修改頁（管理員、PM、主管）
- 稽核紀錄 `project.create`／`update`（日期存成文字）；`get_today` 依賴（台灣時區，測試可換固定日期）

**設計決定**

| 決定 | 原因 |
|---|---|
| 聯繫人必須屬於所選客戶，伺服器檢查 | 畫面上的 JavaScript 只是方便，表單可以被改（有測試，拿掉檢查時測試會失敗） |
| 編號撞號由資料庫唯一限制擋下，畫面請使用者再按一次 | 兩人同時新增不會重複；比加鎖簡單 |
| 日期、下拉選單先當文字收再轉換 | 格式錯誤顯示中文訊息，不會出現 422 |
| 日期依流程先後檢查，中間沒填也會比 | 避免 T1 樣品比 T1 試模早這種錯誤 |
| 已停用的客戶／聯繫人／PM 不能選給新專案，但舊專案可以保留 | 停用後舊專案仍能修改其他欄位 |
| 單料時不存材料 2 | 不留下畫面上看不到的舊資料 |
| 編號、階段、狀態不能從修改表單改 | 階段依實際日期自動算；結案用專門的按鈕，才記得清楚 |

**驗收**
- ✅ 250 個測試通過；`alembic check` 一致；PostgreSQL 升級到 `34c27039d6f6`
- ✅ 瀏覽器（使用者實測）：聯繫人依客戶過濾、材料欄位切換與必填、新增後編號 P2026-001、日期順序檢查、列表下一個日期／篩選／搜尋、工程師唯讀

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

1. **（擱置）登出後按上一頁偶爾仍看到首頁**：2026-12-26 使用者再測一次沒有出現，先擱置。伺服器已回 `Cache-Control: no-store`、登出也讓舊 cookie 失效，推測是瀏覽器 bfcache 直接還原頁面（http://localhost 非 HTTPS 時更容易發生）。再出現時：
   - 先確認：在還原的畫面按 F5 或點「使用者管理」，是否被導回登入頁、伺服器 `GET /` 200 次數沒增加
   - 若是 bfcache：base.html 加 `pageshow` 事件，`event.persisted` 為 true 時 `location.reload()`
2. httpx 淘汰警告：測試時 Starlette 提示 `httpx` 將淘汰，不影響功能，之後處理
3. **（之後做）管理員調整個別使用者的權限**：使用者提出（2026-12-26），等功能做到一個段落再做
   - 新增「個別權限調整」表：使用者、權限、加或拿掉；實際權限 = 角色預設 ＋ 加的 − 拿掉的（≈ spatie/laravel-permission 的直接權限）
   - 使用者管理列表標示「權限已調整」；權限頁標出跟角色預設不同的項目（＋ 額外加上／− 被拿掉）
   - 資安注意：不能拿掉自己的「管理使用者」權限；「管理使用者」是否限定管理員角色（避免權限提升）；每次調整寫稽核紀錄；換角色時調整要清掉或提醒（到時決定）
4. **（1c 做完後，預計 1c-5）新增使用者、客戶要經過申請核准**：使用者提出並決定（2026-12-26）
   - 可以核准的人：管理員、主管、老闆。老闆只能核准／退回，仍然不能直接修改資料（ARCHITECTURE 權限表要加「核准新增」一列）
   - 不能核准自己送出的申請（職責分離），一定要第二個人核准
   - 審核中的使用者不能登入、審核中的客戶不能拿去開專案；列表標示「審核中」；退回要填原因
   - 做成通用的審核功能，v1.1 的「審核 CR」之後共用
   - 待決定：只有一個管理員時怎麼辦（例如第一個管理員用指令建立，不用核准）；送出／核准／退回要不要發通知（跟 1e 鈴鐺通知一起）
5. **（1c 做完後）廠商**：使用者提出並決定（2026-12-26）
   - 廠商 = 模具廠把工作外包出去的對象（例如外包加工）
   - 另外開表（`vendors`、`vendor_contacts`），欄位跟客戶差不多但**沒有品牌**；聯絡人一樣可以有多個、職位從清單選（業務等）
   - **類別可複選**（使用者決定）：外包加工、材料供應（材料供應商也放在廠商）。之後試模單選材料來源、任務選外包對象時，只列出對應類別的廠商
   - 權限、停用不刪除、稽核紀錄跟客戶一樣；新增也要走第 4 項的申請核准
   - 為了不重複寫一大堆：檢查欄位的函式、模板片段盡量跟客戶共用
   - 之後做任務時再決定：任務是否要記「外包給哪家廠商」
6. **（預計 1c-5，1c-4 之後）試模單**：使用者提出（2026-12-26），參考使用者提供的試模工藝記錄表格式（**只參考欄位，不使用表上任何實際資料**）
   - 一張試模單 = 一次試模，次數不限（T1、T2、T3…）；底下可以有多筆「試料」（同一次試模換料重試）
   - 試模單：專案、第幾次（自動）、日期、機台、技術員、模具負責人、試模原因、試模結果（文字）、判定 OK／NG／待定、先送樣
   - 試料：材料（雙料兩種）、烘料溫度／時間、**射出重量、單件重量、試料總用量（克）**、試出數量、良品數
   - 機器參數（每筆試料一份，固定欄位畫面、存 JSONB）：射嘴＋一到五段溫度；射出一到五段壓力／速度／位置、射出時間、最終位置、轉保壓；保壓壓力／速度／時間；儲料一到四段位置／壓力／速度／背壓；鎖模高壓／低壓位置／壓力／速度；模溫、冷卻時間、週期
   - 雙料機有兩組射出單元 → 雙料的試料有兩組參數
   - T1、T2 的實際日期之後可以從試模單帶出來
   - **T 幾＝寄樣品的次數**（使用者說明）：沒寄樣品的試模只是「試模」；每張試模單有「有沒有寄樣品」（表單上的先送樣），系統自動算「第幾次試模」（全部都算）和「T 幾」（只算有寄樣品的）
7. **（1c-4 commit 後，下一個做）跟進紀錄＋待辦**：使用者提出（2026-12-27），參考使用者以前用的進度追蹤表的**用法**（只參考格式，不使用表上任何實際資料，檔案也不放進專案）
   - 原本的表主要是每個料號一串「日期＋發生什麼事＋@誰」，最常出現「確認」「追」「回覆」「寄」：大部分時間在等對方回覆、提醒自己去追
   - **跟進紀錄**：專案頁下方一條時間軸，每筆＝日期、內容、負責人、料號（選填）；記錄是誰寫的
   - **待辦**：一筆跟進紀錄可以勾「要追」＋負責人＋期限；首頁顯示「今天要追」「已逾期」（取代原本 1d 規劃的首頁到期／逾期）
   - 之後再做：類別標籤（品質、樣品、報價…）可篩選；量產後的問題（烤漆、移印、檢具…）也記在這裡
   - 預計日期維持選填（原本的表幾乎不記預計日期）
   - 先不做：訂單、交期、模具費分攤（出現很少，核心穩定後再說）

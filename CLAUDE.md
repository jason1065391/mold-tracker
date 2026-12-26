# CLAUDE.md — 模具開發進度追蹤系統

開始前先讀：
- `docs/PROGRESS.md`：做到哪、下一步、待決定事項
- `docs/ARCHITECTURE.md`：已確認的架構（v1.0 / v1.1 範圍、資料表、角色、通知規則）

## 這個專案是什麼
SRE 練習＋作品集：用一個模具開發進度追蹤系統，練 K8s、Docker、Grafana、PowerShell。
前後端懂一些就好；時間少、預算少，全部在自己的電腦上跑。

## 合作規則（重要）
1. **先商量再動手**：要建檔、裝東西、選位置、選做法之前，先提出建議並等使用者同意。
2. **每次只做一步，並說明為什麼這樣做**。每個小步驟做完停下來，讓使用者確認。
3. **分工**：
   - Claude 寫系統程式（**中文註解**）＋測試
   - 使用者自己寫 Dockerfile、K8s YAML、Grafana 面板 → **只給提示，不要直接給完整答案**，卡住再幫
4. **只用假資料**：不使用任何真實公司的客戶、料號、報價、人名或文件。
5. **執行 kubectl 前先確認 context 是 `kind-lab`**。
6. 刪除任何東西前，先列清單、說明後果，等使用者明確同意。
7. 使用者會 Laravel / PHP，解釋 Python 工具時用 Laravel 類比
   （FastAPI≈Laravel、SQLAlchemy≈Eloquent、Alembic≈migration、Jinja2≈Blade、uv≈composer）。
8. 用繁體中文回覆。

## 技術
- Python 3.12（uv 管理）＋ FastAPI ＋ SQLAlchemy 2 ＋ Alembic ＋ Jinja2 ＋ PostgreSQL 14
- 測試：pytest，本機用 SQLite 記憶體資料庫；GitLab CI 改用真的 PostgreSQL
- 開發環境：WSL Ubuntu-22.04，專案在 `~/projects/mold-tracker`
- Docker：WSL 內的 Docker Engine，不用 Docker Desktop
- 設定一律用環境變數（`.env` 不進版控），密碼不寫在程式裡

## 常用指令
```bash
uv run pytest
uv run alembic upgrade head
uv run uvicorn app.main:create_app --factory --reload --no-access-log
sudo service postgresql start   # WSL 重開後要手動啟動
```

## 程式慣例
- 資料表只用 Alembic 建，不在程式啟動時 `create_all`
- 指標加 `mold_` 前綴；路徑標籤用路由樣板（避免高基數）
- `/healthz` 不查資料庫，`/readyz` 查資料庫
- 「今天」一律用 `Asia/Taipei` 判斷

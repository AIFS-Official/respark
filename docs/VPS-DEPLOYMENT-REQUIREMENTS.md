# ReSpark VPS 部署需求 — 給 維護 agent

> 2026-10-15 ｜ Lenna 提出
> 專案：ReSpark（respark.cloud）
> VPS：sydney-respark（OVHcloud Sydney）

---

## 一、背景

ReSpark 是獨立第三方電池監控雲端服務。Web App 已開發完成（靜態 HTML + 圖片），現在需要部署後端服務。

**架構決策**：擁有者已裁定採用 **Python FastAPI** 作為後端框架（D26）。

---

## 二、需要安裝的軟體

| # | 軟體 | 版本 | 用途 | VPS 實況（2026-10-15） |
|---|---|---|---|---|
| 1 | **Python** | 3.14+ | FastAPI 運行環境 | ✅ 系統 3.14.4 |
| 2 | **PostgreSQL** | 18+ | 主要資料庫 | ✅ 已裝 **18.6**（`postgresql-18`） |
| 3 | **Mosquitto MQTT** | 2.0+ | MQTT Broker | ✅ 已裝 **2.0.22** |
| 4 | **Redis** | 8.0+ | 快取 + WS 訊息代理 | ✅ 已裝 **8.0.5**（`redis-server`，unit 名 `redis-server.service`） |
| 5 | **pip** | — | Python 套件管理 | ✅ 只在專案 venv 內（**系統層無 pip**） |
| 6 | **python3-venv** | — | Python 虛擬環境 | ✅ 已裝 |

> 備註：Mosquitto 上游最新穩定為 2.1.2、Redis OSS 最新為 8.10。
> 本機採 Ubuntu 26.04 repo 版本（apt-only 原則），落差已知並接受。

---

## 三、Python 套件需求

**2026-10-15 由 維護 agent 更正**（原清單多項為一年前版本，且有 1 項在 Python 3.14 裝不起來、1 項含未修 CVE、1 項執行期會壞）：

```txt
fastapi==0.143.1
uvicorn[standard]==0.54.0
sqlalchemy==2.1.4
asyncpg==0.32.0          # 0.30.0 無 cp314 wheel，VPS 無 gcc → 裝不起來
alembic==1.20.0
pydantic==2.14.1
pydantic-settings==2.16.0
httpx==0.28.1
python-multipart==0.0.32  # 0.0.20 中 CVE-2026-40347 / CVE-2026-53540
paho-mqtt==2.1.0
redis==8.1.0
websockets==17.2
python-dotenv==1.2.4
email-validator==2.3.0
PyJWT==2.15.1             # 取代停止維護的 python-jose
pwdlib[argon2,bcrypt]==0.3.1   # 取代 2020 起未維護、且與 bcrypt 5.0 不相容的 passlib
```

**已安裝位置**：`/home/respark/app/venv`（維護 agent 於 2026-10-15 建立並安裝，實測全部 import OK）。
清單同步存於 `/home/respark/app/requirements.txt`。

---

## 四、PostgreSQL 資料庫

### 需要建立的資料庫

```sql
CREATE DATABASE respark;
CREATE USER respark WITH PASSWORD '***';
GRANT ALL PRIVILEGES ON DATABASE respark TO respark;
```

> ✅ **2026-10-15 已由 維護 agent 建立**：角色 `respark`（LOGIN，scram 密碼）＋ 資料庫 `respark`（owner=respark），
> `listen_addresses=localhost`、port 5432，只聽 127.0.0.1。實測：`respark@respark` 連線成功、可建表。
> 密碼**不在本文件**：寫在 VPS `/home/respark/.creds/infra.env`（600 respark，只有 respark 讀得到）。
> 另有每日 `pg_dump` 備份（見 §十一）。

### 需要的資料表（由 SQLAlchemy 自動建立）

| 資料表 | 用途 |
|---|---|
| `users` | 用戶帳號 |
| `households` | 家庭（用戶可有多個家庭） |
| `devices` | 設備（逆變器、電池、充電樁） |
| `battery_registers` | 電池寄存器歷史數據 |
| `energy_daily` | 每日能耗統計 |
| `audit_log` | 操作審計日誌 |

---

## 五、Mosquitto MQTT Broker

### 架構：FastAPI WebSocket 終止 + 內部 Mosquitto

**核心設計**：Agent 是唯一客戶端，用戶不需要安裝任何東西。Agent 通過 WSS 連接到 FastAPI `/mqtt` 端點，FastAPI 驗證 JWT 後用 paho-mqtt 轉發到本地 Mosquitto。

```
Agent (用戶家端)
  │
  │  WSS (443) + JWT Token
  │  wss://respark.cloud/mqtt
  │
Caddy (reverse_proxy)
  │
  ├── / → 靜態前端 (file_server)
  ├── /api/* → FastAPI (3002)
  ├── /ws/* → FastAPI WebSocket
  └── /mqtt → FastAPI WebSocket (JWT 驗證 + paho-mqtt 轉發)
                                    │
                              Mosquitto (127.0.0.1:1883, 純內部)
```

### 設定需求

| 項目 | 設定 |
|---|---|
| **監聽埠** | 1883（純內部，127.0.0.1） |
| **認證** | JWT Token（FastAPI `/mqtt` 端點驗證） |
| **ACL** | 每個用戶只能存取自己的 topic |
| **Topic 前綴** | `respark/{user_id}/{device_id}/...` |
| **TLS** | 由 Caddy 處理（WSS 443），Mosquitto 不需要 TLS |

### Topic 結構

```
respark/{user_id}/{device_id}/telemetry    → Agent 上傳數據
respark/{user_id}/{device_id}/command      → 雲端下達指令
respark/{user_id}/{device_id}/status       → Agent 狀態
respark/{user_id}/{device_id}/config       → Agent 配置
```

### Agent 連接方式

Agent 使用純 WebSocket + JSON 協定（不使用 paho-mqtt），連接到 FastAPI `/mqtt` 端點：

```python
import websockets
import json
import ssl

ssl_context = ssl.create_default_context()

async with websockets.connect(
    "wss://respark.cloud/mqtt",
    ssl=ssl_context,
    extra_headers={"Authorization": f"Bearer {jwt_token}"}
) as ws:
    # 上傳遙測數據
    await ws.send(json.dumps({
        "type": "telemetry",
        "device_id": "battery-001",
        "data": {"soc": 99, "voltage": 53.2}
    }))
    
    # 接收控制指令
    async for message in ws:
        cmd = json.loads(message)
        if cmd["type"] == "command":
            # 執行控制指令
            pass
```

**注意**：Agent 端不需要 paho-mqtt，只有後端 FastAPI 需要 paho-mqtt 連本地 Mosquitto。

### 安全增強

| 措施 | 說明 |
|---|---|
| **JWT 過期** | 24h 有效期，Agent 定期刷新 |
| **JWT 傳遞** | 放 WS handshake 的 `Authorization: Bearer` **header**，不可放 query string（會進 access log） |
| **ACL** | 每個用戶只能存取自己的 topic |
| **⏱ WS 心跳（必做）** | **Cloudflare 對 WebSocket 有約 100 秒閒置斷線上限（Free/Pro 不可調）** → MQTT keepalive ≤ 45s，且 **FastAPI 端每 30 秒主動送 WS ping**（客戶端單向 keepalive 無效） |
| **WS 重連（必做）** | Agent 需指數退避重連 + 重新訂閱 + 狀態補齊（斷線視為常態） |
| **WS 資源上限** | FastAPI 限制單連線訊息大小、併發連線數、佇列長度 |
| **Rate Limiting** | 限制每秒消息數（Redis） |
| **Audit Log** | 所有控制指令記錄 |
| **fail2ban** | JWT 失敗多次鎖定 IP（P2，不在初始安裝範圍） |

---

## 六、Redis

| 用途 | 說明 |
|---|---|
| **Session 快取** | 用戶登入 session |
| **WebSocket 代理** | 多实例 WebSocket 廣播 |
| **Rate Limiting** | API 請求限制 |
| **即時數據快取** | 最新電池數據 |

### 🔐 認證與隔離（2026-10-15 由 維護 agent 實作，**必讀**）

VPS 上的 Redis 是**全機共用**的（其他專案也可能用），因此強制：

| 項目 | 設定 |
|---|---|
| 監聽 | 只聽 127.0.0.1（**無密碼無法連線**：`NOAUTH Authentication required`） |
| ACL 檔 | `/etc/redis/users.acl`（640 root:redis） |
| ReSpark 專用使用者 | `respark`，**key 前綴限制 `respark:*`**、channel `respark:*`、**禁用危險指令**（`FLUSHALL`/`CONFIG` 等） |
| 連線字串 | `redis://respark:<密碼>@127.0.0.1:6379/0`（在 `.creds/infra.env`） |

**實測**：respark 寫 `respark:*` → OK；寫 `aisprk:*` → `NOPERM`；`FLUSHALL` → `NOPERM`。
→ 所有 ReSpark 的 key **必須**以 `respark:` 開頭，否則會 `NOPERM`。

---

## 七、respark.service 更新

✅ **2026-10-15 已由 維護 agent 更新為下列版本並完成語法驗證**（舊 Next.js 版備份於 VPS `/root/respark.service.nextjs.bak`）。
因 app 尚未交付，**目前刻意設為 `disabled`**（避免開機失敗迴圈）；交付後由 維護 agent 啟用。
單元內容：

```ini
[Unit]
Description=ReSpark Battery Monitoring Service
After=network.target postgresql.service mosquitto.service redis-server.service

[Service]
Type=simple
User=respark
Group=respark
WorkingDirectory=/home/respark/app
EnvironmentFile=/home/respark/app/.env
ExecStart=/home/respark/app/venv/bin/uvicorn main:app --host 127.0.0.1 --port 3002 --workers 1
Restart=on-failure
RestartSec=5
LimitNOFILE=65536
MemoryMax=1G
CPUQuota=150%
ProtectSystem=strict
ReadWritePaths=/home/respark/app

[Install]
WantedBy=multi-user.target
```

---

## 八、.env 檔案

目前 `/home/respark/app/.env` 是空的，需要放入：

> ⚠️ **基礎設施那幾行不要自己猜**：維護 agent 已生成並放在 VPS `/home/respark/.creds/infra.env`（600 respark）。
> Lenna 用 `ssh sydney-respark` 登入後 `cat ~/.creds/infra.env`，把需要的行**併入**自己的 `.env`（勿整檔覆蓋）。
> 金鑰（Resend／OpenRouter／Stripe／JWT_SECRET）依規則**由 Lenna 自己放**，維護 agent 不代放。

```env
# 資料庫（實值在 .creds/infra.env）
DATABASE_URL=postgresql+asyncpg://respark:***@127.0.0.1:5432/respark

# Redis（帶 ACL 使用者與密碼，見 §六）
REDIS_URL=redis://respark:***@127.0.0.1:6379/0

# MQTT（FastAPI 用 paho 連本地 broker，需內部帳號）
MQTT_HOST=127.0.0.1
MQTT_PORT=1883
MQTT_USERNAME=respark_bridge
MQTT_PASSWORD=***        # 在 .creds/infra.env

# JWT
JWT_SECRET=***
JWT_ALGORITHM=HS256
JWT_EXPIRATION_HOURS=24

# Resend
RESEND_API_KEY=***

# OpenRouter
OPENROUTER_API_KEY=***

# Stripe
NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY=***
STRIPE_SECRET_KEY=***
STRIPE_WEBHOOK_SECRET=***

# 應用
APP_ENV=production
APP_DEBUG=false
CORS_ORIGINS=https://respark.cloud
```

---

## 九、Caddy 切換

當 3002 端口有服務時，請將 Caddy 從佔位頁切換為：

```caddyfile
respark.cloud {
    # 動態請求 → FastAPI
    handle /api/* {
        reverse_proxy 127.0.0.1:3002
    }
    handle /ws/* {
        reverse_proxy 127.0.0.1:3002
    }
    handle /mqtt {
        reverse_proxy 127.0.0.1:3002
    }

    # 其餘 → 靜態前端（PWA）
    root * /home/respark/app/web
    file_server
}
```

**注意**：
- Agent 連接 `wss://respark.cloud/mqtt` → Caddy → FastAPI(3002)，FastAPI 驗證 JWT 後轉發本地 Mosquitto(1883)
- Mosquitto 完全不需要對外，只聽 127.0.0.1:1883 純內部
- Caddy 以 caddy 使用者執行，需 `usermod -aG respark caddy` 才能讀取 /home/respark/app/web

---

## 十、驗證清單

部署完成後請驗證（**基礎設施項已由 維護 agent 於 2026-10-15 驗證通過**，見 §十三）：

**維護 agent 已驗證 ✅**
- [x] `systemctl is-active postgresql redis-server mosquitto` → 三者 active
- [x] PostgreSQL：`psql` 以 respark 身分連 `respark@respark` OK、可建表
- [x] Redis：`respark:*` 可寫、越界 key → `NOPERM`、`FLUSHALL` → `NOPERM`、無密碼 → `NOAUTH`
- [x] Mosquitto：匿名訂閱被拒；帶 `respark_bridge` 帳密可 pub/sub；越界 topic（`aisprk/#`）收不到
- [x] venv 全部套件 import OK（python 3.14.4）
- [x] 每日備份腳本可產出 dump

**Lenna 交付後要驗（維護 agent 會一起做）**
- [ ] `systemctl is-active respark` → active
- [ ] `curl -s -o /dev/null -w '%{http_code}' https://respark.cloud` → 200
- [ ] `curl -s http://127.0.0.1:3002/health` → `{"status":"ok"}`
- [ ] `sudo -u postgres psql -d respark -c '\dt'` → 列出所有資料表
- [ ] **WS 端到端**：`wss://respark.cloud/mqtt` 帶有效 JWT 可收發 JSON 訊息
- [ ] **WS 失敗案例**：無 JWT／過期 JWT 必須被拒（不可只靠前端擋）
- [ ] **CF 100 秒測試**：連線靜置 150 秒仍存活（證明 server 端 ping 有效）
- [ ] `mosquitto_sub -h 127.0.0.1 -p 1883 -u respark_bridge -P <password> -t 'respark/#' -v` → 監聽所有 topic
- [ ] 負載／記憶體：單機 RAM 使用率 < 75%（觸發線）

---

## 十一、安全要求

| 項目 | 要求 |
|---|---|
| **防火牆** | 只開放 80/443（Caddy）+ 22（SSH，僅 Tailscale） |
| **PostgreSQL** | 只監聽 127.0.0.1 |
| **Redis** | 只監聽 127.0.0.1 |
| **Mosquitto** | 只監聽 127.0.0.1:1883（純內部，無 WebSocket listener） |
| **FastAPI** | 只監聽 127.0.0.1:3002 |
| **SSH** | 僅 Tailscale 100.64.0.0/10，禁止密碼登入 |
| **MQTT** | 透過 Caddy WSS 443，不直接暴露 Mosquitto |
| **MQTT 內部認證** | `allow_anonymous false` + `password_file` + `acl_file`（只放行 `respark/#`） |
| **Redis 認證** | ACL 使用者 `respark`，key 前綴 `respark:*`，禁危險指令（見 §六） |
| **靜態檔讀取** | `caddy` 已加入 `respark` 群組以讀取 `/home/respark/app/web`；**故 app 目錄內一切機密必須 600**（`.env`、`.creds/` 已 600/700，實測 Caddy 讀不到） |
| **備份** | 每日 04:17 `pg_dump -Fc` → `/home/respark/backups`（700 respark），保留最新 3 份；切換 Caddy 前先備份 Caddyfile |

**SSH 以外的公網暴露**：僅 Caddy 443（HTTP/HTTPS/WSS），其餘服務全部只監聽 127.0.0.1。

---

## 十二、時程

| 階段 | 預計時間 | 現況 |
|---|---|---|
| 軟體安裝 | 30 分鐘 | ✅ 2026-10-15 完成（PG18.6／Redis8.0.5／Mosquitto2.0.22／python3-venv） |
| 資料庫建立 | 10 分鐘 | ✅ 完成（DB+角色+每日備份） |
| venv 與套件 | — | ✅ 完成（22 套件，實測 import OK） |
| 服務部署 | 15 分鐘 | ⏳ 待後端交付（service 已改好但 disabled） |
| 測試驗證 | 15 分鐘 | ⏳ 待後端交付（含 WS 端到端＋CF 100s 測試） |
| **總計** | 約 1 小時 | 基礎設施 0 剩餘工作 |

---

## 十三、維護 agent 已完成的安裝（2026-10-15）

> 全部在 VPS `sydney`（Ubuntu 26.04.1）實作並實測，指令與輸出可向 維護 agent 索取。

**已安裝**：`postgresql-18`(18.6)、`redis-server`(8.0.5)、`mosquitto`(2.0.22)、`mosquitto-clients`、`python3-venv`
**已建立**：
- PG：角色 `respark` + 資料庫 `respark`（owner），只聽 127.0.0.1
- Redis：`/etc/redis/users.acl`（`default` 與 `respark`），respark 限 `respark:*`
- Mosquitto：`/etc/mosquitto/conf.d/respark.conf` + `respark.passwd`（使用者 `respark_bridge`）+ `respark.acl`
- venv：`/home/respark/app/venv`（22 套件）＋ `/home/respark/app/requirements.txt`
- 備份：`/usr/local/bin/respark-backup.sh` + `/etc/cron.d/respark-backup`（每日 04:17，保留 3 份）
- 服務：`/etc/systemd/system/respark.service`（FastAPI 版，語法已驗，**目前 disabled**）
- 靜態目錄：`/home/respark/app/web`（755）；`caddy` 已加入 `respark` 群組

**憑證位置**：`/home/respark/.creds/infra.env`（**600 respark**；root 另有備份 `/root/respark-infra-secrets.bak`）。
內容含 `DATABASE_URL`／`REDIS_URL`／`MQTT_*`。**密碼不進文件、不進聊天。**

**尚未執行（等 Lenna 交付）**：啟用 `respark.service`、Caddy 由佔位頁切換為正式設定、WS 端到端驗收。

---

## 十四、聯絡

- **專案負責人**：Lenna
- **VPS 管理**：維護 agent
- **擁有者**：Owner Lin

---

*本文件由 Lenna 自動生成，如有疑問請聯絡 Lenna。*

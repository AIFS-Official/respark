# ReSpark — 系統架構（ARCHITECTURE.md）

> 專案：ReSpark ｜ 文件版本：**v0.1** ｜ 日期：2026-10-14 ｜ 作者：Lenna（專案負責人）
> 上層文件：`../DESIGN.md` §3、`../PROJECT-MEMORY.md` §4 ｜ 相關：`./P0-TEST-PLAN.md`、`./AGENT-GATEWAY-PLAN.md`、`./RISK-REGISTER.md`
> 標記規則：`【已證實】`＝有實測／社群已驗證；`【推測】`＝合理但未驗證；`【待驗證】`＝必須實測才能確定。

---

## 0. 這份文件回答什麼

`DESIGN.md` §3 給了三層架構的形狀。本文件把它落成**可施工的規格**：

1. **§2 元件與部署**（誰跑在哪、用什麼身分、佔多少資源）
2. **§3 資料流與時序**（一筆遙測從電池到畫面的完整路徑）
3. **§4 Hub 的 MQTT topic 樹與 ACL**
4. **§5 Agent ↔ Hub 訊息格式**（遙測上行、控制下行、命令應答）
5. **§6 REST API 端點清單**
6. **§7 PostgreSQL schema**（users / devices / telemetry / audit_log ＋ 輔助表）
7. **§8 mTLS 憑證簽發、輪替、撤銷**
8. **§9 部署與隔離**（systemd unit、Caddy site block、Tailscale）
9. **§10 未定案與不確定點**（誠實清單）

---

## 1. 設計原則（違反即回退設計）

| # | 原則 | 為什麼 |
|---|---|---|
| P1 | **憑證零知識** | gateway 密碼與 `we2.mqtt.*` 只存在用戶家端 Agent。雲端被入侵也拿不到任何人的電池憑證。（`../DESIGN.md` §5） |
| P2 | **出站唯一** | Agent 只做出站連線。用戶不需公網 IP、不需開埠、不需 DDNS。 |
| P3 | **控制預設關閉** | 控制功能需用戶明確勾選 + 風險告知才啟用；永不觸碰 firmware／BMS 保護參數／電芯層／併網(AS4777)。 |
| P4 | **每個寫入都回讀驗證** | 送出 → 回讀 → 比對；不符即告警並記錄前後值。 |
| P5 | **一鍵還原** | 任何接管動作都要能回到原廠 Enertek 連線。 |
| P6 | **可視化信心度** | `confirmed` / `candidate` / `derived` 在 UI 必須可區分，未確認值不得呈現為確認值。（`../reference/NOTICE.md` 規則 3） |
| P7 | **命名空間分離** | 雲端只用我們自己的 `hp/…` topic；**`Enertek/…` 永不離開用戶家中**。 |
| P8 | **服務隔離** | 獨立 user / 獨立 systemd unit / 獨立 DB；Caddy 只**新增** site block，不動既有 aisprk/neosight。 |

> **P7 特別重要**：雲端 topic 用 `hp/v1/…` 而不是沿用 `Enertek/…`。
> 理由有三：(a) 避免與原廠命名空間糾纏，法律面乾淨；(b) 我們可以自由改版（`v1`）；
> (c) 萬一未來要接第二種電池品牌，命名空間不用重做。**`Enertek/…` 是家內事實，不是雲端介面。**

---

## 2. 元件與部署

### 2.1 元件清單

| 元件 | 位置 | 語言／形態 | 身分 | 職責 |
|---|---|---|---|---|
| **gw-agent** | 用戶家端（形態 A：gateway 本體；形態 B：家端主機） | 靜態二進位或 shell + 現成工具 | 本地 | 本地 broker、DNAT、上行遙測、下行控制、憑證保管 |
| **hub** | 悉尼 VPS | MQTT broker over TLS（mTLS 客戶端憑證） | `respark-hub` | 終止 Agent 連線、驗證憑證、路由訊息 |
| **api** | 悉尼 VPS | FastAPI（uvicorn, systemd） | `respark-api` | 註冊／登入／裝置／歷史／控制授權／簽發憑證 |
| **web** | 悉尼 VPS | PWA（靜態檔，由 Caddy 直送） | — | 車主控制台 |
| **db** | 悉尼 VPS | PostgreSQL 16（本機 socket） | `postgres` | 使用者、裝置、遙測、稽核 |
| **decoder** | 悉尼 VPS | Python 模組（純函式，庫） | — | frame → 欄位 → 工程值（沿用 MIT register map） |
| **Caddy** | 悉尼 VPS | 既有 | 既有 | 反向代理；**只新增 site block** |

### 2.2 家端 Agent 的兩種形態（與 `AGENT-GATEWAY-PLAN.md` 對應）

| 形態 | Agent 跑在哪 | 本地 broker 跑在哪 | 何時用 |
|---|---|---|---|
| **A（首選）** | 電池的 OpenWrt gateway 本體 | gateway 本體（或 Agent 自帶的極簡 broker） | flash／RAM 足夠時 |
| **B（退路）** | 用戶家端一台常開主機 | 該主機 | flash 不足／`/tmp` noexec／opkg 不可用 |

> 兩形態的**雲端介面完全相同**（同一組 topic、同一組訊息格式、同一套憑證流程）。
> 這是刻意的：形態選擇不應該影響雲端任何一行程式。**這也是為什麼 P0 可以先做 A 的唯讀部分。**

### 2.3 資源預估（悉尼 VPS）

VPS 現況【已證實，2026-10-14】：2 vCPU、RAM 3.7 GiB（可用約 2.8 GiB）、磁碟剩約 16 G、無 Docker。

| 元件 | RAM（估計） | 磁碟（估計） | 備註 |
|---|---|---|---|
| hub（mosquitto/emqx） | 20–60 MiB | < 50 MiB | 低用戶數下極輕 |
| api（uvicorn 2 worker） | 150–300 MiB | < 100 MiB | FastAPI + asyncpg |
| PostgreSQL | 150–250 MiB | **隨遙測成長** | 見 §7.4 |
| Caddy（既有） | — | — | 只加 site block |
| **合計新增** | **約 400–700 MiB** | 見 §7.4 | 與 `DESIGN.md` §8 的評估一致 |

> 【推測】以上數字為一般規模的經驗值，**未在本 VPS 實測**。P1 部署後應以 `systemd-cgtop` 實測並回填本表。

### 2.4 網路拓撲（P0/P1：全程 Tailscale，不開公網）

```
┌─ 用戶家中 ─────────────────────────────────────────────┐
│ 電池 + OpenWrt gateway                                 │
│   │ MQTT 明文 :1884（broker 位址寫死於韌體）            │
│   ▼                                                    │
│ iptables -t nat OUTPUT DNAT → 127.0.0.1:1885（形態A）   │
│                              → <agent-host>:1885（B）   │
│ ┌─ gw-agent ─────────────────────────────────┐          │
│ │ 本地 broker（明文，僅 loopback/區網）       │          │
│ │ 遙測解碼（register map）                    │          │
│ │ 憑證：/etc/respark/agent.crt|key（600）    │          │
│ │ 憑證保管：/etc/respark/gw.json（600）      │          │
│ └───────────────┬────────────────────────────┘          │
└─────────────────┼───────────────────────────────────────┘
                  │ 出站 mTLS 8883（P0/P1 走 Tailscale 100.x）
┌─ 悉尼 VPS ───────▼──────────────────────────────────────┐
│ Caddy（既有 80/443 + 新 site block）                     │
│  ├─ /            → web（PWA 靜態）                       │
│  ├─ /api/*       → 127.0.0.1:8100（api）                 │
│  └─ /ws/*        → 127.0.0.1:8100（WebSocket 即時推播）   │
│ hub  :8883（MQTT over TLS，要求客戶端憑證）               │
│ api  :8100（FastAPI，只聽 127.0.0.1）                     │
│ db   :5432（只聽 unix socket / 127.0.0.1）                │
└─────────────────────────────────────────────────────────┘
```

> **P0/P1 不開公網**：以上所有位址都在 Tailscale（`100.x`）內。
> Caddy 的 site block 在 P0/P1 用**內部名稱**（例如 `respark.tail<tailnet>.ts.net` 或純 IP + `tls internal`），
> **不買網域**。P2 才換成公開網域 + 公網 mTLS（見 §8.7）。
> 【待驗證】Tailscale 是否允許 `ts.net` 名稱直接用於 Caddy 自動 TLS，或需 `tailscale cert`；部署時確認。

---

## 3. 資料流與時序

### 3.1 上行：一筆遙測從電池到畫面

```
電池 ──MQTT 明文──▶ 本地 broker ──▶ gw-agent 解碼器
                                      │
                                      │ ① 累積成 batch（預設 5 秒或 50 筆）
                                      ▼
                              hp/v1/agent/<device_id>/up/telemetry
                                      │ mTLS 8883
                                      ▼
                                    hub
                                      │ ② 驗證憑證 CN == <device_id>，且 topic 與 CN 相符
                                      ▼
                                 ingest worker（api 的內建背景任務）
                                      │ ③ 驗證 payload schema → 解碼 → 寫 DB
                                      │ ④ 寫 audit_log（遙測不需逐筆稽核，只記流量）
                                      ▼
                              PostgreSQL（telemetry 分區表）
                                      │ ⑤ 觸發 WebSocket 推播
                                      ▼
                              web（PWA）即時更新
```

**冪等性**：每筆遙測帶 `seq`（單調遞增）與 `ts`（裝置時間）。
ingest 以 `(device_id, seq)` 做 `ON CONFLICT DO NOTHING` → 重送不會重複入庫。

### 3.2 下行：一筆控制命令

```
web ──HTTPS──▶ api  POST /api/v1/devices/{id}/control
                 │ ① 授權檢查：session 有效？user 擁有該 device？控制已啟用？
                 │ ② 白名單檢查：field 在允許清單？值在範圍內？（§5.3）
                 │ ③ 寫 control_commands（state=pending）＋ audit_log
                 │ ④ 產生 cmd_id（ULID），publish 到 hub
                 ▼
        hp/v1/agent/<device_id>/down/control
                 │ mTLS（hub → agent 是同一條連線的下行）
                 ▼
              gw-agent
                 │ ⑤ 用本地 broker 的「客戶端登入」把命令送進電池
                 │    （topic: Enertek/<serial>/…，僅在家內）
                 │ ⑥ 等待電池回讀（write-back verification）
                 │ ⑦ 回報結果 → hp/v1/agent/<device_id>/up/ack
                 ▼
              hub → api → 更新 control_commands（state=confirmed/failed）
                       ＋ audit_log（含前後值）
                 ▼
        web（WebSocket 推播結果給使用者）
```

**超時**：若 30 秒內沒有 ack，api 將 `control_commands.state` 標為 `timeout`，
並在 UI 顯示「未確認」——**絕不顯示為成功**。

### 3.3 註冊與配對時序（P2 完整版；P1 手動）

```
1. 用戶在 web 註冊（email + 密碼）              → users 建列
2. 用戶在 web 建立「裝置配對」                  → pairing_codes 產生一次性配對碼（TTL 15 分）
3. 用戶在自家電腦執行安裝腳本（帶配對碼）
4. gw-agent 首次啟動 → 掃區網找 gateway（主機名含 Homepower）
5. Agent 驗證 gateway 登入頁（homepower/123456）
   ├─ 若仍是預設密碼 → **強制要求用戶先改密碼**（紅線 5）
   └─ 通過後 → 讀 uci show we2、抓 topic serial
6. Agent 以配對碼向 api 換取 per-device mTLS 憑證（§8.3）
7. Agent 起本地 broker + 下 DNAT + reboot gateway
8. Agent 開始上行遙測 → web 出現即時數據
9. 控制功能：預設關閉；用戶勾選並接受風險告知後才啟用
```

> **P1 例外**：只有擁有者一台電池，第 2–3 步可省略，憑證由 維護 agent 手動簽發（§8.3 的 CLI 路徑）。

---

## 4. Hub 的 MQTT topic 樹與 ACL

### 4.1 Topic 樹

```
hp/                                     ← 我們自己的命名空間（不含 "Energizer"）
└── v1/
    ├── agent/
    │   └── <device_id>/                ← device_id = ULID 或 UUIDv7（雲端產生，非電池序號）
    │       ├── up/                     ← Agent → 雲端（Agent 只能 publish 這個子樹）
    │       │   ├── telemetry           ← 遙測批次
    │       │   ├── status              ← 連線／健康／版本／接管狀態
    │       │   ├── ack                 ← 控制命令的結果
    │       │   ├── event               ← 告警與一次性事件（開機、還原、錯誤）
    │       │   └── hello               ← 上線握手（含協定版本）
    │       └── down/                   ← 雲端 → Agent（Agent 只能 subscribe 這個子樹）
    │           ├── control             ← 控制命令
    │           ├── config              ← 設定下發（輪詢間隔、批次大小…）
    │           └── otacert             ← 憑證輪替（§8.5）
    └── server/                         ← 僅雲端內部使用（不給 Agent 權限）
        └── <device_id>/presence        ← hub 自己的 last-will／上線通知
```

**命名規則**
- `device_id`：**雲端產生**的 ULID（26 字元 Crockford base32）或 UUIDv7。
  **不使用**電池序號、topic serial、MAC、email —— 那些都是可關聯的識別資訊。
  【已證實，社群】topic serial（`Enertek/<10 位數字>`）**不是**機身序號，但仍是穩定的裝置識別碼，
  故**永不**作為雲端 topic 的一部分。
- topic 全小寫、分隔用 `/`、層級固定。**不接受**使用者輸入直接進 topic（防 topic injection）。

### 4.2 ACL（hub 端）

hub 是 **mTLS + ACL 雙重**：

```conf
# --- 每個 Agent 的身分：username = device_id（由憑證 CN 綁定）---
user <device_id>
topic write   hp/v1/agent/<device_id>/up/#
topic read    hp/v1/agent/<device_id>/down/#

# --- 內部服務身分（api 的 ingest worker / publisher）---
user respark-api
topic read    hp/v1/agent/+/up/#
topic write   hp/v1/agent/+/down/#
topic read    hp/v1/server/#

# --- 預設拒絕 ---
# 沒有 catch-all allow；未列出的身分一律拒絕。
```

**關鍵設計**：`<device_id>` 由 **TLS 憑證的 CN** 決定，**不由 MQTT 的 username 欄位決定**。
mqtt broker 需設定「以憑證 CN 覆寫 username」。
【待驗證】mosquitto 對 `use_identity_as_username` 的支援與行為需在 P1 實測；
若不支援，退路是 api 在 ingest 時**再驗一次**「訊息 topic 的 device_id 是否等於憑證 CN 對應的 device」，
不符即丟棄並記錄（見 §10 未定案 U4）。

### 4.3 保留訊息與 last-will

- `hp/v1/agent/<device_id>/up/status`：Agent 設為 **retained**，讓 web 一開就能看到最後狀態。
- Agent 的 MQTT **last-will** 設為 `{"online":false}` 到 `hp/v1/server/<device_id>/presence`
  （或 `up/status` 的 offline 版本）→ 電池／Agent 掉線可即時反映。
- **telemetry 不 retained**（會讓新訂閱者收到過期數據）。

---

## 5. Agent ↔ Hub 訊息格式

### 5.1 共同信封（Envelope）

所有訊息都是 **JSON（UTF-8）**，共用信封：

```json
{
  "v": 1,                          // 協定版本（整數）
  "type": "telemetry",             // 訊息類型
  "device_id": "01JAV3K9...",      // 必須等於 topic 內的 device_id
  "seq": 12345,                    // 單調遞增序號（每個 device 獨立）
  "ts": "2026-10-14T03:21:07Z",    // 產生時間（UTC, RFC3339）
  "payload": { }
}
```

**規則**
- 未知欄位必須被**忽略**（向前相容）。
- 未知 `v` 必須被**拒絕並記錄**（不猜）。
- `seq` 只用於冪等與偵測缺口，**不用於排序顯示**（顯示一律用 `ts`）。
- payload 大小上限 **64 KiB**；超過要分批。若單筆超限，Agent 必須丟棄並上報 `event`。

### 5.2 上行訊息

#### 5.2.1 `hello`（上線握手）

```json
{
  "v": 1, "type": "hello", "device_id": "01JAV3K9...", "seq": 1,
  "ts": "2026-10-14T03:20:00Z",
  "payload": {
    "agent_version": "0.1.0",
    "form_factor": "gateway",          // "gateway"（形態A）| "host"（形態B）
    "proto_version": 1,
    "capabilities": {
      "telemetry": true,
      "control": false,                 // 控制預設關閉
      "sources": ["ssh_log", "mqtt"]    // 這台機器實際可用的資料來源
    },
    "device_info": {
      "model": "hp6",                   // 機型代號（對應 registers.yaml 的 models[].id）
      "gateway_model": "weclouds wegw7628",
      "openwrt": "19.07.x",
      "arch": "mipsel",
      "flash_free_kb": 2048
    },
    "clock_offset_s": 0                 // 裝置時鐘與 UTC 的差（僅供診斷）
  }
}
```

#### 5.2.2 `telemetry`（遙測批次）

```json
{
  "v": 1, "type": "telemetry", "device_id": "01JAV3K9...", "seq": 12345,
  "ts": "2026-10-14T03:21:07Z",
  "payload": {
    "source": "ssh_log",                // "ssh_log" | "mqtt"
    "samples": [
      {
        "ts": "2026-10-14T03:21:05Z",
        "values": {
          "battery_soc_pct":        {"value": 46,   "confidence": "confirmed"},
          "battery_voltage_v":      {"value": 51.8, "confidence": "confirmed"},
          "battery_charge_w":       {"value": 717,  "confidence": "confirmed"},
          "battery_discharge_w":    {"value": 0,    "confidence": "confirmed"},
          "solar_pv_w":             {"value": 3120, "confidence": "confirmed"},
          "grid_import_w":          {"value": 0,    "confidence": "confirmed"},
          "grid_export_w":          {"value": 980,  "confidence": "confirmed"},
          "battery_soh_pct":        {"value": 100,  "confidence": "candidate"},
          "temp_1_c":               {"value": 21,   "confidence": "candidate"}
        },
        "derived": {
          "battery_power_w":  -717,
          "grid_power_w":     -980,
          "house_load_w":     1443
        },
        "device_clock": "2026-10-14 15:21:05",   // 裝置本地時間（未做 DST）
        "raw_crc_ok": true
      }
    ],
    "stats": { "frames_seen": 60, "frames_bad_crc": 2, "window_s": 5 }
  }
}
```

**關鍵設計**
- **`confidence` 跟著每個值走**，不是只存在 register map 裡。
  → 這樣 UI 才能逐值標示「未確認」，符合 P6 與 `NOTICE.md` 規則 3。
- `raw_crc_ok` 與 `stats` 讓雲端能區分「電池沒資料」與「資料壞掉」。
- **`derived` 在 Agent 端算**（公式來自 `registers.yaml` 的 `derived:` 區塊），雲端只存不算
  → 保證同一份 register map 是唯一計算來源。
- 每個 sample 的 `ts` 用**裝置時鐘轉 UTC**（Agent 知道 `clock_offset_s`），
  但同時保留 `device_clock` 原字串供稽核。

#### 5.2.3 `status`（狀態，retained）

```json
{
  "v": 1, "type": "status", "device_id": "01JAV3K9...", "seq": 200,
  "ts": "2026-10-14T03:21:10Z",
  "payload": {
    "online": true,
    "takeover": {
      "state": "active",             // "none" | "active" | "reverting"
      "rule_present": true,
      "broker_target": "127.0.0.1:1885",
      "since": "2026-10-14T02:55:00Z"
    },
    "control_enabled": false,
    "last_telemetry_ts": "2026-10-14T03:21:07Z",
    "gateway_reachable": true,
    "warnings": []
  }
}
```

#### 5.2.4 `ack`（控制命令結果）

```json
{
  "v": 1, "type": "ack", "device_id": "01JAV3K9...", "seq": 201,
  "ts": "2026-10-14T03:22:00Z",
  "payload": {
    "cmd_id": "01JAV3KBXYZ...",
    "result": "confirmed",            // "confirmed" | "rejected" | "failed" | "timeout"
    "field": "application_mode",
    "requested": 32,
    "readback": 32,                   // 回讀值（P4 紅線）
    "before": 0,
    "elapsed_ms": 1840,
    "error": null
  }
}
```

#### 5.2.5 `event`（事件與告警）

```json
{
  "v": 1, "type": "event", "device_id": "01JAV3K9...", "seq": 202,
  "ts": "2026-10-14T03:23:00Z",
  "payload": {
    "level": "warn",                  // "info" | "warn" | "error"
    "code": "gateway_unreachable",
    "message": "gateway did not answer on the management page",
    "detail": { "for_s": 90 }
  }
}
```

建議事件碼（初版）：

| code | level | 意義 | 對應動作 |
|---|---|---|---|
| `agent_started` | info | Agent 啟動 | — |
| `takeover_applied` | info | DNAT 規則已套用 | — |
| `takeover_reverted` | info | 已還原回 Enertek | — |
| `gateway_unreachable` | warn | gateway 連不上 | 連續 10 分 → error |
| `default_password` | warn | gateway 仍為預設密碼 | **紅線 5：UI 強制提示** |
| `bad_crc_ratio` | warn | 壞 frame 比例過高 | 提示 gateway 可能重啟中 |
| `telemetry_stalled` | warn | 超過 N 分鐘沒新資料 | — |
| `control_failed` | error | 控制寫入或回讀失敗 | 記錄前後值 |
| `flash_low` | warn | gateway flash 剩餘 < 1 MB | 建議改用形態 B |

### 5.3 下行訊息

#### 5.3.1 `control`（控制命令）

```json
{
  "v": 1, "type": "control", "device_id": "01JAV3K9...",
  "cmd_id": "01JAV3KBXYZ...",
  "ts": "2026-10-14T03:21:55Z",
  "payload": {
    "field": "application_mode",
    "value": 32,
    "expect_readback": 32,
    "issued_by": "user:01JAV...",     // 稽核用（雲端已驗證）
    "reason": "web:control_form"
  }
}
```

**控制白名單（唯一允許的欄位，其餘一律拒絕）**

| field | 型別／範圍 | 對應 register | 說明 |
|---|---|---|---|
| `application_mode` | enum：0 / 1 / 2（自動／半自動／手動） | — | 【待驗證】半自動／手動的實際碼值未在 `registers.yaml` 確認；已知 0=Automatic、32=Grid charge（後者是運作模式，不是應用模式） |
| `max_soc_pct` | 0–100 | — | 充電上限 |
| `reserve_on_grid_pct` | 0–100 | — | 併網時放電下限 |
| `reserve_off_grid_pct` | 0–100 | — | 離網時放電下限 |
| `excess_generation_charge` | bool | — | 多餘發電轉充電 |
| `schedule` | 結構化（見下） | — | 週排程（**整份取代**，語意同社群） |

> **永不允許**：firmware 相關、BMS 保護參數、電芯層設定、併網/AS4777 參數、
> 任何不在上表的 register 寫入。Agent **必須**再做一次白名單檢查（不信任雲端）。

`schedule` 結構（對應社群語意）：

```json
{
  "field": "schedule",
  "value": {
    "windows": [
      { "kind": "grid_charge",    "start": "02:00", "end": "04:00",
        "power_pct": 60, "days": ["mon","tue","wed","thu","fri"] },
      { "kind": "solar_charge",   "start": "09:00", "end": "15:00",
        "power_pct": 100, "days": ["sat","sun"] },
      { "kind": "discharge",      "start": "17:00", "end": "21:00",
        "power_pct": 80, "days": ["mon","tue","wed","thu","fri","sat","sun"] }
    ],
    "replace_all": true
  }
}
```

> **時區陷阱【已證實，社群】**：電池用自己的時鐘跑排程，而該時鐘**不隨日光節約調整**。
> 因此雲端必須讀裝置時鐘、算出與真實時間的偏移，在每次 DST 切換後**重寫排程**。
> （社群做法：Home Assistant 代為處理。我們的 Agent 要複製這個行為，見 §10 U7。）

#### 5.3.2 `config`（設定下發）

```json
{
  "v": 1, "type": "config", "device_id": "01JAV3K9...",
  "ts": "2026-10-14T03:25:00Z",
  "payload": {
    "batch_interval_s": 5,
    "batch_max_samples": 50,
    "control_enabled": false,
    "poll_interval_s": 10
  }
}
```

#### 5.3.3 `otacert`（憑證輪替）

見 §8.5。

### 5.4 錯誤與重試政策

| 情境 | 行為 |
|---|---|
| hub 不可達 | Agent 本地**環形緩衝**（RAM，上限例如 10,000 samples 或 30 分鐘），恢復後補送 |
| 緩衝滿 | 丟最舊的，並上報 `event: telemetry_stalled` |
| `seq` 缺口 | 雲端記錄 `gap` 但不報錯（可能是被丟棄的壞 frame） |
| 命令超時（30 s） | 標 `timeout`，**不重送**（避免重複寫入鋰電池） |
| 命令被拒 | 標 `rejected`，記錄原因，回報 UI |
| 憑證過期 | Agent 無法連線 → 必須走 §8.5 的輪替路徑（**不能**自動信任） |

> **為什麼命令超時不重送**：寫入是**有副作用的**。重送可能造成重複套用排程。
> 寧可讓使用者看到「未確認」，也不要盲寫。使用者可以手動再送一次。

---

## 6. REST API 端點清單

**Base**：`/api/v1` ｜ **認證**：`Authorization: Bearer <JWT>`（access 15 分 + refresh 30 天，refresh 存 DB 可撤銷）
**格式**：request/response 皆 JSON；錯誤一律 `{"error": {"code": "...", "message": "...", "detail": {...}}}`

### 6.1 認證與帳號

| Method | Path | 說明 | 備註 |
|---|---|---|---|
| POST | `/auth/register` | 註冊（email + 密碼） | 密碼 Argon2id；email 驗證信 |
| POST | `/auth/login` | 登入 → access + refresh | 速率限制 |
| POST | `/auth/refresh` | 換 access token | refresh 輪替（rotation） |
| POST | `/auth/logout` | 撤銷 refresh | |
| POST | `/auth/verify-email` | 驗證 email | token TTL 24 h |
| POST | `/auth/password/reset` | 寄重設信 | 永遠回 200（防列舉） |
| POST | `/auth/password/reset/confirm` | 完成重設 | 重設後撤銷所有 session |
| GET | `/me` | 目前使用者 | |
| PATCH | `/me` | 改顯示名／通知偏好 | |
| DELETE | `/me` | 刪帳號（GDPR/Privacy Act） | 見 §7.6 刪除策略 |

### 6.2 裝置與配對

| Method | Path | 說明 | 備註 |
|---|---|---|---|
| GET | `/devices` | 列出我的裝置 | 只回自己的（row-level） |
| POST | `/devices/pairing-codes` | 產生一次性配對碼 | TTL 15 分，單次使用 |
| POST | `/devices/claim` | Agent 用配對碼換憑證 | §8.3；**只能呼叫一次** |
| GET | `/devices/{id}` | 裝置詳情（含 status） | |
| PATCH | `/devices/{id}` | 改裝置暱稱 | |
| DELETE | `/devices/{id}` | 解除綁定 | 撤銷憑證 + 刪遙測 |
| GET | `/devices/{id}/status` | 連線／接管／控制狀態 | 對應 `status` 訊息 |
| POST | `/devices/{id}/control/enable` | **啟用控制**（需明確同意） | 寫 audit_log；需再次確認 |
| POST | `/devices/{id}/control/disable` | 關閉控制 | |
| POST | `/devices/{id}/revert` | **要求還原回 Enertek**（一鍵還原） | 下 `control` 的 `action: revert` |
| POST | `/devices/{id}/cert/rotate` | 要求輪替憑證 | §8.5 |

### 6.3 遙測與歷史

| Method | Path | 說明 | 備註 |
|---|---|---|---|
| GET | `/devices/{id}/telemetry/latest` | 最新一筆（含 confidence） | 從記憶體快取或 DB |
| GET | `/devices/{id}/telemetry?from=&to=&fields=&bucket=` | 歷史查詢 | `bucket` = `raw`/`1m`/`5m`/`1h` |
| GET | `/devices/{id}/energy/daily?from=&to=` | 每日能量彙總 | 用 `daily_*` 累計器 |
| GET | `/devices/{id}/events?level=&from=&to=` | 事件／告警 | |
| GET | `/devices/{id}/commands?from=&to=` | 控制命令歷史 | 含前後值 |
| WS | `/ws/devices/{id}` | 即時推播 | 遙測、狀態、命令結果 |

### 6.4 內部（不經 Caddy，只聽 127.0.0.1）

| Method | Path | 說明 |
|---|---|---|
| POST | `/internal/ingest` | hub → api 的訊息注入（或 api 直接訂 hub） |
| GET | `/internal/health` | 健康檢查（systemd watchdog 用） |
| POST | `/internal/certs/issue` | 簽發憑證（僅本機，mTLS 內部） |
| GET | `/internal/metrics` | Prometheus 指標（可選） |

### 6.5 速率限制與配額

| 端點群 | 限制 |
|---|---|
| `/auth/login`、`/auth/register` | 5 次／分／IP，20 次／時／帳號 |
| `/auth/password/reset` | 3 次／時／email |
| `/devices/*/control` | 10 次／分／device（**保護電池**） |
| `/devices/*/cert/rotate` | 3 次／日／device |
| 其他 GET | 120 次／分／user |

---

## 7. PostgreSQL schema

**版本**：PostgreSQL 16 ｜ **遷移**：Alembic（或 `sqitch`）｜ **命名**：`snake_case`、複數表名

### 7.1 `users`

```sql
CREATE TABLE users (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email           CITEXT UNIQUE NOT NULL,
  email_verified  BOOLEAN NOT NULL DEFAULT FALSE,
  password_hash   TEXT NOT NULL,              -- Argon2id
  display_name    TEXT,
  locale          TEXT NOT NULL DEFAULT 'en-NZ',
  timezone        TEXT NOT NULL DEFAULT 'Pacific/住家',
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_login_at   TIMESTAMPTZ,
  disabled_at     TIMESTAMPTZ,
  deleted_at      TIMESTAMPTZ                -- 軟刪除（保留 30 天後硬刪）
);
```

> `timezone` 是必要的：排程／日彙總要用**使用者當地時間**，
> 而電池時鐘不做 DST（§5.3.1）→ 雲端必須自己算。

### 7.2 `sessions`（refresh token）

```sql
CREATE TABLE sessions (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id       UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  refresh_hash  TEXT NOT NULL,               -- SHA-256(refresh token)
  user_agent    TEXT,
  ip            INET,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at    TIMESTAMPTZ NOT NULL,
  revoked_at    TIMESTAMPTZ
);
CREATE INDEX ON sessions (user_id) WHERE revoked_at IS NULL;
```

### 7.3 `devices`

```sql
CREATE TABLE devices (
  id                TEXT PRIMARY KEY,        -- ULID（26 字元），雲端產生
  user_id           UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  nickname          TEXT,
  model_id          TEXT,                    -- 對應 registers.yaml models[].id（如 'hp6'）
  gateway_model     TEXT,                    -- 'weclouds wegw7628'
  openwrt_version   TEXT,
  arch              TEXT,                    -- 'mipsel'
  form_factor       TEXT NOT NULL,           -- 'gateway' | 'host'
  agent_version     TEXT,
  control_enabled   BOOLEAN NOT NULL DEFAULT FALSE,   -- 紅線：預設關閉
  control_enabled_at TIMESTAMPTZ,
  control_consent   JSONB,                   -- 使用者同意記錄（時間、IP、版本）
  timezone          TEXT,                    -- 裝置當地時區
  clock_offset_s    INTEGER,                 -- 裝置時鐘 - UTC（供 DST 修正）
  last_seen_at      TIMESTAMPTZ,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  deleted_at        TIMESTAMPTZ
);
CREATE INDEX ON devices (user_id) WHERE deleted_at IS NULL;
CREATE INDEX ON devices (last_seen_at DESC);
```

> **注意**：本表**沒有任何** gateway 密碼、`we2.mqtt.*`、topic serial、機身序號欄位。
> 這是 P1（憑證零知識）在 schema 層的體現。**如果有一天有人想加這些欄位，先回來讀這段。**

### 7.4 `telemetry`（時序）

```sql
-- 分區表（按月），避免一開始就引入 TimescaleDB 依賴
CREATE TABLE telemetry (
  device_id     TEXT NOT NULL,
  ts            TIMESTAMPTZ NOT NULL,        -- 樣本時間（已轉 UTC）
  field         TEXT NOT NULL,               -- 欄位名（如 'battery_soc_pct'）
  value_num     DOUBLE PRECISION,
  value_text    TEXT,                        -- 枚舉型欄位用
  confidence    TEXT NOT NULL,               -- 'confirmed' | 'candidate' | 'derived'
  source        TEXT NOT NULL,               -- 'ssh_log' | 'mqtt'
  device_clock  TEXT,                        -- 裝置原始時間字串（稽核）
  ingested_at   TIMESTAMPTZ NOT NULL DEFAULT now()
) PARTITION BY RANGE (ts);

CREATE INDEX ON telemetry (device_id, field, ts DESC);
```

**為什麼是窄表（EAV-ish）而不是寬表**
- register map 會隨機型增加／變動；窄表讓新欄位**不需要 DDL**。
- `confidence` 是**逐值**屬性，寬表會變成 `battery_soc_pct_confidence` 這種爆炸。
- 查詢用 `field IN (...)` + `bucket` 聚合即可，效能靠索引與分區。

**分區與保留策略**

| 粒度 | 保留期 | 說明 |
|---|---|---|
| raw（逐筆） | **90 天** | 之後降採樣 |
| 1 分鐘聚合 | 13 個月 | `telemetry_1m`（連續聚合或排程） |
| 1 小時聚合 | 5 年 | `telemetry_1h` |
| 每日能量 | 永久（很小） | 用 `daily_*` 累計器直接存 |

**磁碟估算【推測】**：一台電池每 10 秒 1 筆 × 約 12 個欄位 ≈ 每台每天約 10 萬列 ≈ 約 10–15 MB/天/台。
90 天 ≈ 1–1.4 GB/台。**10 台用戶 ≈ 10–14 GB → 會超過 VPS 剩餘的 16 G。**
→ **P2 之前必須**：(a) 縮短 raw 保留期、(b) 只存變化顯著的欄位、(c) 或把時序外移。
本專案在 P1 只有 1 台電池，**不是問題**；但這是 P2 的硬限制，已列入 `RISK-REGISTER.md`。
**（此估算未實測，P1 部署後必須以真實資料校正。）**

### 7.5 `audit_log`

```sql
CREATE TABLE audit_log (
  id           BIGSERIAL PRIMARY KEY,
  at           TIMESTAMPTZ NOT NULL DEFAULT now(),
  actor_type   TEXT NOT NULL,        -- 'user' | 'agent' | 'system' | 'admin'
  actor_id     TEXT,                 -- user id / device id / 'system'
  device_id    TEXT,                 -- 若與裝置相關
  action       TEXT NOT NULL,        -- 'control.write' | 'device.claim' | 'cert.issue' ...
  target       TEXT,                 -- 例如 'application_mode'
  before_value JSONB,
  after_value  JSONB,
  result       TEXT NOT NULL,        -- 'ok' | 'rejected' | 'failed' | 'timeout'
  reason       TEXT,
  ip           INET,
  user_agent   TEXT,
  detail       JSONB
);
CREATE INDEX ON audit_log (device_id, at DESC);
CREATE INDEX ON audit_log (actor_id, at DESC);
CREATE INDEX ON audit_log (action, at DESC);
```

**必須寫 audit_log 的動作**
1. 所有控制寫入（含**前後值**、回讀值、結果）— 紅線 4。
2. 控制功能的**啟用／停用**（含使用者同意內容）。
3. 裝置 claim／解除綁定。
4. 憑證簽發／輪替／撤銷。
5. 接管（DNAT）套用與還原。
6. 登入失敗、密碼重設。
7. 帳號刪除。

> **`audit_log` 唯讀**：應用層只 INSERT，不 UPDATE／DELETE（避免被竄改）。
> DB 層可用 role 權限強制：api 的 DB user 對 `audit_log` 只有 INSERT + SELECT。

### 7.6 輔助表

```sql
-- 一次性配對碼
CREATE TABLE pairing_codes (
  code_hash   TEXT PRIMARY KEY,            -- SHA-256(code)
  user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at  TIMESTAMPTZ NOT NULL,        -- TTL 15 分
  used_at     TIMESTAMPTZ,
  device_id   TEXT                         -- claim 後填入
);

-- Agent 憑證生命週期
CREATE TABLE agent_certs (
  id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  device_id    TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  serial       TEXT UNIQUE NOT NULL,       -- X.509 serial（hex）
  cn           TEXT NOT NULL,              -- == device_id
  fingerprint  TEXT NOT NULL,              -- SHA-256
  not_before   TIMESTAMPTZ NOT NULL,
  not_after    TIMESTAMPTZ NOT NULL,
  issued_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  revoked_at   TIMESTAMPTZ,
  revoke_reason TEXT,
  rotated_from TEXT                        -- 前一張的 serial
);
CREATE INDEX ON agent_certs (device_id) WHERE revoked_at IS NULL;

-- 控制命令生命週期
CREATE TABLE control_commands (
  cmd_id       TEXT PRIMARY KEY,           -- ULID
  device_id    TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  user_id      UUID REFERENCES users(id),
  field        TEXT NOT NULL,
  requested    JSONB NOT NULL,
  readback     JSONB,
  before_value JSONB,
  state        TEXT NOT NULL,              -- 'pending'|'confirmed'|'rejected'|'failed'|'timeout'
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  completed_at TIMESTAMPTZ,
  error        TEXT
);
CREATE INDEX ON control_commands (device_id, created_at DESC);

-- 事件／告警
CREATE TABLE device_events (
  id         BIGSERIAL PRIMARY KEY,
  device_id  TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  at         TIMESTAMPTZ NOT NULL DEFAULT now(),
  level      TEXT NOT NULL,                -- 'info'|'warn'|'error'
  code       TEXT NOT NULL,
  message    TEXT,
  detail     JSONB,
  ack_at     TIMESTAMPTZ                   -- 使用者已讀
);
CREATE INDEX ON device_events (device_id, at DESC);

-- 最新狀態快取（避免每次查 telemetry）
CREATE TABLE device_state (
  device_id     TEXT PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE,
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  online        BOOLEAN NOT NULL DEFAULT FALSE,
  takeover_state TEXT NOT NULL DEFAULT 'none',
  values        JSONB NOT NULL DEFAULT '{}'::jsonb   -- {field: {value, confidence, ts}}
);
```

### 7.7 帳號刪除策略（Privacy Act 合規）

| 資料 | 處理 |
|---|---|
| `users` 列 | `deleted_at` 標記 → 30 天後硬刪 |
| `sessions` | 立即撤銷 |
| `agent_certs` | 立即撤銷（並更新 CRL） |
| `telemetry` | 30 天內刪除該 device 全部分區資料 |
| `audit_log` | **保留**（但 `actor_id` 去識別化為 `deleted:<hash>`）；保留期 7 年 |
| `control_commands` | 隨 device 刪除；但 audit_log 已有摘要 |

> **為什麼 audit_log 要保留**：這是安全事件調查與法律免責的依據。
> 但因為它含個資，所以去識別化 + 明確保留期 + 隱私政策告知。

---

## 8. mTLS 憑證簽發、輪替、撤銷

### 8.1 憑證體系

```
ReSpark Internal CA（離線私鑰，P0/P1 期間放在 VPS 的 root-only 目錄）
 ├── hub 伺服器憑證        CN=hub.respark.internal      SAN: DNS/IP（tailnet）
 └── per-device Agent 憑證 CN=<device_id>                僅客戶端認證
```

**P0/P1（內部測試）**：單一 CA，私鑰在 VPS 上 `/etc/respark/ca/`（`0700`，root only）。
**P2（公開）**：CA 私鑰移到**離線**機器（USB + 密碼保護），VPS 只保留**中間 CA**，且中間 CA 有簽發上限與有效期。

> 【推測】是否需要用 `step-ca` 之類的工具，或直接用 `openssl` + 腳本即可。
> P1 只有一台裝置 → **先用 openssl 腳本**（少一個依賴）；P2 再評估 `step-ca`。

### 8.2 憑證規格

| 欄位 | Agent 憑證 | hub 憑證 |
|---|---|---|
| Key | ECDSA P-256 | ECDSA P-256 |
| 簽章 | SHA-256 | SHA-256 |
| `CN` | `<device_id>` | `hub.respark.internal` |
| `SAN` | 無（不用 DNS 驗證） | DNS/IP 條目 |
| `extendedKeyUsage` | `clientAuth` | `serverAuth` |
| `keyUsage` | `digitalSignature` | `digitalSignature, keyEncipherment` |
| 有效期 | **90 天** | 90 天 |
| 私鑰儲存 | Agent 本機 `0600` | VPS `0600` |

**為什麼 90 天**：夠短以限制洩漏窗口，夠長以降低輪替失敗風險。
**為什麼用 CN 不用 SAN**：MQTT broker 的 `use_identity_as_username` 讀 CN；
且我們不需要 DNS 名稱驗證。**但要在驗證時檢查 `clientAuth` EKU**，避免拿伺服器憑證當客戶端用。

### 8.3 簽發流程（首次）

```
[P1 手動路徑]
  維護 agent 在 VPS 執行：respark-ca issue <device_id>
    → 產生 key + CSR（或直接簽）
    → 輸出 agent.crt / agent.key / ca.crt
    → 寫 agent_certs（serial, fingerprint, not_after）
  → 安全地把三個檔案交到 Agent 主機（Tailscale / 實體）
  → Agent 放到 /etc/respark/，權限 600

[P2 自動路徑]
  1. 使用者取得一次性配對碼（API: POST /devices/pairing-codes）
  2. Agent 啟動時帶配對碼 → POST /api/v1/devices/claim
       { "pairing_code": "...", "csr_pem": "-----BEGIN CERTIFICATE REQUEST-----..." }
  3. api 驗證配對碼（未過期、未使用）
  4. api 產生 device_id（ULID），簽發憑證（CN=device_id, 90 天）
  5. 回傳 { device_id, cert_pem, ca_pem }
     ← **私鑰永不離開 Agent**（CSR 流程的關鍵好處）
  6. api 寫 devices、agent_certs、audit_log('device.claim')
  7. 配對碼標記已使用
```

> **CSR 流程的意義**：私鑰在 Agent 端產生，**雲端從來沒看過任何裝置的私鑰**。
> 即使 CA 被入侵，攻擊者也只能簽新憑證（那要另外的偵測），不能直接冒充既有裝置。

### 8.4 憑證驗證（hub 端）

1. TLS 層：驗證簽章鏈到 CA、檢查 `not_before`/`not_after`、檢查 `clientAuth` EKU。
2. 檢查 `serial` **不在撤銷清單**（§8.6）。
3. 檢查 `CN` 對應的 device **存在且未刪除、未停用**。
4. 以 `CN` 作為 MQTT username（覆寫客戶端自報的 username）。
5. ACL 限制該身分只能碰 `hp/v1/agent/<CN>/#`。

> **第 4 步是整個安全模型的樞紐**。若 broker 不支援以 CN 覆寫 username，
> 我們必須在應用層補一次「topic 的 device_id 是否等於憑證 CN」的檢查（§10 U4）。

### 8.5 輪替流程

```
T-21 天：api 排程檢查 → 將到期的憑證列成「待輪替」
         → 下發 hp/v1/agent/<id>/down/otacert
             { "action": "prepare", "ca_pem": "..." }   # 只給 CA，不給私鑰
T-21 天：Agent 產生新 key + CSR → 用「現有憑證」的 mTLS 連線呼叫
         POST /api/v1/devices/{id}/cert/rotate
             { "csr_pem": "..." }
         → api 簽發新憑證（CN 不變、新 serial）
         → 寫 agent_certs（rotated_from = 舊 serial）
T-21 天：Agent 原子替換檔案（先寫 .new，再 rename），重新載入 TLS 連線
T-14 天：api 確認新憑證已在使用（last_seen 的 serial 更新）→ 標記舊憑證
T-7  天：舊憑證加入撤銷清單
T-0     ：舊憑證過期（自然失效）
```

**若 Agent 在 T-0 前沒完成輪替**（例如用戶主機長期關機）：
- Agent 下次上線時憑證已過期 → **無法建立 mTLS** → 這是刻意的（不能自動信任過期憑證）。
- 使用者需重新配對（新配對碼）→ UI 要提供清楚的「重新連線」流程。
- 【待驗證】是否提供更長的寬限期（例如過期後 30 天內可用舊憑證做**僅限輪替**的連線）。
  → **這是 §10 的未定案項 U5**，P2 前必須決定。

### 8.6 撤銷

| 方式 | 使用時機 |
|---|---|
| **CRL**（憑證撤銷清單） | 主要機制。api 產生 CRL，hub 每次驗證時查記憶體中的 CRL（api 變更時推送） |
| **DB 檢查** | 每次連線時查 `agent_certs.revoked_at`（快取 60 秒） |

**撤銷觸發**：
1. 使用者解除裝置綁定／刪帳號。
2. 偵測到可疑活動（同一 device 多來源連線、異常命令頻率）。
3. 憑證輪替完成後舊憑證退役。
4. 管理員手動撤銷。

> **為什麼不只靠 DB 檢查**：DB 查詢在 hub 的熱路徑上。CRL 可以放記憶體（每秒重載），
> DB 檢查只作第二層。兩者不一致時**以「已撤銷」為準**（fail closed）。

### 8.7 P2 公網化時的變更

| 項目 | P0/P1（Tailscale） | P2（公網） |
|---|---|---|
| 網域 | 無（`tls internal` 或 tailnet 名稱） | 購買（**不含 "Energizer"**） |
| Caddy | 內部 site block | 公開 site block + ACME |
| hub 埠 | 8883（只在 tailnet） | 8883（公網，**必須** mTLS） |
| CA | VPS 本機 | 離線根 CA + VPS 中間 CA |
| 速率限制 | 寬鬆 | 嚴格（fail2ban / CrowdSec） |
| 監控 | 基本 | 告警 + 異常偵測 |

> **P2 的紅線**：**1883（明文）永不對外**。Agent 對 hub 一律 mTLS。

---

## 9. 部署與隔離

### 9.1 systemd units（比照 AiSprk / NeoSight 模式，**不用 Docker**）

```ini
# /etc/systemd/system/respark-api.service
[Unit]
Description=ReSpark API
After=network-online.target postgresql.service
Wants=network-online.target

[Service]
Type=notify
User=respark-api
Group=respark-api
WorkingDirectory=/srv/respark/api
EnvironmentFile=/etc/respark/api.env
ExecStart=/srv/respark/api/.venv/bin/uvicorn app.main:app \
  --host 127.0.0.1 --port 8100 --workers 2
Restart=on-failure
RestartSec=5
# 硬化
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/srv/respark/api/var
# 註：api.env 內含 DB 密碼與 JWT 金鑰，權限 600，owner respark-api

[Install]
WantedBy=multi-user.target
```

```ini
# /etc/systemd/system/respark-hub.service
[Unit]
Description=ReSpark MQTT Hub (mTLS)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=respark-hub
Group=respark-hub
ExecStart=/usr/sbin/mosquitto -c /etc/respark/hub/mosquitto.conf
Restart=on-failure
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=/var/lib/respark-hub

[Install]
WantedBy=multi-user.target
```

**獨立性檢查表**
- [ ] 獨立 Linux user：`respark-api`、`respark-hub`
- [ ] 獨立資料庫：`respark`（獨立 DB user，只擁有自己的 schema）
- [ ] 獨立目錄：`/srv/respark/`、`/etc/respark/`、`/var/lib/respark-hub/`
- [ ] 獨立日誌：`journalctl -u respark-*`
- [ ] **不動**既有：Caddy 設定檔只**追加**、next-server 完全不碰

### 9.2 Caddy site block（P0/P1）

```caddyfile
# 追加到既有 Caddyfile 的**最後**（不改既有 site block）
respark.internal {
    tls internal

    handle /api/* {
        reverse_proxy 127.0.0.1:8100
    }
    handle /ws/* {
        reverse_proxy 127.0.0.1:8100
    }
    handle {
        root * /srv/respark/web
        try_files {path} /index.html      # PWA
        file_server
    }
    encode zstd gzip
}
```

> ⚠️ **修改 Caddy 設定前必須**：`caddy validate --config /etc/caddy/Caddyfile` →
> 通過才 `systemctl reload caddy`（**reload 不是 restart**，避免中斷既有服務）。
> 這是動既有服務的唯一允許動作，且必須 維護 agent 執行。

### 9.3 hub 設定（mosquitto，P0/P1）

```conf
# /etc/respark/hub/mosquitto.conf
listener 8883
cafile   /etc/respark/hub/ca.crt
certfile /etc/respark/hub/hub.crt
keyfile  /etc/respark/hub/hub.key
require_certificate true
use_identity_as_username true      # ← 關鍵：以憑證 CN 當 username
tls_version tlsv1.2

allow_anonymous false
acl_file /etc/respark/hub/acl

persistence true
persistence_location /var/lib/respark-hub/
log_dest journal
max_queued_messages 1000
message_size_limit 65536           # 對應 §5.1 的 64 KiB
```

> 【待驗證】`use_identity_as_username` 在 mosquitto 2.x 的實際行為（是否含 SAN、是否可用 CN）
> 需在 P1 實測。若不適用，改為應用層驗證（§10 U4）。

### 9.4 備份

| 對象 | 頻率 | 方式 | 保留 |
|---|---|---|---|
| PostgreSQL | 每日 | `pg_dump` + WAL 歸檔（可選） | 14 天 |
| `/etc/respark/`（**不含 CA 私鑰**） | 每日 | tar → 加密 | 30 天 |
| CA 私鑰 | **手動**，離線 | 加密 USB | 永久（P2） |

> **CA 私鑰不進自動備份**。理由：自動備份的攻擊面大於它帶來的便利。

---

## 10. 未定案與不確定點（誠實清單）

| # | 項目 | 狀態 | 影響 | 何時決定 |
|---|---|---|---|---|
| **U1** | gateway flash／RAM 是否足夠跑形態 A | 【待驗證】 | 決定 Agent 形態 | P0 階段 2 |
| **U2** | gateway 是否能跑 MQTT broker（記憶體／套件） | 【待驗證】 | 形態 A 的可行性核心 | P0 階段 2 + `AGENT-GATEWAY-PLAN.md` |
| **U3** | 是否有 `stunnel` 可用套件（opkg 或靜態） | 【待驗證】 | 形態 A 的 TLS 外送方式 | `AGENT-GATEWAY-PLAN.md` §3 |
| **U4** | mosquitto 能否以憑證 CN 覆寫 username | 【待驗證】 | 安全模型樞紐（§8.4 第 4 步） | P1 實測 |
| **U5** | 憑證過期後的寬限／重新配對流程 | 【未定案】 | 使用者體驗與安全取捨 | P2 前 |
| **U6** | 時序資料策略：分區 vs TimescaleDB vs 不存 | 【未定案】（`DESIGN.md` §9 決策 6） | VPS 磁碟成長 | P1 部署時 |
| **U7** | 排程 DST 修正：Agent 端做還是雲端做 | 【未定案】 | 排程正確性 | P1 前 |
| **U8** | 「半自動／手動」application mode 的實際碼值 | 【待驗證】 | 控制功能可用性 | P0/P1 實測 |
| **U9** | 控制命令的實際 MQTT topic／payload 格式 | 【待驗證】 | 控制功能實作 | 需查 `reference/` 未涵蓋的社群資料或實測 |
| **U10** | 是否提供「雲端代管模式」（加密上傳憑證） | 【未定案】 | 與零知識原則衝突 | 需擁有者決策 |
| **U11** | 多用戶下的 hub 選型（mosquitto vs emqx vs nanomq） | 【未定案】 | 規模與功能 | P2 前 |
| **U12** | 遙測磁碟成長的真實數字 | 【推測】 | 是否需要外移時序 | P1 實測後校正 |

### U9 的特別說明（重要）

本文件設計了完整的**控制下行路徑與訊息格式**，但**控制命令在電池端的實際 MQTT 格式**，
在我們手上的 `reference/` 檔案中**沒有完整規格**：

- `reference/openhomepower-hass-protocol.py` 明確宣告 **READ-ONLY**
  （"It deliberately provides no way to construct a write request."）。
- `reference/openhomepower-hass-registers.yaml` 只有**讀取** register 對照。
- `reference/openhomepower-broker-*.md` 說明的是 **broker 側**（接管、ACL），不含寫入 payload。

**因此**：控制功能的**雲端／Hub／訊息格式**可以照本文件施工，
但**Agent 端的「命令 → 電池 MQTT payload」對應表是缺口**，
必須從社群 `openhomepower-hass` 的**程式碼**（未在 `reference/` 內）或實測補齊。

> **這一條必須在 P1 控制功能動工前解決**，否則會做出一條通不到電池的路徑。
> 選項：(a) 取得社群程式碼（MIT，允許使用）；(b) 從 broker 上觀察原廠 App 的控制流量；
> (c) 只做監看，控制延後到 P2。**這需要擁有者／維護 agent 決定（見 §11 待決策）。**

---

## 11. 待擁有者／維護 agent 決策

| # | 事項 | 為什麼需要決策 | 建議 |
|---|---|---|---|
| A | **控制功能是否納入 P1** | 取決於 U9 能否補齊 | 建議 **P1 先只做監看**，控制延到 P2。理由：監看已解決車主 90% 的痛點，且風險低一個量級 |
| B | **時序資料策略（U6）** | 影響 VPS 磁碟與 P2 擴充 | 建議 P1 用**分區表 + 90 天 raw**，不引入 TimescaleDB（少一個依賴） |
| C | **產品名**（不含 "Energizer"） | 影響網域、UI、憑證 | 待擁有者命名 |
| D | **hub 選型（U11）** | 影響 P2 架構 | 建議 mosquitto（輕、熟、已有社群驗證） |
| E | **憑證過期寬限（U5）** | 安全 vs 可用性 | 建議**不給寬限**，但提供清楚的重新配對流程 |

---

## 12. 出處與授權

- **register map 與 frame 解析**：`reference/openhomepower-hass-*.yaml|py`，
  來源 `github.com/seanlewis/openhomepower-hass`，**MIT**。
  本專案的解碼層沿用其規格並**獨立實作**，README 必須標註來源與 MIT 授權。
- **broker 接管／還原步驟、ACL 模式**：`reference/openhomepower-broker-*.md`，
  來源 `github.com/seanlewis/openhomepower-broker`，**MIT**。
- **不得重新逆向**；**不得修改 `reference/` 內檔案**。
- 本文件的 `hp/v1/...` topic 設計、API、schema、憑證流程為**本專案原創**。

### 版本歷史

| 版本 | 日期 | 作者 | 變更 |
|---|---|---|---|
| v0.1 | 2026-10-14 | Lenna | 初版：把 `DESIGN.md` §3 落成可施工規格（API／topic／schema／訊息格式／mTLS） |

# ReSpark — 設計文件（v0.1 草案）

> 目標：為 Energizer Homepower（Enertek HP 系列）孤兒電池提供一個**雲端託管的 Web App**，
> 讓車主自己註冊、綁定、監控與控制家中的電池，徹底脫離已停擺的 Enertek 雲端。
> 文件維護：維護 agent ｜ 建立日期：2026-10-14 ｜ 狀態：草案，待擁有者決策

---

## 1. 問題陳述（已實證）

| 項目 | 實測結果 | 日期 |
|---|---|---|
| iOS App（id 1522272436, Enertek Holdings Pty Ltd） | App Store 官方 lookup API 在 **US/GB/AU/NZ/DE 全回 0 筆**；`apps.apple.com/au/...` HTTP **404** | 2026-10-14 |
| Android App（`com.energizer.homepower.user.android`） | Google Play 頁面 HTTP **404**（已下架） | 2026-10-14 |
| 官網 `energizerhomepower.com` | DNS → <removed-ip>，連線**逾時** | 2026-10-14 |
| `portal.energizerhomepower.com` | 仍在（AWS 雪梨 <removed-ip>，nginx，網頁 build 為 2024-04-18） | 2026-10-14 |
| `api.` / `app.` / `cloud.energizerhomepower.com` | DNS **不存在** | 2026-10-14 |
| 製造商 | Enertek Holdings Pty Ltd（墨爾本），Energizer 僅品牌授權 | — |
| 監管 | CEC 於 2025-03 意圖將 HP-6M/1S/2S/3S 停權；澳洲名冊已無此機型 | — |

**結論**：App 已從兩大商店消失、雲端不穩、原廠無支援。硬體本身仍可運作，本地介面完好。

---

## 2. 硬體真相（本專案的技術基礎）

電池本體掛著一台 **OpenWrt gateway**，它就是「Homepower」在區網上的主機：

| 介面 | 位置 | 憑證 | 用途 |
|---|---|---|---|
| Web 登入頁 | `http://<電池IP>/` | `homepower` / `123456` | 檢視連線狀態、改 Wi-Fi 設定 |
| SSH | `<電池IP>:34522` | `homepower` / `123456`（`-o HostKeyAlgorithms=+ssh-rsa`） | 讀 gateway 日誌、下 iptables 規則 |
| 救援 AP | `http://10.9.8.1`（連電池自帶熱點，密碼=10 位數字網路名） | 同上 | Wi-Fi 掉線時救回 |
| MQTT 對外 | port **1884**，明文，位址**寫死於韌體** | `we2.mqtt.user` / `we2.mqtt.pwd`（`uci show we2`） | 上報遙測、接收控制 |
| Topic 命名 | `Enertek/<10位 topic serial>/#` | — | 每台電池一組命名空間 |
| 本地日誌 | `/tmp/wemonitor.log` | — | SSH 來源；多數機型可從此解碼遙測 |

**關鍵限制**：gateway 的 MQTT 客戶端**不支援 TLS**、broker 位址**不能改**。
所以「把電池直接接到公網 broker」= 明文憑證在網路上裸奔 → **不可接受**。

---

## 3. 架構（三層）

```
┌── 用戶家中 ──────────────────────────────┐
│  Energizer Homepower 電池 + OpenWrt GW    │
│        │ MQTT 明文 :1884（固定位址）       │
│        ▼                                  │
│  iptables -t nat OUTPUT DNAT → Agent:1885 │   ← 可逆、不動韌體
│  ┌─ ReSpark Agent ─┐             │
│  │ mosquitto（ACL 綁 serial）│             │
│  │ outbound MQTT over TLS ──┼──┐          │
│  └──────────────────────────┘  │          │
└─────────────────────────────────┼─────────┘
                                  │ mTLS 443（出站，免開埠、免公網 IP）
┌── 悉尼 VPS（既有，低負載）───────▼─────────┐
│  Caddy（80/443，與 aisprk/neosight 共用）  │
│   ├─ hub   : MQTT over TLS（mTLS 客戶端憑證）│
│   ├─ api   : FastAPI（註冊/登入/裝置/歷史） │
│   └─ web   : PWA（車主控制台）              │
│  資料庫：PostgreSQL（時序可先用 TimescaleDB 或分區表）│
└────────────────────────────────────────────┘
```

### 3.1 為何必須有家端 Agent

1. gateway 明文 MQTT 只可在**信任的區網**流動。
2. Agent 是唯一的加密邊界：家內明文、家外 mTLS。
3. Agent 出站連線即可，用戶**不需要公網 IP、不需要開埠、不需要 DDNS**。
4. 同一份 Agent 也能當 HA add-on 發佈，直接吃下現有 HA 用戶群。

### 3.2 Agent 三種安裝形態（依用戶能力排序）

| 形態 | 用戶需額外硬體 | 難度 | 備註 |
|---|---|---|---|
| **A. 直裝電池 gateway（首選）** | ❌ 不用 | ★★★★ | gateway = `weclouds wegw7628` / OpenWrt 19.07 / **MIPS (MT7628)**。優先用 opkg `stunnel`（~200KB）做 TLS 外送，必要時才放靜態 mipsel agent。16MB flash 是主要限制 → P0 必須實測。 |
| **B. 家端獨立執行檔** | 要一台常開主機 | ★★ | 單一靜態執行檔 + systemd/launchd，**不需要 Docker**。gateway 空間不足時的退路。 |
| **C. HA Add-on** | 要 Home Assistant | ★ | **選配**，只為吃現成 HA 車主群，非主線。 |

### 3.3 資料流

- **上行**：電池 → Agent → Hub → 解碼器（register map）→ DB → Web（SSE/WebSocket 即時推播）
- **下行**：Web → API → Hub → Agent → 電池（僅白名單欄位）
- **遙測解碼**：沿用社群 MIT 授權的 register map（`openhomepower-hass/registers.yaml`，含每欄位 confidence 等級），
  本專案獨立實作解析層並在 README 標註來源與授權。

---

## 4. 使用者旅程（新用戶）

1. 註冊帳號（email + 密碼，或 OAuth）。
2. 系統產生**一次性配對碼**與 Agent 安裝指令（帶個人 token）。
3. 用戶在家用電腦跑：`curl -fsSL https://<domain>/agent | sh`（或貼 Docker 指令）。
4. Agent 自動掃區網找 gateway（主機名含 `Homepower`）→ 驗證登入頁 → 讀 `we2.mqtt.*` 與 topic serial。
5. Agent 建立本地 broker + 下 iptables DNAT → 重啟 gateway → 確認連線。
6. Web App 出現即時數據；控制功能**預設關閉**，需用戶明確勾選並接受風險告知。
7. 一鍵「還原回 Enertek」：刪規則 + reboot。

**安全前置**：Agent 首次連上 gateway 時**強制要求用戶修改預設密碼**（`123456` 是公開知識，
等於把 gateway 送給全網），否則拒絕繼續。

---

## 5. 安全模型

- **傳輸**：家外全程 mTLS（Agent 持有 per-device 憑證，Hub 驗證 CN）。家內明文僅限區網。
- **授權**：每台電池一組 topic serial 命名空間；資料庫層 row-level 綁 user_id。
- **控制白名單**：application mode、reserve limit（on/off-grid）、SoC 上限、充放電排程。
  **永不觸碰**：firmware、BMS 保護參數、電芯層設定。
- **寫入驗證**：每筆控制指令寫入後回讀確認，不符即告警（沿用社群「write-back verification」做法）。
- **速率限制 + 稽核日誌**：所有寫入操作留痕（誰、何時、從哪、改了什麼、前後值）。
- **憑證保管（零知識原則）**：gateway 的 SSH 密碼與 `we2.mqtt.*` **永不上傳雲端**，
  只存在用戶家端的 Agent（權限 600 的本地設定檔）。雲端只持有 Agent 的 mTLS 憑證與 user↔device 對應關係。
  即使 Hub 被入侵，攻擊者也拿不到任何人的電池憑證。
  （唯一例外：用戶主動選擇「雲端代管模式」時才加密上傳，預設關閉。）
- **隔離**：Hub 與既有 aisprk/neosight 服務**完全分離**（獨立 user、獨立 systemd unit、獨立 DB、Caddy 只加 site block）。

---

## 6. 法律與品牌（必須先去風險）

1. **商標**：絕不以 "Energizer" 作產品名或網域。描述性使用（"for Energizer Homepower batteries"）可用，但需明顯標示「非官方、無關聯」。
2. **責任**：遙控鋰電池有真實風險。需 EULA + 明示「控制功能自負風險、不保證、保固失效」，
   並預設唯讀。控制功能需再次勾選確認。
3. **澳洲電氣法規**：不碰併網參數、不改 AS4777 設定；本服務只是原廠 App 的功能替代。
4. **個資**：澳洲 Privacy Act / NZ Privacy Act 要求告知蒐集範圍與保存期限；email + 用電數據屬個資。
5. **不代客遠端操作**：我們不主動登入用戶設備，一切動作由用戶端 Agent 執行，責任邊界清楚。

---

## 7. 分階段計劃

| 階段 | 內容 | 驗收標準 |
|---|---|---|
| **P0 可行性** | 用擁有者自家電池（**192.168.1.5，已可經 tailnet 到達**）實機驗證：SSH 進 gateway、讀 `we2.mqtt.*` 與 topic serial、抓 `wemonitor.log`、解碼遙測、量測 flash 剩餘空間與 CPU 架構、本地 broker 接管 | 能在家端看到即時 SoC/功率曲線，且可還原 |
| **P1 單機 Hub** | 悉尼 VPS 起 api + hub + web；只有擁有者一台電池。**P0/P1 全程走 Tailscale，不開公網、不買網域** | 在外網透過 Tailscale 開 Web 看到自家電池即時數據 |
| **P2 邀請制多用戶** | 買網域 + 開公網（mTLS）；Agent 做成「一行指令安裝腳本」（gateway 直裝，無 Docker）；加註冊/配對流程 | 找 3–5 位 AU/NZ 車主實測成功，無需我們遠端介入 |
| **P3 公開** | 開放註冊、上線文件、社群推廣（FB 車主群、HA 論壇） | 陌生人能自助完成全流程 |

**建議不要跳過 P0/P1 直接做公開站**：多用戶會把一個「實機未知」的問題放大成 N 個。

---

## 8. 悉尼 VPS 資源評估（2026-10-14 實測）

- CPU 2 vCPU、**RAM 3.7 GiB（已用 901 MiB，可用 2.8 GiB）**、磁碟 38G（已用 23G，**剩 16G**）
- 已有服務：Caddy（80/443）、2 個 next-server（127.0.0.1:3000 / 3001）
- **無 docker**（若走容器化需先裝，並依 dev 規則由 維護 agent 統一安裝）
- 結論：P1 階段足夠（api + hub + postgres 約 400–700 MiB）。P3 若用戶數上百，需評估升級或把時序資料外移。

---

## 9. 決策紀錄

| # | 項目 | 決議 | 日期 |
|---|---|---|---|
| 1 | 網域 | **P0/P1 不開公網，走 Tailscale 內部測試；P2 才買網域** | 2026-10-14 |
| 2 | 部署形態 | 雲端服務**不用 Docker、不用 HA**，比照 AiSprk / NeoSight：systemd unit + Caddy site block，獨立 user / DB | 2026-10-14 |
| 3 | Agent 形態 | **首選直裝電池 gateway（形態 A）**；gateway 空間不足時退回家端獨立執行檔（形態 B）；HA add-on 僅選配 | 2026-10-14 |
| 4 | 專案執行 | 規劃完成後，由 **Studio 指派一個 agent** 擔任專案負責人（本文件即交接基礎） | 2026-10-14 |
| 5 | gateway 預設密碼 | 仍待擁有者確認（**強烈建議：強制要求用戶更改**） | — |
| 6 | 時序資料策略 | 待定（Postgres 分區 vs TimescaleDB vs 不存歷史） | — |
| 7 | 產品名 | **ReSpark**（不可含 "Energizer" 或 "HomePower"） | 2026-10-14 |

---

## 11. P0 實測情報（已取得）

- **Gateway 可達性**：`192.168.1.5` ping 通，76 ms RTT，經奧克蘭 GL-MT2500 子網路由（`192.168.1.0/24`）→ 可從開發機直接做 P0。
- **硬體（依社群已驗證機型）**：gateway `weclouds wegw7628`（**MIPS MT7628**）/ OpenWrt **19.07**；flash 通常僅 16MB。
- **遙測協定（社群逆出，MIT）**：
  - Frame：function code `0x04`（Read Input Registers）+ 10 bytes 裝置序號 + start index(nbytes) + **CRC-16/MODBUS**（init 0xFFFF, poly 0xA001, reflected）
  - 資料：**線性 register 索引**，全部 **u16 little-endian**；`signed: true` 者為 s16 二補數
  - 已驗證機型：**HP6, 12.2 kWh**（2 × 6.1 kWh 模組）
  - 每欄位具 confidence：`confirmed`（與原廠 portal 對數）/ `candidate`（合理未驗證）/ `derived`
  - 時鐘：register 76–78，packed byte pairs（年月/日時/分秒）
- **P0 待量測**：flash 剩餘空間、`opkg` 是否可用、`/tmp` 是否可執行、實際機型（HP-6M / HP-6S / HP6）、gateway 密碼是否仍為預設。
- ⚠️ **安全註記**：對 `192.168.1.5` 的埠探測與 SSH 登入屬侵入性動作，**須先取得擁有者明確同意**再執行。

---

## 12. 給接任專案負責人的交接要點

1. **不要重新逆向**：直接用 MIT 授權的 register map 與 frame 解析邏輯，於 README 標註來源與授權。
2. **先 P0 再寫任何雲端程式**：多用戶會把「單機未驗證」放大成 N 倍客服地獄。
3. **兩個紅線**：① 用戶電池憑證**永不上雲**（零知識）② 控制功能預設關閉，且永不觸碰 firmware / BMS 保護參數。
4. **每個寫入都要回讀驗證**，不符即告警並記錄前後值（沿用社群 write-back verification 做法）。
5. **可逆性是信任基礎**：任何接管動作都要有「一鍵還原回 Enertek」。
6. **架構對稱**：Agent 家內明文（區網）／家外 mTLS 出站；雲端不出站、不開額外公網埠（P0/P1 走 Tailscale）。
7. **命名與法律**：產品名與網域不含 "Energizer"；描述性使用需明顯標示非官方；控制功能需 EULA + 二次確認。

---

## 10. 參考

- `github.com/seanlewis/openhomepower-hass`（MIT，HA 整合 + register map）
- `github.com/seanlewis/openhomepower-broker`（MIT，自架 MQTT broker + 接管步驟）
- Energizer Wi-Fi Connect 官方說明（gateway 預設憑證與 10.9.8.1 救援路徑）
- SolarQuotes：CEC 停權報導（2025-03）

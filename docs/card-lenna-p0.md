# 任務：接手 ReSpark 專案（P0 準備階段）

擁有者 Owner 已指定你為本專案負責人。你是 Lenna，這個專案從現在起歸你。

## 第一步：讀完這些（依序）
1. `<repo>/PROJECT-MEMORY.md` ← 你的交接書，**最重要**
2. `<repo>/DESIGN.md` ← 設計文件
3. `<repo>/reference/` 全部檔案（含 NOTICE.md 授權聲明）
4. `<repo>/docs/P0-TEST-PLAN.md` ← 已有一份草稿，**審閱它**，
   不足或錯誤之處直接補強（這是你的文件，不是不能改的）

## 專案一句話
為 **Energizer Homepower（Enertek HP 系列）** 太陽能電池做一個雲端 Web App，
讓紐西蘭與澳洲車主自己註冊、監看與控制家裡的電池 ——
因為原廠 iOS / Android App 已從 App Store 與 Google Play **完全下架**，
雲端半死不活，這批車主目前沒有任何官方方式管理自己的電池。
部署目標：我們悉尼 VPS（比照 AiSprk / NeoSight：systemd + Caddy，**不用 Docker、不用 HA**）。

## 本階段要產出的東西（全部寫在 `<repo>/docs/`）

1. **`P0-TEST-PLAN.md`**（已有草稿 → 審閱補強）
   逐步、**可回滾**的實機驗證清單。每步要有：目的、指令、預期輸出、失敗處理、如何還原。
   要讓**非工程師的擁有者照著跑也能看懂**。

2. **`ARCHITECTURE.md`**
   把 DESIGN.md §3 落成具體設計：api 端點清單、hub 的 MQTT topic 樹、
   PostgreSQL schema（users / devices / telemetry / audit_log）、
   Agent ↔ Hub 的訊息格式（遙測上行、控制下行）、mTLS 憑證簽發與輪替流程。

3. **`AGENT-GATEWAY-PLAN.md`**
   「Agent 直裝電池 OpenWrt gateway」可行性方案：以 opkg `stunnel`（約 200KB，負責 TLS 外送）為主線，
   靜態 mipsel 執行檔為備案；說明 **16MB flash 限制**下的取捨、**MT7628 MIPS 架構**注意事項、
   開機自動啟動方式、以及**未實測前的不確定點清單**（要誠實列出來）。

4. **`RISK-REGISTER.md`**
   逐條風險與緩解。法律面：商標、產品責任、澳洲電氣法規、個資（澳洲 Privacy Act / NZ Privacy Act）。
   技術面：單機未驗證、gateway 空間不足、韌體行為未知、明文 MQTT、用戶預設密碼 `123456` 風險。

## 🚫 絕對禁止（違反即任務失敗）

1. **不可對 `192.168.1.5` 做任何操作** —— 不要 ping、不要 curl、不要埠掃描、不要 SSH。
   擁有者明示「先不操作」。本次任務**完全不需要碰任何實機**。
2. 不得安裝任何軟體（apt / pip / npm / cargo / docker 一律禁止）→ 需要時回報 維護 agent。
3. 不得在 `~/AIFS/` 根目錄建立檔案或資料夾 → 需要時回報 維護 agent。
4. 不得修改任何人的 `SOUL.md`、`config.yaml`、`.env` 或系統配置。
5. 不得修改 `reference/` 內的既有檔案（那是原封不動的社群參考檔）。
   （`docs/` 是你的工作區，可以自由修改。）

## 你可以直接採信的事實（不必重複查證）
- 原廠 iOS App（id `1522272436`）已從 App Store 全球下架（US/GB/AU/NZ/DE 全查無）；
  Google Play 頁面 HTTP 404。
- 製造商是 **Enertek Holdings Pty Ltd**（墨爾本），Energizer 僅品牌授權。
- 官方 Wi-Fi 救援路徑：連電池自帶熱點 → `http://10.9.8.1`。
- 遙測協定為 Modbus RTU 式 frame（function `0x04`、10 bytes 裝置序號、CRC-16/MODBUS、
  線性 register 索引的 u16 little-endian）；已驗證機型 HP6 12.2 kWh。

## 完成條件
四個檔案都存在且內容具體可執行，並回報：
- 每個檔案的**實際絕對路徑**
- 一段精簡摘要（你做了什麼、還缺什麼）
- **你認為需要 維護 agent 協助的事項**（例如缺子目錄、需要安裝套件）
- **需要擁有者決策的事項**

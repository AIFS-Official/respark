# 原廠 App 逆向報告（維護 agent，2026-12-16）

## 取證物件
- APK：`reference/original-app/energizer-homepower-play.apk`
  - sha256 `dd578d32ba80e75ba5e35d33b4398dc1c2c9930ecac5865b098c9d8f8143675a`（6,384,224 B）
  - 來源：APKPure 直連（Play 原檔鏡像）；簽章 **GOOGPLAY.RSA（O=Google Inc., CN=Android）= Google Play App Signing 原封未動**（防木馬：改一個字元簽章即斷）
  - versionName 未從 dex 直接取得【待驗證】；portal build 日期 2024-04-18
- Portal JS：`main.55b5773e.chunk.js`（338 KB，React SPA）

## 核心發現：原廠根本沒有「App 邏輯」
1. **Android App = 純 WebView 殼**：dex 內只有 `WebViewApp` / `MainActivity$MyWebViewClient` / `SplashScreen` / `AlertManager`（原生彈窗橋），無 Cordova、無 MQTT client、無任何設備協定碼。
2. **所有功能都在 Portal 網頁**（`https://portal.energizerhomepower.com`，React SPA，仍線上）＋ **REST API**（`https://api2.energizerhomepower.com`，仍線上）。
3. **設備上行是另一條命**：gateway 寫死 MQTT `in.tm.enertek.com.au:1884`（已死）。雲 API 活著但收不到遙測——這正是 ReSpark 的切入點。
4. 推論【已證實 by design doc + 本次測得 api2 回覆正常】：ReSpark 只需做「Portal 的相容替代品 + 自家 Agent 收 MQTT」，**不需要逆向任何 App 協定**。iOS 端走 Safari PWA 完全成立，因為原廠 App 本來就是網頁。

## 認證模型（Portal/API）
- Header `Application: cb3f4990-00a5-41a4-b337-195c612054c0`（前端硬編碼的 app token，403 "Application Token invalid" 即缺它）
- Header `Authorization: Bearer <access-token>`；access/refresh token 存 localStorage；`/v1/user/update-access-token` 續期
- 登入為 **username**（非 email）：`authorise-by-password` 實測回 `{"arguments":{"username":["Username cannot be blank."]}}`
- 註冊：`/v1/user/register-with-username-and-password`、社交登入（Apple/Facebook/Google）`authorise-by-social-token`

## 完整端點目錄（67 個，擷取自 main.js）
/device/dashboard
/device/link
/device/link/remind-verification-code
/device/report/energy
/device/report/heatmap
/device/report/lifetime
/device/report/monthly
/device/report/power-diagram
/device/settings/application-mode
/device/settings/energy-rate
/device/settings/notifications
/device/settings/reboot
/device/settings/reserve-limit
/logout
/profile
/profile/change-password
/profile/delete-account
/profile/edit
/recovery
/signin
/signup
/start
/start/link
/start/link/remind-verification-code
/v1/faq/get-all-faq
/v1/notification/clear
/v1/notification/get-all
/v1/notification/get-count
/v1/notification/get-unread
/v1/notification/set-clicked
/v1/plant/add-plant
/v1/plant/application-method
/v1/plant/energy-rate-retailer-autocomplete
/v1/plant/get-by-id
/v1/plant/get-energy-rate-information
/v1/plant/is-online
/v1/plant/reboot
/v1/plant/remind-control-code
/v1/plant/set-energy-rate-information
/v1/plant/settings
/v1/plant/settings/notifications
/v1/plant/weather/current
/v1/plant/weather/hourly
/v1/report/available-dates
/v1/report/daily-report
/v1/report/energy-consumption
/v1/report/generation
/v1/report/get-energy-flow
/v1/report/get-energy-report
/v1/report/get-power-diagram
/v1/report/lifetime-report
/v1/report/monthly-report
/v1/report/request-interval-data
/v1/user/authorise-by-password
/v1/user/authorise-by-social-token
/v1/user/authorise-by-token
/v1/user/current
/v1/user/delete-my-profile
/v1/user/forgot-password-send-code
/v1/user/forgot-password-validate-code
/v1/user/get-my-profile
/v1/user/logout
/v1/user/register-with-social-token
/v1/user/register-with-username-and-password
/v1/user/update-access-token
/v1/user/update-password
/v1/user/update-profile

## 設定面（原 App 的「設定」清單＝這些端點＋對應 UI）
- **Device settings**：`/v1/plant/settings`（總）、application-method（應用模式：0=Automatic、32=Grid charge【其餘碼值待驗證】）、energy-rate 讀寫＋零售商autocomplete（電費方案）、notifications 開關、reboot、remind-control-code（控制碼）
- **報告面**：daily / monthly / lifetime / energy-flow / power-diagram / heatmap / generation / consumption / interval data / available-dates
- **裝置管理**：add-plant、get-by-id、is-online、weather current/hourly（雲端天氣，非電池回報）
- **帳號面**：profile 讀改、change-password、delete-account、forgot-password（發碼＋驗碼两步）
- **通知中心**：get-all / unread / count / set-clicked / clear；FAQ：get-all-faq
- **设备配对**：/start/link + /device/link/remind-verification-code（配對＝驗證碼流程）

## 對 ReSpark 的行動含意
1. **API 相容策略可選**：ReSpark hub 直接實作同名 `/v1/...` 端點與回應結構 → 未來若收編其他殼/工具零成本；最少要照抄**設定面 UI 資訊架構**（擁有者已習慣的畫面）。
2. **PWA 清單照單開**：登入/註冊（含忘記密碼两步）、裝置配對（驗證碼）、dashboard（energy flow 圖）、報告（日/月/ lifetime／heatmap）、設定（application-mode、reserve-limit、energy-rate、notifications）、reboot、通知中心、profile。
3. ~~用一次性信箱在 portal 註冊測試帳號~~ → **已完成（12-16，帳號見附錄 A）**。端點級設定清單在手；欄位級 schema 需綁定電池（見附錄 A 下一步）。

---

## 附錄 A：官方 FAQ 揭示的設定語意（維護 agent，測試帳號取得，2026-12-16）
> 來源：官方 `api2 …/v1/faq/get-all-faq`（15 條全數抓取）＋測試帳號 `qa-faq-probe`（user_id 3029，ops@example.com）。這是「每個開關負責什麼」的官方定義，ReSpark 介面文案與行為實作的權威依據。

### API 認證契約（逆向實測）
- 必要 headers：`Application: cb3f4990-00a5-41a4-b337-195c612054c0`（前端硬編碼 app token）＋ `Instance-Id: web`（註冊/需實例端點強制，缺→406）＋ `Authorization: Bearer <access_token>`（登入後於 `tokens.access_token`，另有 `refresh_token`）。
- 註冊 `POST /v1/user/register-with-username-and-password` 欄位：username（**限 alphanumeric**，底線被拒 "Username is invalid"）、password、email、phone（`/^\+?\d{10,}$/`）、first_name、last_name，全必填。
- 綁定流程：新帳號 `plants:[]`，需經 `/start` → Link Homepower（**序號 serial + 驗證碼 verification code**，來自安裝時 welcome pack）；`/v1/plant/*` 與 `/v1/report/*` 全部需要 `plant_id`。

### 設定開關 → 功能對照（官方 FAQ 定義）
| 設定項 | 官方說明（白話） | 對 ReSpark 的意義 |
|---|---|---|
| **Application Mode 應用模式** | 電池如何配合家用/電網運作的總開關，三選一：**Automatic／Semi-automatic／Manual Time-of-Use (TOU)** | 核心設定。register 碼 0=Automatic、32=Grid charge（運作模式）；半自動/TOU 碼值【待驗證】，需綁定後從 `application-method` 讀全碼表 |
| **Reserve Limit 保留上限** | 設一容量下限，電池**放電不低於此值**；預留給備用電源 EPS/停電。停電預警時手動調高 | EPS 黑啟關鍵參數；写值=「留多少 kWh 給停電」。UI 為百分比滑桿 |
| **Energy Rate / Tariff 電費率** | 設你家電費費率（有零售商 autocomplete）→ 報表才能算省錢 | 純報表參數，不寫電池、無安全風險 |
| **Notifications 通知** | 可選訂閱：**每日/每週能源洞察**＋**「系統進入 off-grid 離網模式」通知（需 4G SIM 才生效）** | 雲推送偏好，存 server 端即可 |
| **Reboot 重啟** | 遠端重啟 Homepower；瞬間完成但**回连云最多 5 分鐘**；離線時用不了 | 寫入類控制，回讀要等 ≤5min 再驗 is-online |
| **Self-Sufficiency 自給率** | 畫面指標：越依賴電網%越低 | **顯示指標非開關**（report 運算得出） |

### 其他系統事實（FAQ）
- 擴充：最多掛 3 個 Sub-Units，總容量 24.4 kWh（印證 HP-6M 單模 6.14 kWh）；充電最快約 100+ 分鐘；10 年壽命/保固；免保養。
- 官方客服信：**support@energizerhomepower.com**（經銷商失聯時轉此）。
- 品牌法遵：Energizer 商標由 **8 Star Energy Pty Ltd** 受權營運（頁尾聲明）→ 印證 ReSpark「不得使用 Energizer 名稱」紅線的正當性。

### 下一步（拿欄位級 schema 的唯一障礙）
測試帳號 `plants:[]`——所有 `/v1/plant/*` 設定要 `plant_id`，即**必須綁定一台電池**才能讀到 application-mode 全碼表與 reserve-limit 真實欄位。三選一：
1. 拿擁有者電池序號＋驗證碼綁到測試帳號（唯讀，不發控制指令）→ 需擁有者提供 welcome pack 的 serial/code
2. 請擁有者放行後從 gateway 本地讀 serial 綁定（P0 已證 SSH 可用），綁定只為讀設定不發寫入
3. 先不綁，用 FAQ 定義＋register map（reference/）先做 ReSpark 介面，綁定留到 P0 實機一起做

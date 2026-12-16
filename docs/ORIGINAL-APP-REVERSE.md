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
3. 待辦：用一次性信箱在 portal 註冊測試帳號 → 抓認證後 `/v1/plant/settings` 的**完整欄位 schema**（本報告的設定清單目前是端點級，欄位級需登入後取）。【需擁有者准許在第三方服務建帳號】

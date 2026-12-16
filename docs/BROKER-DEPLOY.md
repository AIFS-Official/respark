# ReSpark Broker 部署狀態（VPS-SG，2026-12-16）

## Mosquitto（2.0.22）
- 設定：`/var/tmp/mosq.conf`（主）→ include `/var/tmp/mosqsrc/mosquitto/conf.d/respark.conf`
- Listener：`1883 on 0.0.0.0`；`allow_anonymous false`；persistence ON
- 認證：`respark.passwd`；ACL：`respark.acl`
  - `respark_hub`（後端用）：readwrite `Enertek/#` + `respark/#`
  - `respark_bridge`（sydney 時代遺留）：readwrite `respark/#`
  - **裝置使用者＝序號**：`2009XXXXXX` → readwrite `Enertek/2009XXXXXX/#`（跨裝置隔離已實測：窺探者收不到越權 publish）
- 驗證（loopback）：裝置 pub QoS1 ✓ → hub sub 收到 ✓ → 越權 pub 靜默丟棄 ✓
- 教訓：`max_queue_messages` 是 bridge 專屬指令，top-level 會拒絕啟動；0.0.0.0 與 127.0.0.1 同 port 雙 listener 互斥；QoS0 ACL 拒絕是靜默的，測試要用 QoS1+旁聽
- 管理：/root/watchdog.sh（300s 迴圈）管 mosquitto；手動重啟 `pkill -x mosquitto; setsid /usr/sbin/mosquitto -c /var/tmp/mosq.conf &`

## 公網接入（12-16 進行中）
- 第三個 allocation：**26796**（擁有者控制台購買）；容器端 mosquitto 已加 `listener 26796`
- **映射鐵律（實測）**：edge 只轉發「有 domain item 且 active」的 allocation；raw TCP 到 non-CF 節點 IP 才通得過
- Altare domain item：`mqtt.respark.cloud` → allocationId 107845（POST API 帶 `allocationId` 欄位；kind 只有 https 可用，"tcp" 會被歸一化成 https）
- **驗證卡死病因（12-16）**：domain item 走 Cloudflare for SaaS——`status: verifying` 时**必查 GET domains 的 `verification` 欄位**：要求 TXT `_cf-custom-hostname.mqtt.respark.cloud = <item id>`（值在 API 回傳裡，直接 CF API 建）。缺 TXT＝永遠 verifying＝edge 不开 DNAT。補 TXT 後等 CF 驗證週期（10-60min）
- CF DNS：`mqtt.respark.cloud` CNAME→edge.go.altare.global（DNS-only）；raw TCP 端點＝節點 IP 172.241.7.103:26796（active 後開）；A 記錄直連版本被驗證需求否決（verification 堅持 CNAME）
- **12-16 定案（作廢上面 CF 路線）**：`mqtt.respark.cloud` 自訂域名 verifying 死挂 → 改**節點直連 `sg-sgp07.altare.global:26796`**（edge 純 DNAT→容器 26796 mosquitto，device 帳密照用）。教訓：Altare 沙箱 **Primary=SSH 入口不是放行開關**（誤設 26796 為 Primary 會令沙箱 sshd 搶佔该 port）；raw port 放行只需任一 domain item active（用免費 `<label>.go.altare.global` custom:false instant active 即可，純裝飾）。E2E 驗證：pub@公網→sub@broker PASS。註：沙箱重啟後 bootstrap 不自啟，本機 crontab 外部看守每 5 分鐘拉起

## 裝置遷移憑證（出厂共用帳號映射）
- `testen/0401910433`（出廠帳號，全部未遷移電池共用）→ 已加入 respark.passwd + ACL 限定 `Enertek/2009XXXXXX/#`
- 遷移完成後 wizard 應改寫為 `user=<sn>` + 隨機密碼（逐機隔離），出廠帳號即可除役

## 新用戶裝機流程（已驗證的機制支撐）
- 電池/Gateway 上**零安裝**：weMonitorService 出廠內建；改三個 uci 欄位（host/user/pwd）即轉雲
- Gateway 出廠即 OpenWrt ubus HTTP API（`http://192.168.1.5/ubus`，homepower/123456，全權限）——**瀏覽器同域 fetch 實測可登入可呼叫**
- 但跨域（https://respark.cloud → http://192.168.1.5）實測被 mixed-content＋CORS 雙殺 ⇒ 向導頁必須**由 gateway 自己 hosting**（預置 /www/respark.html 一個靜態檔），流程：
  1. 用戶開機 → 手機連 Homepower AP（SSID＝序號，出廠行爲）或已配好的家用 WiFi
  2. respark.cloud 註冊＋輸入機身序號 → 拿到 claim code
  3. 手機瀏覽器開 `http://192.168.1.5/respark.html` → 貼 claim code → 頁面同域呼叫 /ubus：改 we2.mqtt 三欄＋重啟服務
  4. gateway 主動外連 broker（NAT 零設定）；手機切回日常 WiFi，網頁即時出現數據
- 預置方式：早期用戶 = 維護 agent SSH 一次推檔（或一鍵 script）；量產 = 經銷商入網時批次預置

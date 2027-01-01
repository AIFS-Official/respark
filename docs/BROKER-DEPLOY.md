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

## TLS 監聽器（8883）— 能力就緒、尚未部署（X-808cbef466）
- **現狀不動**：裝置側 vendor firmware daemon 只講 plain-TCP MQTT（不能強迫 TLS，否則整批變磚）；1883/26796 plain listener 全部保留。本節只是把 TLS 能力放進 config+code，**部署＝後續獨立步驟**。
- 部署時在 `respark.conf`（include dir）加：
  ```
  # listener 8883 0.0.0.0        # 與 plain listener 並存,漸進式加入
  # certfile /var/tmp/mosqsrc/mosquitto/tls/fullchain.pem   # broker 伺服器憑證
  # keyfile  /var/tmp/mosqsrc/mosquitto/tls/privkey.pem     # 0600, mosquitto 讀得到
  # cafile   /var/tmp/mosqsrc/mosquitto/tls/ca.pem          # 僅 when require_certificate=true（client cert,暫不需要）
  # tls_version tlsv1.2          # minimum
  ```
  （開跑前把註解拿掉;watchdog 迴圈重啟 mosquitto 方式見上「管理」節。）
- **憑證佈置（待辦,二擇一）**：(a) Let's Encrypt DNS-01 for `mqtt.respark.cloud`（certbot DNS plugin;CNAME 已存在,DNS API 需 Altare/ registrar 權限）→ 用 renew hook 把 new.pem 放進 tls/ 再 `pkill -HUP mosquitto`;(b) Altare edge 節點憑證（sg-sgp07.altare.global 既有憑證的 key,若可取得）。客戶端驗證用對應 CA/hostname。
- **hub 端客戶端切換**（我們的程式,非 firmware）：`/home/respark/app/broker.ini` 加 `tls=1`、`port=8883`、`tls_cafile=<CA>`（見 `app/broker.ini.example`）→ 重啟 bridge_tee.py 與 app（uvicorn）。一鍵試水:`RESPARK_MQTT_TLS=1` env（broker.ini 內明示 tls=0/1 贏過 env）。code 端 `app/mqtt_tls.py` 已供 paho（bridge/readback）與 `mosquitto_pub`（control/schedule）統一開 TLS;無 flag 時行為與今日 plain TCP 完全相同。
- **驗收（部署當天）**:`mosquitto_pub --cafile <CA> -h <host> -p 8883 -u respark_hub -P ... -t 'Enertek/test' -m hi` 通;錯誤 CA 必須 fail（驗證生效,不是只有加密）。device（26796 plain）不受影響照上線。

## 新用戶裝機流程（已驗證的機制支撐）
- 電池/Gateway 上**零安裝**：weMonitorService 出廠內建；改三個 uci 欄位（host/user/pwd）即轉雲
- Gateway 出廠即 OpenWrt ubus HTTP API（`http://192.168.1.5/ubus`，homepower/123456，全權限）——**瀏覽器同域 fetch 實測可登入可呼叫**
- 但跨域（https://respark.cloud → http://192.168.1.5）實測被 mixed-content＋CORS 雙殺 ⇒ 向導頁必須**由 gateway 自己 hosting**（預置 /www/respark.html 一個靜態檔），流程：
  1. 用戶開機 → 手機連 Homepower AP（SSID＝序號，出廠行爲）或已配好的家用 WiFi
  2. respark.cloud 註冊＋輸入機身序號 → 拿到 claim code
  3. 手機瀏覽器開 `http://192.168.1.5/respark.html` → 貼 claim code → 頁面同域呼叫 /ubus：改 we2.mqtt 三欄＋重啟服務
  4. gateway 主動外連 broker（NAT 零設定）；手機切回日常 WiFi，網頁即時出現數據
- 預置方式：早期用戶 = 維護 agent SSH 一次推檔（或一鍵 script）；量產 = 經銷商入網時批次預置

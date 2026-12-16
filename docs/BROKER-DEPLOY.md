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

## 公網接入（待辦，二選一決策見下）
1. **Console 公網 port allocation**（跟 web 的 28549 同機制，~0.25 bolts/日）→ edge `sg-sgp07.altare.global:<新port>` → 轉 VPS:1883。控制台 UI 購買（無 API）
2. Altare named TCP tunnel（需帳號層 token＋Plus）——目前 team token 玩不了 tunnel
建議 1（持久、免常駐程序）。之後 CF 建 `mqtt.respark.cloud`（DNS-only CNAME → sg-sgp07.altare.global），gateway 填 host＋port 即可。

## 新用戶裝機流程（已驗證的機制支撐）
- 電池/Gateway 上**零安裝**：weMonitorService 出廠內建；改三個 uci 欄位（host/user/pwd）即轉雲
- Gateway 出廠即 OpenWrt ubus HTTP API（`http://192.168.1.5/ubus`，homepower/123456，全權限）——**瀏覽器同域 fetch 實測可登入可呼叫**
- 但跨域（https://respark.cloud → http://192.168.1.5）實測被 mixed-content＋CORS 雙殺 ⇒ 向導頁必須**由 gateway 自己 hosting**（預置 /www/respark.html 一個靜態檔），流程：
  1. 用戶開機 → 手機連 Homepower AP（SSID＝序號，出廠行爲）或已配好的家用 WiFi
  2. respark.cloud 註冊＋輸入機身序號 → 拿到 claim code
  3. 手機瀏覽器開 `http://192.168.1.5/respark.html` → 貼 claim code → 頁面同域呼叫 /ubus：改 we2.mqtt 三欄＋重啟服務
  4. gateway 主動外連 broker（NAT 零設定）；手機切回日常 WiFi，網頁即時出現數據
- 預置方式：早期用戶 = 維護 agent SSH 一次推檔（或一鍵 script）；量產 = 經銷商入網時批次預置

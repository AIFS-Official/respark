# ReSpark 擁有者測試手冊（v0.5）

## 前置（維護 agent 完成後才開測）
- [x] 26796 公網 pipe 通（定案：直連 `sg-sgp07.altare.global:26796`，E2E PUB/SUB 驗證 PASS 12-16）
- [ ] 維護 agent 公網端到端自測通過（裝置 pub → broker → hub）

## 擁有者測試流程（真實用戶視角）
1. 開 https://respark.cloud → 用你的 email 註冊 + 登入
2. 告知 維護 agent 把 `2009XXXXXX` 從測試帳號轉到你帳下（30 秒 SQL）
3. 重新登入 → 應看到設備 2009XXXXXX「⚪ 還在原廠雲」
4. 按「🚚 搬進 ReSpark」→ 等 60–90 秒（裝置 cron 每分鐘取件）→ 變 🟢
5. 「電池實時狀態」區塊出現 Enertek topic 數據（電池要通電；只有 gateway 在線時只有 TestIn/LWT）
6. 現場看電池：指示灯正常、本地按鍵可用 = 遷移無副作用
7. 試「回原廠雲（回滾）」→ ⚪ 回來 → 再按一次搬進 = 終態 🟢
8. 手機 4G（離開家中 WiFi）重新開網站 → 數據仍更新 = 24/7 遠程管理成立

## 已知邊界（測試時別當 bug）
- 心跳粒度 60s（cron），非即時
- 訂閱版寫入閘門（改設定）尚未開通——本版只有遷移/回滾
- 免費/付費分層 UI 未做
- 電池 BLE 直連（跳過 gateway）屬下一阶段

## 回滾保底
任何時刻 SSH（homepower@192.168.1.5:34522）可手動改回：
uci set we2.mqtt.host='in.tm.enertek.com.au'; uci set we2.mqtt.port='1884'; uci set we2.mqtt.user='testen'; uci set we2.mqtt.pwd='0401910433'; uci commit we2; /etc/init.d/wemqtt restart

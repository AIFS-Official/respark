# gateway-artifacts（維護 agent 12-16，從 住家 gateway 唯讀取證）
- `weMonitorService.mips.bin`：MQTT 上報服務（170KB, MIPS/musl, stripped）。所有權協定主題字串都在裡面。
- `system_conf.data.sample`：出廠設定樣本（明文定長欄）。注意：本機含真實 WiFi 密碼與 MQTT 帳密——私有倉庫內存放，若倉轉公開須去敏感化。
- 解剖結論見 docs/ORIGINAL-APP-REVERSE.md 附錄 B。

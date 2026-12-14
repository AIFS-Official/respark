# ReSpark Home Agent

ReSpark 專案的家端 Agent，運行在 OpenWrt 網關上（weclouds wegw7628, MIPS MT7628）。

## 架構

- **WebSocket + JSON**（D27）：連接到 `wss://respark.cloud/mqtt`，JWT Bearer <_REDACTED>
- **Modbus RTU**：讀取電池寄存器（FC=0x04 讀取、FC=0x06 寫入）
- **iptables DNAT**：攔截 MQTT 流量（1884 → 本地 broker）
- **asyncio event loop**：心跳、遙測、指令處理
- **JSON Lines 日誌**（D30）：`/var/log/respark-agent.log`
- **自動卸載**（D29）：收到 `self_uninstall` 命令時清理所有痕跡

## 安全紅線

- 唯讀參數（電壓、電流、功率、溫度）永遠不可寫入
- 控制功能預設關閉，用戶必須明確 opt-in
- 每個寫入都要回讀驗證
- 任何接管動作都要有「一鍵還原回 Enertek」

## 安裝方式

```bash
# 在 OpenWrt 網關上執行
cd /path/to/agent
sh install.sh
```

安裝腳本自動完成：
1. 檢查/安裝 Python3 和依賴
2. 建立目錄結構（/opt/respark-agent/、/var/log/、/etc/respark/）
3. 設定 /etc/init.d/respark-agent（procd 管理）
4. 設定 logrotate（每日輪替，保留 30 天）
5. 建立 crontab 排程
6. 安裝 iptables DNAT 規則
7. 啟動 Agent

## 手動啟動/停止

```bash
/etc/init.d/respark-agent start
/etc/init.d/respark-agent stop
/etc/init.d/respark-agent restart
/etc/init.d/respark-agent status
```

## 卸載方式

### 自動卸載（推薦）

VPS 發送 `self_uninstall` 命令，Agent 自動清理：
- Agent 檔案（/opt/respark-agent/）
- Init script（/etc/init.d/respark-agent）
- iptables DNAT 規則
- Crontab entries
- 配置檔案（/etc/respark/）
- 日誌檔案（/var/log/respark-agent.log）

### 手動卸載

```bash
# 停止服務
/etc/init.d/respark-agent stop

# 移除 DNAT 規則
iptables -t nat -F RESPARK_DNAT
iptables -t nat -D OUTPUT -p tcp --dport 1884 -j RESPARK_DNAT
iptables -t nat -X RESPARK_DNAT

# 移除檔案
rm -rf /opt/respark-agent
rm -f /etc/init.d/respark-agent
rm -rf /etc/respark
rm -f /var/log/respark-agent.log
rm -f /etc/logrotate.d/respark-agent

# 移除 crontab
# 編輯 /etc/crontabs/root 移除 respark 行

# 重啟 cron
/etc/init.d/cron restart
```

## 日誌查看

```bash
# 即時日誌
tail -f /var/log/respark-agent.log

# JSON Lines 格式化
tail -f /var/log/respark-agent.log | python3 -m json.tool

# 查看最近 100 行
tail -100 /var/log/respark-agent.log
```

日誌格式：
```json
{"ts": "2026-10-15T08:30:00+00:00", "level": "INFO", "category": "modbus", "action": "read", "target": "reg=5,count=1", "result": "ok", "detail": "values=[46]"}
```

## 故障排除

### Agent 無法啟動

1. 檢查日誌：`tail -50 /var/log/respark-agent.log`
2. 檢查 Python：`python3 -c "import websockets; import serial; import requests"`
3. 檢查序列埠：`ls -la /dev/ttyUSB0`
4. 檢查網路：`curl -I https://respark.cloud`

### WebSocket 連接失敗

1. 檢查 DNS：`nslookup respark.cloud`
2. 檢查 JWT token：`cat /etc/respark/agent.conf | grep token`
3. 檢查防火牆：是否阻擋 WSS 出站

### Modbus 讀取失敗

1. 檢查序列埠是否存在：`ls /dev/ttyUSB*`
2. 檢查權限：`ls -la /dev/ttyUSB0`
3. 檢查接線：RS485 A/B 是否正確

### iptables DNAT 不生效

```bash
# 檢查規則
iptables -t nat -L OUTPUT -n
iptables -t nat -L RESPARK_DNAT -n

# 手動重裝
python3 -c "
import sys; sys.path.insert(0, '/opt/respark-agent')
import asyncio
from iptables import IptablesDNATManager
asyncio.run(IptablesDNATManager().install_dnat())
"
```

## 檔案結構

```
/opt/respark-agent/
├── __init__.py
├── main.py           # Agent 主程式
├── config.py         # 配置管理
├── logger.py         # JSON Lines 日誌
├── modbus.py         # Modbus RTU 客戶端
├── iptables.py       # iptables DNAT 管理
├── uninstall.py      # 自動卸載模組
└── requirements.txt  # Python 依賴

/etc/respark/
└── agent.conf        # Agent 配置

/var/log/
└── respark-agent.log # 操作日誌

/etc/init.d/
└── respark-agent     # Init script

/etc/logrotate.d/
└── respark-agent     # Logrotate 配置
```

## Modbus 寄存器映射

| 寄存器 | 名稱 | 單位 | 刻度 | 可寫 |
|--------|------|------|------|------|
| 0 | operating_mode | - | 1 | 唯讀 |
| 4 | battery_voltage_v | V | 0.1 | 唯讀 |
| 5 | battery_soc_pct | % | 1 | 唯讀 |
| 7 | solar_pv_w | W | 1 | 唯讀 |
| 10 | battery_charge_dc_w | W | 1 | 唯讀 |
| 11 | battery_discharge_dc_w | W | 1 | 唯讀 |
| 12 | ac_voltage_v | V | 0.1 | 唯讀 |
| 15 | grid_frequency_hz | Hz | 0.01 | 唯讀 |
| 16 | battery_discharge_w | W | 1 | 唯讀 |
| 17 | battery_charge_w | W | 1 | 唯讀 |
| 24 | backup_load_w | W | 1 | 唯讀 |
| 26 | grid_export_w | W | 1 | 唯讀 |
| 27 | grid_import_w | W | 1 | 唯讀 |
| 28 | daily_solar_kwh | kWh | 0.01 | 唯讀 |
| 31 | daily_discharge_kwh | kWh | 0.01 | 唯讀 |
| 32 | daily_charge_kwh | kWh | 0.01 | 唯讀 |
| 33 | daily_charge_dc_kwh | kWh | 0.01 | 唯讀 |
| 34 | daily_discharge_dc_kwh | kWh | 0.01 | 唯讀 |
| 36 | daily_grid_export_kwh | kWh | 0.01 | 唯讀 |
| 37 | daily_grid_import_kwh | kWh | 0.01 | 唯讀 |
| 88 | battery_soh_pct | % | 1 | 唯讀 |
| 89 | charge_power_setpoint_pct | % | 1 | **可寫** |
| 106 | battery_current_mod1_a | A | 0.1 | 唯讀 |
| 107 | battery_current_mod2_a | A | 0.1 | 唯讀 |
| 141 | temp_1_c | °C | 1 | 唯讀 |
| 142 | temp_2_c | °C | 1 | 唯讀 |

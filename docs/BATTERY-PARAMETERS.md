# ReSpark — 電池參數完整清單

**Version:** v0.1
**Date:** 2026-10-15
**來源:** APK 反編譯 + 安裝手冊 + 社群 openhomepower-hass

---

## 🔴 安全紅線：不可更改的參數

> **絕對禁止寫入以下任何參數！**

### 電壓相關（READ-ONLY）

| 參數 | Register | 說明 |
|---|---|---|
| **Pack Voltage** | 4 | 輸出電壓 |
| **AC Voltage** | 12 | 交流電壓 |
| **Grid Frequency** | 15 | 市電頻率 |

### 電流相關（READ-ONLY）

| 參數 | Register | 說明 |
|---|---|---|
| **Module 1 Current** | 106 | 模組 1 電流 |
| **Module 2 Current** | 107 | 模組 2 電流 |

### 功率相關（READ-ONLY）

| 參數 | Register | 說明 |
|---|---|---|
| **Charge Power (DC)** | 10 | DC 充電功率 |
| **Discharge Power (DC)** | 11 | DC 放電功率 |
| **Charge Power (AC)** | 17 | 交流充電功率 |
| **Discharge Power (AC)** | 16 | 交流放電功率 |
| **Solar PV Power** | 7 | 太陽能功率 |
| **Grid Import** | 27 | 市電輸入 |
| **Grid Export** | 26 | 市電輸出 |
| **Backup Load** | 24 | 備援電路 |

### 溫度相關（READ-ONLY）

| 參數 | Register | 說明 |
|---|---|---|
| **Battery Temp** | 141 | 電池溫度 |
| **Inverter Temp** | 142 | 逆變器溫度 |

---

## 一、可寫入參數（控制用）

### 1. Application Mode（應用模式）

| 模式 | Register | 值 | 說明 |
|---|---|---|---|
| **Automatic** | 0 | 0 | 預設模式。優先順序：Site Loads > Battery Charge > Grid Export > Battery Discharge > Grid Import |
| **Semi-Automatic** | 0 | ❓ 待確認 | 可設定 PV Charge %，部分太陽能充電、部分輸出 |
| **Manual** | 0 | 32 | 可自定義所有排程 |

> ⚠️ Semi-Automatic 的 Register 值未確認，可能是 16 或其他。

### 2. Maximum State of Charge（max_soc_pct）— ❌ 未確認寄存器位址

> **狀態：** 參數存在（安裝手冊記載），但 **寄存器位址未知**，不可用於控制。

| 屬性 | 值 |
|---|---|
| **Register** | ❌ 未知 |
| **範圍** | 0-100% |
| **預設值** | 100% |
| **含義** | 限制市電充電的最高 SOC |

### 3. Reserve Limit
- **寫入映射（holding 區，fn06/fn16，經 DataTransmission/Input）**：
  - `REG_MODE=231`：auto=1 / semi=2 / manual-TOU=3（本機現值 3）
  - `REG_MAX_SOC=67`：充電上限 %（本機 100）
  - `REG_RESERVE_ON=105`：並網時放電保留下限 %（本機 3）
  - `REG_RESERVE_BLOCK=120-123`：整塊 [常數100, reserve_off %, 常數2, excess %]（本機 [100,5,2,100]；常數與社群抓包一致）
  - `REG_SCHEDULE=126-230`（105 個）：每週 TOU 時段表＝84 時間(每格 min<<8|hour) + 21 功率(每格 win1|win2<<8)；類別偏移 grid_charge=0 / pv_charge=28 / discharge=56，每週日 4 格（2 視窗×起訖）；本機全空
- **讀取**：fn03 同框架（社群 `read_config()` 逐塊讀；本機 bridge 週期掃描 0-127/128-254 已驗證 CRC 全過）
- **寫入 frame**：`01 06 + devsn(10z) + <HH(reg,val) + crc16LE`，MQTT payload 前綴 `30<seq> 02`；只寫 allowlist {67,105,123,231}+block{120x4,126x105}（社群 safety rule，照單執行）
- **驗證方式**：寫後發 fn03 單讀同 reg 比對（社群 read() 模式）

| 屬性 | 值 |
|---|---|
| **Register** | ❌ 未知 |
| **範圍** | 0-100% |
| **預設值** | 20%（推測） |
| **含義** | 電池不能放電到此值以下 |

### 4. Grid Charge（市電充電排程）— ❌ 未確認寄存器位址

| 屬性 | 值 |
|---|---|
| **Register** | ❌ 未知（可能是多寄存器） |
| **格式** | 時段 + 功率百分比 |

### 5. PV Charge（太陽能充電限制）— ❌ 未確認寄存器位址

| 屬性 | 值 |
|---|---|
| **Register** | ❌ 未知 |
| **格式** | 時段 + 功率百分比 |

### 6. Discharge to Loads（放電限制）— ❌ 未確認寄存器位址

| 屬性 | 值 |
|---|---|
| **Register** | ❌ 未知 |
| **格式** | 時段 + 功率百分比 |

### ✅ 唯一已確認可寫入寄存器：Reg 89 — Charge Power Setpoint

| 屬性 | 值 |
|---|---|
| **Register** | 89 |
| **字段名** | charge_power_setpoint |
| **範圍** | 0-100（百分比） |
| **Scale** | 1% |
| **單位** | %（充電功率百分比） |
| **信心度** | ✅ confirmed（已實測協議） |

---

## 二、可顯示數據（唯讀，監控用）

### 🔋 電池核心數據

| 參數 | Register | Scale | 單位 | 信心度 | 說明 |
|---|---|---|---|---|---|
| **SOC** | 5 | 1 | % | ✅ confirmed | 電量百分比 |
| **Pack Voltage** | 4 | 0.1 | V | ✅ confirmed | 輸出電壓（50.3V 空→54.2V 滿） |
| **Charge Power (AC)** | 17 | 1 | W | ✅ confirmed | 交流充電功率 |
| **Discharge Power (AC)** | 16 | 1 | W | ✅ confirmed | 交流放電功率 |
| **Charge Power (DC)** | 10 | 1 | W | ✅ confirmed | 直流充電功率 |
| **Discharge Power (DC)** | 11 | 1 | W | ✅ confirmed | 直流放電功率 |
| **Module 1 Current** | 106 | 0.1 | A | ⚠️ candidate | 模組 1 電流（正=充電） |
| **Module 2 Current** | 107 | 0.1 | A | ⚠️ candidate | 模組 2 電流 |
| **SOH** | 88 | 1 | % | ⚠️ candidate | 電池健康度（出廠 100%） |

### ☀️ 太陽能與市電

| 參數 | Register | Scale | 單位 | 信心度 | 說明 |
|---|---|---|---|---|---|
| **Solar PV Power** | 7 | 1 | W | ✅ confirmed | 太陽能功率（實測到 8550W） |
| **Grid Import** | 27 | 1 | W | ✅ confirmed | 市電輸入 |
| **Grid Export** | 26 | 1 | W | ✅ confirmed | 市電輸出 |
| **Backup Load** | 24 | 1 | W | ⚠️ candidate | 備援電路 |

### 📈 每日統計（午夜重置）

| 參數 | Register | Scale | 單位 | 信心度 |
|---|---|---|---|---|
| **Solar Generated Today** | 28 | 0.01 | kWh | ✅ confirmed |
| **Battery Charged Today (AC)** | 32 | 0.01 | kWh | ✅ confirmed |
| **Battery Discharged Today (AC)** | 31 | 0.01 | kWh | ✅ confirmed |
| **Battery Charged Today (DC)** | 33 | 0.01 | kWh | ✅ confirmed |
| **Battery Discharged Today (DC)** | 34 | 0.01 | kWh | ✅ confirmed |
| **Grid Imported Today** | 37 | 0.01 | kWh | ✅ confirmed |
| **Grid Exported Today** | 36 | 0.01 | kWh | ✅ confirmed |

### 🔧 系統狀態

| 參數 | Register | Scale | 單位 | 信心度 | 說明 |
|---|---|---|---|---|---|
| **AC Voltage** | 12 | 0.1 | V | ✅ confirmed | 交流電壓 |
| **Grid Frequency** | 15 | 0.01 | Hz | ✅ confirmed | 市電頻率 |
| **Battery Temp** | 141 | 1 | °C | ⚠️ candidate | 電池溫度 |
| **Inverter Temp** | 142 | 1 | °C | ⚠️ candidate | 逆變器溫度 |
| **Operating Mode** | 0 | 1 | — | ✅ confirmed | 0=自動, 32=手動 |
| **Charge Power Setpoint** | 89 | 1 | % | ✅ confirmed | 充電功率設定 |

### 📱 設備資訊

| 參數 | Registers | 信心度 | 說明 |
|---|---|---|---|
| **Device Clock** | 76, 77, 78 | ✅ confirmed | 設備本地時間 |
| **Firmware Serial** | 120-124 | ✅ confirmed | 韌體序號（非portal顯示的序號） |

### 📊 衍生數據（客戶端計算）

| 參數 | 公式 | 單位 | 說明 |
|---|---|---|---|
| **Battery Power** | Discharge(AC) - Charge(AC) | W | 正=放電，負=充電 |
| **Battery Current** | Mod1 + Mod2 | A | 總電流 |
| **Grid Power** | Import - Export | W | 正=輸入，負=輸出 |
| **House Load** | PV + Discharge + Import - Charge - Export | W | 家庭負載 |

---

## 三、安全規格

| 項目 | 值 |
|---|---|
| **額定功率** | 3600W |
| **最大功率** | 6000W |
| **電池類型** | LiFePO4（磷酸鐵鋰） |
| **電壓範圍** | 41.0V - 57.6V DC |
| **工作溫度** | 充電 0-45°C，放電 -20-50°C |
| **防護等級** | IP65 |

---

## 四、待確認項目

| 項目 | 狀態 | 下一步 |
|---|---|---|
| **Semi-Automatic Register 值** | ❓ 未知 | 實測試寫入不同值 |
| **Maximum SoC Register** | ❓ 未知 | 搜尋更多協議資訊 |
| **Reserve Limit Register** | ❓ 未知 | 搜尋更多協議資訊 |
| **Grid Charge Schedule Register** | ❓ 未知 | 搜尋更多協議資訊 |
| **PV Charge Schedule Register** | ❓ 未知 | 搜尋更多協議資訊 |
| **Discharge Schedule Register** | ❓ 未知 | 搜尋更多協議資訊 |
| **Write_Register 協議格式** | ❓ 未知 | 分析 `do_write_register_cmd` 函數 |

---

## 五、資料來源

| 來源 | 內容 |
|---|---|
| **APK 反编译** | WebView wrapper，指向 `portal.energizerhomepower.com` |
| **安裝手冊 PDF** | 三種模式、6 個 Manual 設置、排程格式、功率計算 |
| **社群 registers.yaml** | 20+ 唯讀寄存器、信心度標注 |
| **社群 protocol.py** | Modbus 協議、CRC、Frame 格式 |
| **weMonitorService 字串** | MQTT topics、Modbus 功能碼 |
| **lightforce.co.nz** | App 操作截圖、設置說明 |
| **energizersolar.com FAQ** | Charge Time 功能說明 |

---

## 六、Version History

| Version | Date | Changes |
|---|---|---|
| v0.1 | 2026-10-15 | 初始版本：可寫入參數 + 可顯示數據 |

# ReSpark — 設備架構（DEVICE-ARCHITECTURE.md）

> 專案：ReSpark ｜ 文件版本：**v0.1** ｜ 日期：2026-10-15
> 相關：`../ARCHITECTURE.md` §7、`../DESIGN.md` §3、`../PROJECT-MEMORY.md` §4
> 標記：`【已證實】`＝有實測；`【推測】`＝合理但未驗證；`【待驗證】`＝必須實測

---

## 0. 這份文件回答什麼

1. **§1 設備類型注冊表**（device_type → agent_class 映射）
2. **§2 Agent 抽象接口**（DeviceAgent ABC）
3. **§3 寄存器映射表格式**（JSON/YAML schema）
4. **§4 協議適配器層**（Modbus RTU/TCP、MQTT、WebSocket、JSON-RPC）
5. **§5 插件載入機制**（显式注册、發現優先）
6. **§6 目前設備類型列舉與需求差異**
7. **§7 安全邊界**（每種設備的可寫入字段白名單）

---

## 1. 設備類型注冊表設計（Device Type Registry）

### 1.1 核心概念

ReSpark 支援多種設備類型（device types）。每個設備類型對應一個 **Agent 類別**，該類別實作統一的 `DeviceAgent` 接口。注册表（registry）維護 `device_type` 字符串到 Agent 類別的映射。

```
device_type (str)  ──registers──▶  agent_class (Type[DeviceAgent])
```

### 1.2 設計原則

| # | 原則 | 理由 |
|---|---|---|
| R1 | **显式注册** | 任意字符串不可作為 device_type；必須先注册才能使用 |
| R2 | **单一實現** | 每個 device_type 只有一個 Agent 類別，避免歧義 |
| R3 | **不可變** | 注册表在運行時不允許動態覆蓋（只增不改） |
| R4 | **可枚舉** | 注册表必須支援列出所有已注册的設備類型 |

### 1.3 注册表資料結構

```python
# src/devices/__init__.py

@dataclass(frozen=True)
class RegistrationEntry:
    device_type: str          # e.g. "homepower_hp"
    agent_class: Type[DeviceAgent]  # e.g. HomepowerHPAgent
    display_name: str         # e.g. "Homepower HP"
    protocols: list[str]      # e.g. ["modbus_tcp", "mqtt"]
    description: str = ""

# 注册表本體
_REGISTRY: dict[str, RegistrationEntry] = {}

def register_device_type(entry: RegistrationEntry) -> None:
    """注册一個設備類型。若已存在則抛出 InvalidDeviceTypeError。"""
    ...

def get_agent_class(device_type: str) -> Type[DeviceAgent]:
    """根據 device_type 返回 Agent 類別。未注册時抛出 UnregisteredDeviceError。"""
    ...

def list_registered_types() -> list[RegistrationEntry]:
    """列出所有已注册的設備類型。"""
    ...
```

### 1.4 注册流程

```python
# 插件模組啟動時自我注册
from src.devices import register_device_type, RegistrationEntry
from src.devices.base import DeviceAgent

class MyNewAgent(DeviceAgent):
    DEVICE_TYPE = "my_new_device"
    ...

register_device_type(RegistrationEntry(
    device_type=MyNewAgent.DEVICE_TYPE,
    agent_class=MyNewAgent,
    display_name="My New Device",
    protocols=["modbus_rtu"],
))
```

---

## 2. Agent 抽象接口（DeviceAgent ABC）

### 2.1 接口定義

```python
# src/devices/base.py

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Coroutine, Optional
from enum import Enum

class ConnectionState(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"

@dataclass
class AgentConfig:
    """Agent 運行時配置（對應 DB 的 agent_config JSON 欄位）。"""
    host: str = "127.0.0.1"
    port: int = 502
    unit_id: int = 1
    poll_interval_s: int = 30
    timeout_s: int = 5
    extra: dict[str, Any] = field(default_factory=dict)

class DeviceAgent(ABC):
    """所有設備 Agent 的抽象基類。"""

    DEVICE_TYPE: str = ""           # 子類必須覆蓋
    SUPPORTED_PROTOCOLS: list[str] = []  # 子類必須覆蓋

    def __init__(self, device_id: str, config: AgentConfig) -> None:
        self._device_id = device_id
        self._config = config
        self._state = ConnectionState.DISCONNECTED

    # ────── 抽象方法（必須實作）──────

    @abstractmethod
    async def connect(self) -> None:
        """建立與設備的連接。"""
        ...

    @abstractmethod
    async def disconnect(self) -> None:
        """關閉與設備的連接。"""
        ...

    @abstractmethod
    async def read_registers(self, register_ids: list[int]) -> dict[int, Any]:
        """讀取指定寄存器的值。返回 {register_id: value}。"""
        ...

    @abstractmethod
    async def write_register(self, register_id: int, value: Any) -> bool:
        """寫入指定寄存器。返回是否成功。"""
        ...

    @abstractmethod
    async def validate_control(self, field: str, value: Any) -> bool:
        """驗證控制命令的字段與值是否合法。"""
        ...

    # ────── 可選覆蓋 ──────

    async def read_all(self) -> dict[int, Any]:
        """讀取所有寄存器。子類可覆蓋以實作批量優化。"""
        raise NotImplementedError("read_all not implemented")

    async def health_check(self) -> bool:
        """健康檢查。默認嘗試讀取一個寄存器。"""
        try:
            await self.read_registers([0])
            return True
        except Exception:
            return False

    # ────── 屬性 ──────

    @property
    def device_id(self) -> str:
        return self._device_id

    @property
    def state(self) -> ConnectionState:
        return self._state

    @property
    def config(self) -> AgentConfig:
        return self._config
```

### 2.2 安全驗證方法（強制接口）

所有 Agent **必須**實作以下安全相關方法：

```python
class DeviceAgent(ABC):
    # ...（續上）

    @abstractmethod
    def get_writable_fields(self) -> set[str]:
        """返回此設備可寫入的字段名集合（白名單）。"""
        ...

    @abstractmethod
    def get_field_schema(self, field: str) -> dict[str, Any]:
        """返回字段的驗證規則（類型、範圍、枚舉值等）。"""
        ...

    async def validate_control(self, field: str, value: Any) -> bool:
        """通用驗證入口：先查白名單，再用 schema 驗證。"""
        if field not in self.get_writable_fields():
            return False
        schema = self.get_field_schema(field)
        # ... 通用驗證邏輯 ...
```

### 2.3 生命周期

```
connect() → read_registers() / write_register() → disconnect()
     ↑                                        ↓
     └────── health_check()（定期）───────────┘
```

---

## 3. 寄存器映射表格式（Register Map Schema）

### 3.1 概述

寄存器映射表（register map）定義設備每個寄存器的地址、名稱、數據類型、讀寫權限和工程單位。它是 **配置文件驅動** 的，不同設備有不同的映射表。

### 3.2 JSON Schema

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "RegisterMap",
  "type": "object",
  "required": ["version", "registers"],
  "properties": {
    "version": {
      "type": "string",
      "description": "Register map 版本號"
    },
    "protocol": {
      "type": "string",
      "enum": ["modbus_rtu", "modbus_tcp", "mqtt", "websocket", "json_rpc"]
    },
    "registers": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["address", "name", "type", "access"],
        "properties": {
          "address": {
            "type": "integer",
            "description": "Modbus 寄存器地址（0-based）"
          },
          "name": {
            "type": "string",
            "description": "字段名（與 API 一致）"
          },
          "type": {
            "type": "string",
            "enum": ["uint16", "int16", "uint32", "int32", "float32", "string", "bitfield"]
          },
          "access": {
            "type": "string",
            "enum": ["ro", "rw"],
            "description": "唯讀或可讀寫"
          },
          "unit": {
            "type": "string",
            "description": "工程單位（V, A, W, ℃, %）"
          },
          "scale": {
            "type": "number",
            "default": 1.0,
            "description": "缩放因子（raw_value × scale = engineering_value）"
          },
          "description": {
            "type": "string",
            "description": "寄存器描述"
          }
        }
      }
    }
  }
}
```

### 3.3 YAML Schema（替代格式）

```yaml
version: "2.0"
protocol: modbus_tcp
registers:
  - address: 0
    name: operating_mode
    type: uint16
    access: ro
    description: "運行模式"

  - address: 4
    name: pack_voltage
    type: uint16
    access: ro
    unit: "V"
    scale: 0.1
    description: "電池組電壓"

  - address: 89
    name: charge_power_setpoint
    type: int16
    access: rw
    unit: "W"
    scale: 1.0
    description: "充電功率設定點"
```

### 3.4 映射表示例（Homepower HP）

| Address | Name | Type | Access | Unit | Scale |
|---|---|---|---|---|---|
| 0 | operating_mode | uint16 | ro | — | 1 |
| 4 | pack_voltage | uint16 | ro | V | 0.1 |
| 5 | soc | uint16 | ro | % | 1 |
| 7 | solar_pv_power | int16 | ro | W | 1 |
| 10 | charge_power_dc | int16 | ro | W | 1 |
| 11 | discharge_power_dc | int16 | ro | W | 1 |
| 12 | ac_voltage | uint16 | ro | V | 0.1 |
| 15 | grid_frequency | uint16 | ro | Hz | 0.01 |
| 24 | backup_load | int16 | ro | W | 1 |
| 28 | daily_solar | uint16 | ro | kWh | 0.1 |
| 88 | soh | uint16 | ro | % | 1 |
| 89 | charge_power_setpoint | int16 | rw | W | 1 |
| 141 | battery_temp | int16 | ro | ℃ | 0.1 |
| 142 | inverter_temp | int16 | ro | ℃ | 0.1 |

---

## 4. 協議適配器層（Protocol Adapter Layer）

### 4.1 分層架構

```
┌─────────────────────────────────────┐
│         DeviceAgent (ABC)           │  ← 業務邏輯層
├─────────────────────────────────────┤
│       ProtocolAdapter (ABC)         │  ← 協議抽象層
├──────┬──────┬──────┬──────┬────────┤
│Modbus│Modbus│ MQTT │WebSocket│JSON-RPC│  ← 協議實現層
│ RTU  │ TCP  │      │        │        │
└──────┴──────┴──────┴──────┴────────┘
```

### 4.2 ProtocolAdapter 接口

```python
# src/devices/protocols.py

class ProtocolAdapter(ABC):
    """協議適配器抽象基類。"""

    @abstractmethod
    async def connect(self) -> None:
        ...

    @abstractmethod
    async def disconnect(self) -> None:
        ...

    @abstractmethod
    async def read(self, address: int, count: int = 1) -> bytes:
        """讀取原始字節。"""
        ...

    @abstractmethod
    async def write(self, address: int, data: bytes) -> bool:
        """寫入原始字節。"""
        ...
```

### 4.3 各協議適配器

#### Modbus RTU/TCP

```python
class ModbusAdapter(ProtocolAdapter):
    """Modbus RTU（串口）和 Modbus TCP（網路）的統一適配器。"""

    def __init__(self, host: str, port: int, unit_id: int = 1,
                 baudrate: int = 9600, parity: str = "N",
                 tcp_mode: bool = True) -> None:
        ...

    async def read(self, address: int, count: int = 1) -> bytes:
        """Modbus 功能碼 0x03（讀保持寄存器）或 0x04（讀輸入寄存器）。"""
        ...

    async def write(self, address: int, data: bytes) -> bool:
        """Modbus 功能碼 0x06（寫單個寄存器）或 0x10（寫多個寄存器）。"""
        ...
```

#### MQTT

```python
class MQTTAdapter(ProtocolAdapter):
    """MQTT 協議適配器。用於支援 MQTT 的逆變器、充電樁等設備。"""

    def __init__(self, host: str, port: int, topic_prefix: str,
                 username: Optional[str] = None, password: Optional[str] = None) -> None:
        ...

    async def read(self, address: int, count: int = 1) -> bytes:
        """通過 MQTT 發布請求主題，訂閱響應主題。"""
        ...

    async def write(self, address: int, data: bytes) -> bool:
        """通過 MQTT 發布控制命令主題。"""
        ...
```

#### WebSocket

```python
class WebSocketAdapter(ProtocolAdapter):
    """WebSocket 協議適配器。用於支援 WebSocket 的設備。"""

    def __init__(self, url: str, token: Optional[str] = None) -> None:
        ...

    async def read(self, address: int, count: int = 1) -> bytes:
        """通過 WebSocket 發送 JSON 請求。"""
        ...

    async def write(self, address: int, data: bytes) -> bool:
        """通過 WebSocket 發送控制命令。"""
        ...
```

#### JSON-RPC

```python
class JSONRPCAdapter(ProtocolAdapter):
    """JSON-RPC 協議適配器。常用於現代逆變器和能源管理系統。"""

    def __init__(self, url: str, method_prefix: str = "device") -> None:
        ...

    async def read(self, address: int, count: int = 1) -> bytes:
        """通過 JSON-RPC 調用讀取方法。"""
        ...

    async def write(self, address: int, data: bytes) -> bool:
        """通過 JSON-RPC 調用寫入方法。"""
        ...
```

---

## 5. 插件載入機制（Plugin Loading）

### 5.1 載入策略

```
優先級 1：显式 import（推薦）
  └─ 在 __init__.py 中 import 所有已知插件模組
  └─ 插件模組在 import 時自我注册

優先級 2：配置文件指定
  └─ 在 agent_config 中指定 agent_class 的完整路徑
  └─ 使用 importlib 動態載入

優先級 3：目錄掃描（未來擴展）
  └─ 掃描 src/devices/plugins/ 目錄
  └─ 自動 import 所有 .py 檔案
```

### 5.2 顯式注册（目前使用）

```python
# src/devices/__init__.py

# 啟動時 import 所有插件（触发自我注册）
from src.devices import homepower_hp, generic_modbus, solar_inverter, ev_charger
```

### 5.3 配置文件驅動（動態載入）

```python
import importlib

def load_agent_class(class_path: str) -> Type[DeviceAgent]:
    """從字符串路徑動態載入 Agent 類別。

    Args:
        class_path: 完整類路徑，如 "src.devices.homepower_hp.HomepowerHPAgent"
    """
    module_path, class_name = class_path.rsplit(".", 1)
    module = importlib.import_module(module_path)
    return getattr(module, class_name)
```

### 5.4 get_agent 工廠函數

```python
# src/devices/registry.py

def get_agent(device_type: str, device_id: str,
              config: dict[str, Any]) -> DeviceAgent:
    """根據 device_type 實例化對應的 Agent。

    Args:
        device_type: 設備類型字符串
        device_id: 設備唯一標識
        config: Agent 配置參數

    Returns:
        DeviceAgent 實例

    Raises:
        UnregisteredDeviceError: 設備類型未注册
    """
    agent_class = get_agent_class(device_type)
    agent_config = AgentConfig(**config)
    return agent_class(device_id, config=agent_config)
```

---

## 6. 目前設備類型列舉與需求差異

### 6.1 設備類型一覽

| device_type | Agent 類別 | 協議 | 寄存器數量 | 控制參數 | 狀態 |
|---|---|---|---|---|---|
| `homepower_hp` | HomepowerHPAgent | Modbus TCP | ~30 | 4 個可寫入字段 | ✅ 已實現 |
| `generic_modbus` | GenericModbusAgent | Modbus RTU/TCP | 配置文件定義 | 配置文件定義 | ✅ 已實現 |
| `solar_inverter` | SolarInverterAgent | MQTT / Modbus TCP | ~20 | 预留 | 🚧 預留 |
| `ev_charger` | EVChargerAgent | MQTT / OCPP | ~10 | 预留 | 🚧 預留 |
| `future_device` | (待定義) | (待定) | — | — | ⏳ 未来 |

### 6.2 Homepower HP（已實現）

- **協議**：Modbus TCP（通過 OpenWrt gateway 的 DNAT 端口轉發）
- **寄存器數量**：~30 個（0–142 地址範圍）
- **控制字段**：`charge_power_setpoint_pct`
- **唯獨字段**：所有讀取字段（電壓、電流、功率、溫度、SOC、SOH 等）
- **現有程式碼**：`src/worker/collector.py` 的 `REGISTER_MAP` 字典

### 6.3 Generic Modbus（已實現）

- **協議**：Modbus RTU 或 Modbus TCP（配置文件指定）
- **寄存器數量**：配置文件定義（不限）
- **控制字段**：配置文件定義（每種設備不同）
- **使用場景**：不支援 Homepower HP 的第三方逆變器、電表、電池
- **配置文件**：JSON 或 YAML 格式的寄存器映射表

### 6.4 Solar Inverter（预備）

- **協議**：MQTT（Sunspec / Modbus over MQTT）或 Modbus TCP
- **寄存器數量**：~20 個
- **控制字段**：`export_limit_pct`, `power_factor`, `reactive_power_mode`
- **唯獨字段**：所有遥測字段（輸出功率、效率、溫度等）
- **待決定**： Sunspec 模型 vs 自定義寄存器映射

### 6.5 EV Charger（预備）

- **協議**：MQTT / OCPP 2.0.1 JSON
- **寄存器數量**：~10 個
- **控制字段**：`max_current_a`, `charging_enabled`, `charge_mode`
- **唯獨字段**：所有遥測字段（充電功率、充電量、溫度等）
- **待決定**： OCPP vs 自定義 MQTT topic

---

## 7. 安全邊界（Security Boundaries）

### 7.1 核心原則

| # | 原則 | 說明 |
|---|---|---|
| S1 | **唯讀字段永遠不可寫入** | 電壓、電流、功率、溫度、SOC、SOH 等遥測字段在任何設備類型中都不可寫入 |
| S2 | **显式白名单** | 每個 Agent 必須明確聲明 `get_writable_fields()` 返回值 |
| S3 | **验证層級** | 控制命令必須通過：白名单檢查 → Schema 驗證 → 設備端回讀驗證 |
| S4 | **审计日誌** | 所有寫入操作必須記錄到 `audit_log` 表 |
| S5 | **控制預設關閉** | `control_enabled` 默認為 False，需用戶明確啟用 |

### 7.2 各設備類型可寫入字段

#### Homepower HP

```python
WRITABLE_FIELDS = {
    "charge_power_setpoint",
}
```

#### Generic Modbus

```python
WRITABLE_FIELDS = set()  # 從配置文件載入
# 配置文件中 access: "rw" 的字段自動加入白名单
```

#### Solar Inverter（预留）

```python
WRITABLE_FIELDS = {
    "export_limit_pct",
    "power_factor",
    "reactive_power_mode",
    # 待補充
}
```

#### EV Charger（预留）

```python
WRITABLE_FIELDS = {
    "max_current_a",
    "charging_enabled",
    "charge_mode",
    # 待補充
}
```

### 7.3 安全驗證流程

```
控制命令
  │
  ▼
[1] 白名单檢查 ──field in get_writable_fields()?──▶ 拒絕（非白名单字段）
  │
  ▼
[2] Schema 驗證 ──get_field_schema(field) 驗證 value──▶ 驗證失敗（值不合法）
  │
  ▼
[3] 設備端寫入 ──write_register()──▶ 寫入失敗（設備拒絕）
  │
  ▼
[4] 回讀驗證 ──read_registers() 比對──▶ 回讀不符（写入了但值不對）
  │
  ▼
[5] 审计日誌 ──AuditLog 記錄──▶ 完成
```

### 7.4 不可寫入字段（全局）

以下字段在 **所有** 設備類型中都不可寫入：

```python
READONLY_FIELDS_GLOBAL = {
    "pack_voltage", "soc", "soh",
    "charge_power_dc", "discharge_power_ac", "charge_power_ac",
    "solar_pv_power", "ac_voltage", "grid_frequency",
    "backup_load", "grid_export", "grid_import",
    "battery_temp", "inverter_temp",
    "daily_solar", "daily_charge_ac", "daily_charge_dc",
    "daily_discharge_ac", "daily_discharge_dc",
    "daily_grid_export", "daily_grid_import",
}
```

---

## 8. 文件結構總覽

```
src/devices/
├── __init__.py              # 注册表 + register_device_type()
├── base.py                  # DeviceAgent ABC + AgentConfig + ConnectionState
├── registry.py              # get_agent() 工廠函數
├── protocols/
│   ├── __init__.py
│   ├── base.py              # ProtocolAdapter ABC
│   ├── modbus.py            # ModbusAdapter (RTU/TCP)
│   ├── mqtt.py               # MQTTAdapter
│   ├── websocket.py         # WebSocketAdapter
│   └── jsonrpc.py           # JSONRPCAdapter
├── homepower_hp.py          # HomepowerHPAgent（封裝現有 REGISTER_MAP）
├── generic_modbus.py        # GenericModbusAgent（配置文件驅動）
├── solar_inverter.py        # SolarInverterAgent（预備）
└── ev_charger.py            # EVChargerAgent（预備）
```

---

## 9. 與現有程式碼的整合

### 9.1 與 Device 模型的整合

| 欄位 | 變更 | 說明 |
|---|---|---|
| `device_type` | `String(20)` → `String(50)` | 预留未來設備類型 |
| `agent_config` | 新增 `JSON` 欄位 | 每種設備有自己的配置參數 |

### 9.2 與 DeviceRegistry 的整合

```python
# 注册表初始化
from src.devices import homepower_hp, generic_modbus, solar_inverter, ev_charger

# 已注册的設備類型可通過以下方式列举
from src.devices import list_registered_types

for entry in list_registered_types():
    print(f"{entry.device_type}: {entry.display_name}")
```

### 9.3 與控制 API 的整合

```python
# src/api/routers/control.py 中
from src.devices import get_agent
from src.devices.base import AgentConfig

# 獲取設備對應的 Agent
agent = get_agent(
    device_type=device.device_type,
    device_id=device.id,
    config=device.agent_config or {},
)

# 安全驗證
if not await agent.validate_control(field, value):
    raise HTTPException(status_code=400, detail="Invalid control field or value")
```

---

## 10. 未定案與不確定點

| # | 問題 | 目前方案 | 待驗證 |
|---|---|---|---|
| Q1 | 寄存器映射表的驗證方式 | JSON Schema + 手動審查 | 是否需要在啟動時自動驗證所有映射表 |
| Q2 | 動態熱載入插件 | 目前只支援靜態 import | 是否需要在運行時動態載入新插件 |
| Q3 | Modbus RTU 的串串口路徑配置 | 放在 agent_config JSON 中 | 是否需要 UI 配置界面 |
| Q4 | Solar Inverter 的協議選型 | MQTT / Sunspect | 需與設備供應商確認 |
| Q5 | EV Charger 的協議選型 | MQTT / OCPP | 需與設備供應商確認 |
| Q6 | 多設備實例的連接池管理 | 目前無連接池 | 是否需要實作連接池 |

---

---

## 11. Agent 自動卸載（Self-Uninstall）— D29

### 11.1 觸發條件

| 觸發場景 | 说明 |
|---|---|
| 用戶在 Web App 刪除設備 | 單一設備卸載 |
| 用戶退訂 | 所有設備一起卸載（批量） |

### 11.2 設計要求

#### 11.2.1 卸載指令

```
VPS → Agent（透過現有 WSS/MQTT 通道）：
{
  "type": "self_uninstall",
  "cmd_id": "<ULID>",
  "issued_by": "user",
  "issued_at": "<ISO8601>",
  "reason": "user_deleted_device" | "subscription_cancelled"
}
```

#### 11.2.2 Agent 端清理邏輯

```
Agent 收到 self_uninstall 命令後依序執行：
│
├─ [1] 移除 agent 檔案（/opt/respark-agent/ 或類似目錄）
├─ [2] 移除 systemd service（respark-agent.service）
├─ [3] 還原 iptables DNAT 規則（把 MQTT 流量導回原廠 broker）
├─ [4] 移除 crontab（如果有）
├─ [5] 移除 LOG 檔案
└─ [6] 還原 SSH 設定（如果有修改）
│
└─ 全部完成 → 回報 VPS「清理完成」
   任一失敗 → 回報 VPS「清理失敗」+ 失敗原因
```

#### 11.2.3 確認機制

```
Agent 清理完成後：
  └─ 透過 WSS/MQTT 回報 VPS
       └─ VPS 標記 device.deleted_at = now()
            └─ 記錄 audit_log（action=device.uninstall, result=ok）
```

#### 11.2.4 失敗降級

```
Agent 清理失敗時：
  └─ VPS 記錄 DeviceEvent（level=error, code=UNINSTALL_FAILED）
       └─ 通知用戶手動清理步驟（Email / Web App 通知）
            └─ 降級方案：device.uninstall_failed
```

### 11.3 安全紅線

| # | 原則 | 說明 |
|---|---|---|
| U1 | **唯設備擁有者可觸發** | 卸載指令必須由該設備擁有者觸發 |
| U2 | **必須記錄 audit_log** | 所有卸載操作（成功/失敗）都必須記錄到 audit_log |
| U3 | **清理完成後必須確認** | 不能假設成功；必須等 Agent 回報 |

### 11.4 狀態流轉

```
device.active → device.uninstalling → device.uninstalled
                              ↓
                        device.uninstall_failed
                        （降級：通知用戶手動清理）
```

| 狀態 | 說明 |
|---|---|
| `device.active` | 設備正常運行中 |
| `device.uninstalling` | 已下達卸載指令，等待 Agent 清理 |
| `device.uninstalled` | Agent 清理完成，VPS 已標記 |
| `device.uninstall_failed` | 清理失敗，降級通知用戶 |

*文件結束。*

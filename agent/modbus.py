"""ReSpark Modbus RTU Client.

Reads battery registers via Modbus RTU over serial (FC=0x04).
Write capability (FC=0x06) is present but strictly guarded —
read-only parameters (voltage, current, power, temperature) can
never be written through this interface.

Protocol:
    CRC-16/MODBUS (polynomial 0xA001, init 0xFFFF)
    Little-endian u16 data bytes
    nbytes = 1 byte at raw[14] in response frames
"""

from __future__ import annotations

import asyncio
import struct
from dataclasses import dataclass
from typing import Any, Optional

# --- Register map (from openhomepower-hass-registers.yaml) ---------------

@dataclass(frozen=True)
class RegisterDef:
    name: str
    register: int
    scale: float
    unit: str
    signed: bool
    read_only: bool = True  # Default: everything is read-only for safety


# Read-only register map — voltage, current, power, temperature are
# ALWAYS read-only. Only the charge setpoint is writable (with guard).
REGISTERS: dict[int, RegisterDef] = {
    0:   RegisterDef("operating_mode", 0, 1, "", False, True),
    4:   RegisterDef("battery_voltage_v", 4, 0.1, "V", False, True),
    5:   RegisterDef("battery_soc_pct", 5, 1, "%", False, True),
    7:   RegisterDef("solar_pv_w", 7, 1, "W", True, True),
    10:  RegisterDef("battery_charge_dc_w", 10, 1, "W", False, True),
    11:  RegisterDef("battery_discharge_dc_w", 11, 1, "W", False, True),
    12:  RegisterDef("ac_voltage_v", 12, 0.1, "V", False, True),
    15:  RegisterDef("grid_frequency_hz", 15, 0.01, "Hz", False, True),
    16:  RegisterDef("battery_discharge_w", 16, 1, "W", False, True),
    17:  RegisterDef("battery_charge_w", 17, 1, "W", False, True),
    24:  RegisterDef("backup_load_w", 24, 1, "W", False, True),
    26:  RegisterDef("grid_export_w", 26, 1, "W", False, True),
    27:  RegisterDef("grid_import_w", 27, 1, "W", False, True),
    28:  RegisterDef("daily_solar_kwh", 28, 0.01, "kWh", False, True),
    31:  RegisterDef("daily_discharge_kwh", 31, 0.01, "kWh", False, True),
    32:  RegisterDef("daily_charge_kwh", 32, 0.01, "kWh", False, True),
    33:  RegisterDef("daily_charge_dc_kwh", 33, 0.01, "kWh", False, True),
    34:  RegisterDef("daily_discharge_dc_kwh", 34, 0.01, "kWh", False, True),
    36:  RegisterDef("daily_grid_export_kwh", 36, 0.01, "kWh", False, True),
    37:  RegisterDef("daily_grid_import_kwh", 37, 0.01, "kWh", False, True),
    88:  RegisterDef("battery_soh_pct", 88, 1, "%", False, True),
    89:  RegisterDef("charge_power_setpoint_pct", 89, 1, "%", False, False),
    106: RegisterDef("battery_current_mod1_a", 106, 0.1, "A", True, True),
    107: RegisterDef("battery_current_mod2_a", 107, 0.1, "A", True, True),
    120: RegisterDef("fw_serial_byte0", 120, 1, "", False, True),
    121: RegisterDef("fw_serial_byte1", 121, 1, "", False, True),
    122: RegisterDef("fw_serial_byte2", 122, 1, "", False, True),
    123: RegisterDef("fw_serial_byte3", 123, 1, "", False, True),
    124: RegisterDef("fw_serial_byte4", 124, 1, "", False, True),
    141: RegisterDef("temp_1_c", 141, 1, "°C", True, True),
    142: RegisterDef("temp_2_c", 142, 1, "°C", True, True),
}

# Registers that must NEVER be writable (safety red line)
READ_ONLY_REGISTERS: set[int] = {
    r.register for r in REGISTERS.values() if r.read_only
}


class ModbusError(Exception):
    """Raised on Modbus communication errors."""
    pass


class ModbusReadOnlyViolation(ModbusError):
    """Raised when attempting to write a read-only register."""
    pass


def compute_crc16(data: bytes) -> int:
    """Compute CRC-16/MODBUS."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc


def build_read_frame(slave: int, register: int, count: int = 1) -> bytes:
    """Build Modbus RTU read frame (FC=0x04)."""
    frame = struct.pack(">BBHH", slave, 0x04, register, count)
    crc = compute_crc16(frame)
    frame += struct.pack("<H", crc)
    return frame


def build_write_frame(slave: int, register: int, value: int) -> bytes:
    """Build Modbus RTU write frame (FC=0x06)."""
    frame = struct.pack(">BBHH", slave, 0x06, register, value)
    crc = compute_crc16(frame)
    frame += struct.pack("<H", crc)
    return frame


def parse_response(raw: bytes, expected_slave: int, expected_func: int) -> list[int]:
    """Parse a Modbus RTU response frame.

    Returns list of u16 register values.
    Raises ModbusError on malformed frames or exception responses.
    """
    if len(raw) < 5:
        raise ModbusError(f"Response too short: {len(raw)} bytes")

    slave = raw[0]
    func = raw[1]

    if slave != expected_slave:
        raise ModbusError(f"Slave mismatch: expected {expected_slave}, got {slave}")

    if func & 0x80:
        # Exception response
        exc_code = raw[2] if len(raw) > 2 else 0
        raise ModbusError(f"Modbus exception 0x{exc_code:02X} from slave {slave}")

    if func != expected_func:
        raise ModbusError(f"Function mismatch: expected 0x{expected_func:02X}, got 0x{func:02X}")

    # nbytes is at raw[14] per protocol spec
    if len(raw) <= 14:
        raise ModbusError(f"Response too short for nbytes field: {len(raw)} bytes")
    nbytes = raw[14]

    # CRC check (last 2 bytes, little-endian)
    if len(raw) < nbytes + 2:
        raise ModbusError(f"Response truncated: expected {nbytes}+2 bytes, got {len(raw)}")

    data = raw[2:2 + nbytes]
    expected_crc = compute_crc16(raw[:-2])
    actual_crc = struct.unpack("<H", raw[-2:])[0]
    if expected_crc != actual_crc:
        raise ModbusError(f"CRC mismatch: expected 0x{expected_crc:04X}, got 0x{actual_crc:04X}")

    # Parse u16 little-endian register values
    values: list[int] = []
    for i in range(0, nbytes, 2):
        val = struct.unpack_from("<H", data, i)[0]
        values.append(val)
    return values


class ModbusRTUClient:
    """Async Modbus RTU client using pyserial."""

    def __init__(
        self,
        port: str = "/dev/ttyUSB0",
        baudrate: int = 9600,
        slave: int = 1,
        timeout: int = 2,
        logger: Any = None,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.slave = slave
        self.timeout = timeout
        self._logger = logger
        self._serial: Any = None  # serial.Serial
        self._lock = asyncio.Lock()

    async def connect(self) -> bool:
        """Open serial port. Returns True on success."""
        try:
            import serial  # type: ignore
            self._serial = serial.Serial(
                port=self.port,
                baudrate=self.baudrate,
                bytesize=8,
                parity="N",
                stopbits=1,
                timeout=self.timeout,
            )
            if self._logger:
                self._logger.modbus("connect", self.port, "ok", f"baud={self.baudrate}")
            return True
        except Exception as e:
            if self._logger:
                self._logger.modbus("connect", self.port, "error", str(e), level="ERROR")
            return False

    async def disconnect(self) -> None:
        """Close serial port."""
        if self._serial:
            try:
                self._serial.close()
            except Exception:
                pass
            self._serial = None
            if self._logger:
                self._logger.modbus("disconnect", self.port, "ok")

    async def read_register(self, register: int, count: int = 1) -> list[int]:
        """Read one or more registers (FC=0x04)."""
        async with self._lock:
            if not self._serial or not self._serial.is_open:
                raise ModbusError("Serial port not open")

            frame = build_read_frame(self.slave, register, count)
            try:
                self._serial.reset_input_buffer()
                self._serial.write(frame)
                raw = self._serial.read(256)  # max response size
                if not raw:
                    raise ModbusError("No response from device (timeout)")
                values = parse_response(raw, self.slave, 0x04)
                if self._logger:
                    self._logger.modbus(
                        "read",
                        f"reg={register},count={count}",
                        "ok",
                        f"values={values}",
                    )
                return values
            except ModbusError:
                raise
            except Exception as e:
                if self._logger:
                    self._logger.modbus(
                        "read", f"reg={register}", "error", str(e), level="ERROR"
                    )
                raise ModbusError(f"Serial I/O error: {e}")

    async def write_register(self, register: int, value: int) -> bool:
        """Write a single register (FC=0x06).

        Read-only protection: voltage, current, power, temperature
        registers can NEVER be written.
        """
        if register in READ_ONLY_REGISTERS:
            raise ModbusReadOnlyViolation(
                f"Register {register} is read-only — write blocked by safety guard"
            )

        async with self._lock:
            if not self._serial or not self._serial.is_open:
                raise ModbusError("Serial port not open")

            frame = build_write_frame(self.slave, register, value)
            try:
                self._serial.reset_input_buffer()
                self._serial.write(frame)
                raw = self._serial.read(256)
                if not raw:
                    raise ModbusError("No response from device (timeout)")
                values = parse_response(raw, self.slave, 0x06)

                # Verify: write response echoes the written value
                if values and values[0] == value:
                    if self._logger:
                        self._logger.modbus(
                            "write", f"reg={register},val={value}", "ok",
                            "verified by echo"
                        )
                    return True
                else:
                    raise ModbusError(f"Write verification failed for register {register}")
            except ModbusError:
                raise
            except Exception as e:
                if self._logger:
                    self._logger.modbus(
                        "write", f"reg={register},val={value}", "error", str(e), level="ERROR"
                    )
                raise ModbusError(f"Serial I/O error: {e}")

    async def read_scaled(self, register: int) -> float:
        """Read a register and apply its scale factor."""
        values = await self.read_register(register, 1)
        if not values:
            raise ModbusError(f"No data for register {register}")
        raw_val = values[0]
        reg_def = REGISTERS.get(register)
        if reg_def is None:
            raise ModbusError(f"Unknown register {register}")
        if reg_def.signed:
            # Convert unsigned to signed (two's complement)
            if raw_val >= 0x8000:
                raw_val -= 0x10000
        return raw_val * reg_def.scale

    async def read_all_telemetry(self) -> dict[str, Any]:
        """Read all telemetry registers and return a dict."""
        result: dict[str, Any] = {}
        for reg_num, reg_def in REGISTERS.items():
            if reg_def.read_only:
                try:
                    val = await self.read_scaled(reg_num)
                    result[reg_def.name] = val
                except ModbusError as e:
                    result[reg_def.name] = None
                    if self._logger:
                        self._logger.modbus(
                            "read_telemetry", f"reg={reg_num}({reg_def.name})",
                            "error", str(e), level="WARNING"
                        )
        return result

    @property
    def is_connected(self) -> bool:
        return self._serial is not None and self._serial.is_open

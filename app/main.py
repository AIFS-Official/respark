"""ReSpark v0 — registration, device claim, agent command channel.
Deploy: altare-sg2 /home/respark/app (uvicorn :3002, nginx routes respark.cc)
Plain-text agent protocol (busybox-friendly, no JSON escaping):
  GET /agent/task?sn=&token=   -> 204 no task | 200 plain shell script
  POST /agent/ack?sn=&token=   <- body = execution output (urlencoded)
"""
import hashlib
import html as _html
import json
import os
import re
import secrets
import sqlite3
import struct
import subprocess
import time
from datetime import datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel

DB = Path(__file__).parent / "respark.db"
BROKER_HOST = "sg-sgp07.altare.global"  # direct node (CF custom-hostname route retired, see docs/BROKER-DEPLOY.md, settled 12-16)
BROKER_PORT = "26796"
SN_RE = re.compile(r"^[0-9]{8,16}$")

app = FastAPI(docs_url=None, redoc_url=None)


def db() -> sqlite3.Connection:
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def init() -> None:
    with db() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
              id INTEGER PRIMARY KEY, email TEXT UNIQUE, passhash TEXT, created REAL);
            CREATE TABLE IF NOT EXISTS sessions(
              token TEXT PRIMARY KEY, user_id INTEGER, created REAL);
            CREATE TABLE IF NOT EXISTS devices(
              sn TEXT PRIMARY KEY, user_id INTEGER, agent_token TEXT,
              broker_pw TEXT, plan TEXT DEFAULT 'free', migrated INTEGER DEFAULT 0,
              last_seen REAL, last_result TEXT, claimed REAL);
            CREATE TABLE IF NOT EXISTS tasks(
              id INTEGER PRIMARY KEY, sn TEXT, script TEXT, status TEXT DEFAULT 'pending',
              created REAL);
            CREATE TABLE IF NOT EXISTS donations(
              id INTEGER PRIMARY KEY, user_id INTEGER, aud_cents INTEGER, note TEXT,
              created REAL, paid INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS history(
              sn TEXT, ts INTEGER, pv REAL, exp REAL, imp REAL, soc INTEGER,
              PRIMARY KEY(sn, ts));
            """
        )
        for col in ("plan TEXT DEFAULT 'free'", "stripe_customer_id TEXT", "stripe_sub_id TEXT",
                    "verified INTEGER DEFAULT 0", "vcode TEXT", "vemail TEXT",
                    "vbad INTEGER DEFAULT 0", "reset_code TEXT", "reset_sent REAL",
                    "rbad INTEGER DEFAULT 0"):
            try:
                c.execute(f"ALTER TABLE users ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass

        try:
            c.execute("ALTER TABLE donations ADD COLUMN currency TEXT DEFAULT 'nzd'")
        except sqlite3.OperationalError:
            pass  # column already present

        try:
            c.execute("ALTER TABLE devices ADD COLUMN gateway_ip TEXT")
        except sqlite3.OperationalError:
            pass  # column already present

        try:
            # the token an already-installed gateway may still hold across a
            # re-claim; self-heal adoption only accepts THIS value, not any
            # token an sn-guesser happens to present
            c.execute("ALTER TABLE devices ADD COLUMN prev_token TEXT")
        except sqlite3.OperationalError:
            pass  # column already present

        try:
            # battery-local day boundary (owner decision 12-21): device daily counters
            # reset at the battery's own local midnight (verified live 11:00 UTC = NZDT 00:00).
            c.execute("ALTER TABLE devices ADD COLUMN tz TEXT DEFAULT 'Pacific/住家'")
        except sqlite3.OperationalError:
            pass  # column already present

        # X-7bd2db1219 (EULA §5 / SECURITY-ARCHITECTURE §7.1): versioned consent
        # for battery CONTROL, recorded per account. source: 'explicit' (user
        # accepted the form) or 'grandfathered' (account predates the consent
        # feature and keeps control under the owner-approved rollout strategy).
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS consents(
              user_id INTEGER PRIMARY KEY, version TEXT NOT NULL,
              agreed REAL NOT NULL, source TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY, value TEXT);
            """
        )
        if not c.execute("SELECT 1 FROM app_meta WHERE key='consent_baseline'").fetchone():
            # stamped once, on the first boot that has the consent table:
            # accounts created before this instant are the existing cohort
            c.execute("INSERT INTO app_meta VALUES('consent_baseline',?)",
                      (str(time.time()),))


init()

# Redirect proven on live gateway (see iot-vendor-re/energizer-respark.md): the
# daemon ignores we2.mqtt and resolves the baked domain every connect, so we
# remap the domain via /etc/hosts and port via firewall.user DNAT, then reboot.
# Background idiom PROVEN on this busybox (12-18): plain `( sleep N; cmd ) &`
# survives the cron job teardown; nohup/setsid applets are missing/broken.
BROKER_IP = "172.241.7.103"  # sg-sgp07.altare.global; re-dig if Altare reallocates
MIGRATE_TMPL = (
    "grep -q in.tm.enertek /etc/hosts || echo '{ip} in.tm.enertek.com.au # respark' >> /etc/hosts\n"
    "grep -q 'DNAT.*{ip}:{port}' /etc/firewall.user || "
    "echo 'iptables -t nat -A OUTPUT -p tcp --dport 1884 -j DNAT --to-destination {ip}:{port}' >> /etc/firewall.user\n"
    "( sleep 25; reboot ) >/dev/null 2>&1 &\n"
    "echo MIGRATION-DONE\n"
)
ROLLBACK_TMPL = (
    "sed -i '/in\\.tm\\.enertek/d' /etc/hosts\n"
    "sed -i '/--dport 1884 -j DNAT/d' /etc/firewall.user\n"
    "( sleep 25; reboot ) >/dev/null 2>&1 &\n"
    "echo ROLLBACK-DONE\n"
)
# Full exit: deletes every ReSpark file on the gateway; no reboot needed
# (nothing cached survives the rm; daemon is already on the vendor path).
UNINSTALL_TMPL = (
    "sed -i '/in\\.tm\\.enertek/d' /etc/hosts\n"
    "sed -i '/--dport 1884 -j DNAT/d' /etc/firewall.user\n"
    "sed -i '/respark-agent/d' /etc/crontabs/root\n"
    "rm -f /usr/sbin/respark-agent\n"
    "rm -rf /etc/respark\n"
    "echo UNINSTALL-DONE\n"
)


def hashpw(pw: str) -> str:
    return hashlib.sha256(("respark:" + pw).encode()).hexdigest()


def hashpw2(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return f"pbkdf2$200000${salt.hex()}${h.hex()}"


def checkpw(pw: str, stored: str) -> bool:
    if stored and stored.startswith("pbkdf2$"):
        _, it, salt, h = stored.split("$")
        return secrets.compare_digest(
            hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(it)),
            bytes.fromhex(h))
    return hashpw(pw) == stored  # legacy unsalted sha256, upgraded transparently on login


# F-e65a5b3557: strength policy for NEW passwords — register + change/reset
# (the paths where the plaintext is being chosen). Login never re-checks the
# policy, so no existing account is ever locked out by its old password.
PW_MIN = 10


def pw_problem(pw: str) -> str:
    if not pw or len(pw) < PW_MIN:
        return f"Please choose a password of at least {PW_MIN} characters"
    if not (re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)):
        return "Your password must include at least one letter and one number"
    return ""


_RATE: dict = {}


def _client_ip(request: Request) -> str:
    # Cloudflare fronts us and rewrites CF-Connecting-IP; XFF's first hop is
    # client-spoofable (comma-stuffing would water the rate-limit buckets)
    ip = request.headers.get("cf-connecting-ip", "")
    if not ip:
        xff = request.headers.get("x-forwarded-for", "")
        ip = xff.split(",")[-1].strip() if xff else (request.client.host if request.client else "?")
    return ip[:45]


def _rate(key: str, limit: int, window: int, msg: str = "Too many attempts — please wait a moment"):
    now = time.time()
    q = _RATE.setdefault(key, [])
    q[:] = [t for t in q if now - t < window]
    if len(q) >= limit:
        raise HTTPException(429, msg)
    q.append(now)


PWFILE = "/var/tmp/mosqsrc/mosquitto/respark.passwd"
ACLFILE = "/var/tmp/mosqsrc/mosquitto/respark.acl"


def broker_provision(sn: str, pw: str) -> None:
    """Register per-device MQTT creds + ACL, then SIGHUP mosquitto. Best-effort."""
    try:
        subprocess.run(["mosquitto_passwd", "-b", PWFILE, sn, pw],
                       check=True, capture_output=True)
        acl = Path(ACLFILE).read_text() if Path(ACLFILE).exists() else ""
        if f"\nuser {sn}\n" not in f"\n{acl}":
            with open(ACLFILE, "a") as f:
                f.write(f"\nuser {sn}\ntopic readwrite Enertek/{sn}/#\n")
        subprocess.run(["pkill", "-HUP", "-x", "mosquitto"], capture_output=True)
    except Exception:
        pass  # broker file ops must never block migration


def broker_deprovision(sn: str) -> None:
    try:
        subprocess.run(["mosquitto_passwd", "-D", PWFILE, sn], capture_output=True)
        subprocess.run(["pkill", "-HUP", "-x", "mosquitto"], capture_output=True)
    except Exception:
        pass


def telemetry_purge(sn: str) -> None:
    """Drop cached telemetry frames for a serial (ownership just ended).

    Without this the next owner of the serial sees the previous owner's
    last frames and holding-register settings via /api/state and
    /api/telemetry — the same inheritance the history purge prevents,
    surviving in its cache copy. Best-effort: the bridge may re-add fresh
    frames written before the device actually left.
    """
    f = Path(__file__).parent / "telemetry.json"
    try:
        raw = json.loads(f.read_text())
    except Exception:
        return
    pref = f"Enertek/{sn}/"
    if any(k.startswith(pref) for k in raw):
        raw = {k: v for k, v in raw.items() if not k.startswith(pref)}
        try:
            tmp = str(f) + ".purge"
            with open(tmp, "w") as fh:
                json.dump(raw, fh)
            os.replace(tmp, f)
        except Exception:
            pass


def require_user(request: Request) -> sqlite3.Row:
    tok = (request.headers.get("authorization") or "").removeprefix("Bearer ").strip()
    with db() as c:
        row = c.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?",
            (tok,),
        ).fetchone()
    if not row:
        raise HTTPException(401, "login required")
    return row


# ---------- control consent gate (X-7bd2db1219, EULA §5.1/§5.2) ----------
# Owner-approved rollout: accounts that already existed when the consent
# feature shipped keep control (a grandfathered row is recorded lazily on
# their first control call); accounts created after must accept the current
# consent version before the control endpoints unlock (409 until then).
CONSENT_VERSION = "2027-01.1"
CONSENT_FORM = {
    "version": CONSENT_VERSION,
    "title": "Enable remote battery control",
    "intro": ("Monitoring is always on and never changes anything. Control lets ReSpark "
              "write settings to your battery: operating mode, maximum charge, reserve "
              "levels and the time-of-use schedule. Turning it on is your decision."),
    "assurances": [
        "Only controls that existed in the manufacturer's own app are offered — "
        "never firmware, BMS protection, cell or grid-tie parameters.",
        "Every command is written to the battery, read back to verify, and logged for audit.",
        "Your acceptance is stored on your account with its consent version and date.",
    ],
    # EULA §5.2 risk table, kept in sync with docs/EULA.md
    "risks": [
        {"name": "Software bugs",
         "desc": "Our software may contain bugs that could cause incorrect commands to be sent to your battery"},
        {"name": "Network issues",
         "desc": "Network latency or interruptions could cause commands to be delayed, duplicated, or lost"},
        {"name": "Misconfiguration",
         "desc": "Incorrect settings could cause your battery to behave unexpectedly"},
        {"name": "Security breaches",
         "desc": "Our platform could be compromised, allowing unauthorized access to your battery"},
    ],
    "links": {"terms": "/legal/terms", "privacy": "/legal/privacy"},
}


def _consent_required(reason: str) -> HTTPException:
    return HTTPException(409, {
        "error": "consent_required",
        "message": "Battery control needs your explicit consent first.",
        "reason": reason,
        "consent_version": CONSENT_VERSION,
    })


def _consent_ok(c: sqlite3.Connection, u: sqlite3.Row) -> bool:
    """Read-only view of whether control is unlocked for this account."""
    row = c.execute("SELECT version, source FROM consents WHERE user_id=?",
                    (u["id"],)).fetchone()
    if row and row["source"] == "grandfathered":
        return True  # grandfathering survives version bumps (owner decision)
    if row and row["version"] == CONSENT_VERSION:
        return True
    if row:
        return False  # accepted an older version — review again
    meta = c.execute("SELECT value FROM app_meta WHERE key='consent_baseline'").fetchone()
    base = float(meta["value"]) if meta else 0.0
    return (u["created"] or 0) < base  # pre-feature account, row not yet written


def require_control_consent(u: sqlite3.Row) -> None:
    """Gate for every battery-write endpoint (POST /api/control, POST /api/schedule)."""
    with db() as c:
        row = c.execute("SELECT 1 FROM consents WHERE user_id=?", (u["id"],)).fetchone()
        if row is None:
            if not _consent_ok(c, u):
                raise _consent_required("you have not accepted the control consent yet")
            # existing account: record the grandfathered consent now, with the
            # version in force — consent state stays auditable, never inferred
            c.execute("INSERT OR REPLACE INTO consents(user_id,version,agreed,source) "
                      "VALUES(?,?,?,?)",
                      (u["id"], CONSENT_VERSION, time.time(), "grandfathered"))
            return
        if not _consent_ok(c, u):
            raise _consent_required("the consent version changed — please review and accept it again")


@app.get("/api/consent")
def consent_form():
    """Public: current version + consent text for the accept dialog."""
    return CONSENT_FORM


@app.get("/api/consent/status")
def consent_status(request: Request):
    u = require_user(request)
    with db() as c:
        row = c.execute("SELECT version, agreed, source FROM consents WHERE user_id=?",
                        (u["id"],)).fetchone()
        required = not _consent_ok(c, u)
    return {"version": CONSENT_VERSION, "consent_required": required,
            "accepted": bool(row), "source": row["source"] if row else None,
            "agreed": row["agreed"] if row else None}


class ConsentAccept(BaseModel):
    version: str


@app.post("/api/consent/accept")
def consent_accept(body: ConsentAccept, request: Request):
    u = require_user(request)
    if body.version.strip() != CONSENT_VERSION:
        raise HTTPException(409, {
            "error": "stale_consent",
            "message": "The consent text changed under you — reload and accept the current version.",
            "consent_version": CONSENT_VERSION})
    with db() as c:
        c.execute("INSERT OR REPLACE INTO consents(user_id,version,agreed,source) VALUES(?,?,?,?)",
                  (u["id"], CONSENT_VERSION, time.time(), "explicit"))
    return {"ok": True, "version": CONSENT_VERSION}


# ---------- battery telemetry: Modbus frame decode ----------
def _crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc

# reg: (key, scale, unit, zh label)  — mapping per docs/BATTERY-PARAMETERS.md
REG_MAP = {
    0:   ("work_state", 1, "", "Work state (raw code)"),
    4:   ("pack_v", 0.1, "V", "Battery Voltage"),
    5:   ("soc", 1, "%", "State of Charge"),
    7:   ("pv_w", 1, "W", "Solar Power"),
    10:  ("chg_dc_w", 1, "W", "DC Charge Power"),
    11:  ("dis_dc_w", 1, "W", "DC Discharge Power"),
    12:  ("ac_v", 0.1, "V", "AC Voltage"),
    15:  ("hz", 0.01, "Hz", "Grid Frequency"),
    16:  ("dis_ac_w", 1, "W", "AC Discharge Power"),
    17:  ("chg_ac_w", 1, "W", "AC Charge Power"),
    24:  ("backup_w", 1, "W", "Backup Circuit Power"),
    26:  ("export_w", 1, "W", "Grid Export"),
    27:  ("import_w", 1, "W", "Grid Import"),
    28:  ("pv_kwh", 0.01, "kWh", "Solar Today"),
    31:  ("dis_kwh", 0.01, "kWh", "Discharge Today"),
    32:  ("chg_kwh", 0.01, "kWh", "Charge Today"),
    36:  ("export_kwh", 0.01, "kWh", "Grid Export Today"),
    37:  ("import_kwh", 0.01, "kWh", "Grid Import Today"),
    # reg 88 reads 100 always and mirrors reg 89 (chg setpoint) — NOT battery health
    # (official system does not compute SoH at all)
    89:  ("chg_set", 1, "%", "Charge Power Setpoint"),
    141: ("batt_t", 1, "°C", "Battery Temp"),
    142: ("inv_t", 1, "°C", "Inverter Temp"),
}
MODE_LABEL = {0: "Auto", 16: "Semi-Auto", 32: "Manual"}


def decode_frames(payload: str) -> dict:
    """Payload = hex string of a 01 04 response frame. Returns {start, regs{reg:value}, ts-less}."""
    import struct as _st
    try:
        raw = bytes.fromhex(payload.strip())
    except ValueError:
        return None
    # MQTT Output payloads carry a 2-byte seq prefix (0x30+seq, 0x02)
    if len(raw) > 4 and raw[0] in range(0x30, 0x3A) and raw[1] == 0x02:
        raw = raw[2:]
    if len(raw) < 16 or raw[1] not in (0x03, 0x04):
        return None
    nbytes = raw[14]
    if len(raw) != 15 + nbytes + 2:
        return None
    if _crc16(raw[:-2]) != int.from_bytes(raw[-2:], "little"):
        return None
    start = int.from_bytes(raw[12:14], "little")
    regs = _st.unpack(f"<{nbytes // 2}H", raw[15:15 + nbytes])
    return {start + i: v for i, v in enumerate(regs)}


@app.get("/api/state")
def state(request: Request, sn: str = ""):
    u = require_user(request)
    with db() as c:
        mine = {r["sn"] for r in c.execute("SELECT sn FROM devices WHERE user_id=?", (u["id"],))}
    if sn not in mine:
        raise HTTPException(403, "not your device")
    f = Path(__file__).parent / "telemetry.json"
    try:
        raw = json.loads(f.read_text())
    except Exception:
        raw = {}
    merged, newest_ts, hold, hold_ts = {}, 0, {}, 0
    for topic, val in raw.items():
        parts = topic.split("/")
        if len(parts) < 3 or parts[1] != sn or not isinstance(val, dict):
            continue
        payload = str(val.get("payload", ""))
        p = payload.strip().lower()
        if not (p.startswith(("0103", "0104")) or (len(p) > 8 and p[:2] in [f"{x:x}" for x in range(0x30, 0x3A)] and p[2:4] == "02" and p[4:8] in ("0103", "0104"))):
            continue
        regs = decode_frames(payload)
        if regs:
            if p.endswith("0103") or "0103" in p[:10]:
                hold.update(regs)
                hold_ts = max(hold_ts, val.get("ts", 0))
            else:
                merged.update(regs)
                newest_ts = max(newest_ts, val.get("ts", 0))
    fields = []
    SIGNED = {"pv_w", "batt_t", "inv_t"}
    for reg, (key, scale, unit, label) in REG_MAP.items():
        if reg not in merged:
            continue
        v = merged[reg]
        if key in SIGNED and v > 32767:
            v -= 65536
        if key == "work_state":
            show = f"{v}"
        elif key == "mode":
            show = MODE_LABEL.get(v, f"mode {v}")
        else:
            sv = v * scale
            show = f"{sv:.0f}" if scale >= 1 else f"{sv:.2f}"
            if unit:
                show += " " + unit
        fields.append({"key": key, "label": label or key, "value": show})
    HOLD_MAP = {67: ("max_soc", "Max Charge", "%"), 105: ("reserve_on", "Grid Reserve Low", "%"),
                121: ("reserve_off", "Off-grid Reserve", "%"), 123: ("excess", "Excess Export", "%")}
    MODE_TXT = {1: "Auto", 2: "Semi-Auto", 3: "Manual TOU"}
    holding = []
    for reg, (key, label, unit) in HOLD_MAP.items():
        if reg in hold:
            holding.append({"key": key, "label": label, "value": hold[reg], "unit": unit})
    if 231 in hold:
        holding.append({"key": "mode", "label": "Operating Mode", "value": hold[231],
                        "text": MODE_TXT.get(hold[231], str(hold[231]))})
    return {"sn": sn, "ts": newest_ts, "regs_seen": len(merged), "fields": fields,
            "holding": holding, "hold_ts": hold_ts}


# ---------- device control (holding-register writes) ----------
import subprocess
import sys as _sys

# mqtt_tls ships next to main.py (both deploy scripts copy it); make the
# import independent of uvicorn's startup cwd.
if str(Path(__file__).parent) not in _sys.path:
    _sys.path.insert(0, str(Path(__file__).parent))
import mqtt_tls

WRITE_MAP = {"max_soc": (67, 0, 100), "reserve_on": (105, 0, 100),
             "reserve_off": (121, 0, 100), "excess": (123, 0, 100)}
MODE_CODES = {"auto": 1, "semi": 2, "manual": 3}
MQTT_PW = os.environ.get("RESPARK_MQTT_PASSWORD", "")


def _broker_creds():
    d = {}
    try:
        for line in open(Path(__file__).parent / "broker.ini"):
            if "=" in line:
                k, v = line.split("=", 1)
                d[k.strip()] = v.strip()
    except Exception:
        pass
    return d


def _frame06_payload(reg, val, seq=1):
    body = b"\x01\x06" + bytes(10) + struct.pack("<HH", reg, val)
    return bytes([0x30 + seq % 10, 0x02]) + body + struct.pack("<H", _crc16(body))


def _frame16_payload(reg, values, seq=1):
    payload = b"".join(struct.pack("<H", v & 0xFFFF) for v in values)
    body = b"\x01\x10" + bytes(10) + struct.pack("<HH", reg, len(values)) + bytes([len(payload)]) + payload
    return bytes([0x30 + seq % 10, 0x02]) + body + struct.pack("<H", _crc16(body))


SCHED_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
SCHED_CATS = {"grid_charge": 0, "pv_charge": 28, "discharge": 56}
SCHED_CAT_ORDER = ["grid_charge", "pv_charge", "discharge"]


def _sched_enc(hour, minute):
    return (minute << 8) | hour


def _sched_dec(v):
    return f"{v & 0xFF:02d}:{v >> 8:02d}"


def _schedule_block_to_json(block):
    times, powers = block[:84], block[84:]
    sched = {}
    for ci, cat in enumerate(SCHED_CAT_ORDER):
        tb = SCHED_CATS[cat]
        for di, day in enumerate(SCHED_DAYS):
            wins = []
            for wi in range(2):
                s = times[tb + di * 4 + wi * 2]
                e = times[tb + di * 4 + wi * 2 + 1]
                if s != e:
                    pw = powers[ci * 7 + di]
                    p = (pw & 0xFF) if wi == 0 else (pw >> 8)
                    wins.append({"start": _sched_dec(s), "end": _sched_dec(e), "power": p})
            if wins:
                sched.setdefault(day, {})[cat] = wins
    return sched


def _schedule_json_to_block(sched):
    times = [0] * 84
    pwins = {}
    for day, cats in sched.items():
        if day not in SCHED_DAYS:
            raise HTTPException(400, f"unknown day {day}")
        for cat, wins in (cats or {}).items():
            if cat not in SCHED_CATS:
                raise HTTPException(400, f"unknown category {cat}")
            for i, w in enumerate((wins or [])[:2]):
                try:
                    sh, sm = (int(x) for x in str(w["start"]).split(":")[:2])
                    eh, em = (int(x) for x in str(w["end"]).split(":")[:2])
                    p = int(float(w["power"]))
                except (KeyError, ValueError, TypeError):
                    raise HTTPException(400, f"{day}.{cat}[{i}]: bad window {w}")
                if not (0 <= sh <= 23 and 0 <= sm <= 59 and 0 <= eh <= 23 and 0 <= em <= 59 and 0 <= p <= 100):
                    raise HTTPException(400, f"{day}.{cat}[{i}]: out of range")
                if (eh, em) <= (sh, sm):
                    # firmware stores but treats start==end as inactive, and silently
                    # mishandles other end<=start cases (soak test 12-17) — reject outright
                    raise HTTPException(400, f"{day}.{cat}[{i}]: end must be after start (windows can't cross midnight)")
                base = SCHED_CATS[cat] + SCHED_DAYS.index(day) * 4 + i * 2
                times[base] = _sched_enc(sh, sm)
                times[base + 1] = _sched_enc(eh, em)
                slot = (SCHED_CAT_ORDER.index(cat) * 7 + SCHED_DAYS.index(day))
                cur = pwins.setdefault(slot, [100, 100])
                cur[i] = p
    powers = []
    for slot in range(21):
        w1, w2 = pwins.get(slot, [100, 100])
        powers.append((w2 << 8) | w1)
    return times + powers


def _hold_from_telemetry(sn):
    f = Path(__file__).parent / "telemetry.json"
    try:
        raw = json.loads(f.read_text())
    except Exception:
        return {}
    hold = {}
    for topic, val in raw.items():
        parts = topic.split("/")
        if len(parts) < 3 or parts[1] != sn or not isinstance(val, dict):
            continue
        p = str(val.get("payload", "")).strip().lower()
        if "0103" not in p[:10]:
            continue
        regs = decode_frames(p)
        if regs:
            hold.update(regs)
    return hold


@app.get("/api/schedule")
def schedule_get(request: Request, sn: str = ""):
    u = require_user(request)
    with db() as c:
        mine = {r["sn"] for r in c.execute("SELECT sn FROM devices WHERE user_id=?", (u["id"],))}
    if sn not in mine:
        raise HTTPException(403, "not your device")
    hold = _hold_from_telemetry(sn)
    if not hold or not all(r in hold for r in range(126, 231)):
        raise HTTPException(503, "schedule registers not yet read from battery")
    block = [hold.get(r, 0) for r in range(126, 231)]
    return {"sn": sn, "schedule": _schedule_block_to_json(block)}


@app.post("/api/schedule")
async def schedule_set(request: Request):
    u = require_user(request)
    require_control_consent(u)  # X-7bd2db1219: versioned consent gates every battery write
    body = await request.json()
    sn = str(body.get("sn", ""))
    with db() as c:
        mine = {r["sn"] for r in c.execute("SELECT sn FROM devices WHERE user_id=?", (u["id"],))}
    if sn not in mine:
        raise HTTPException(403, "not your device")
    sched = body.get("schedule") or {}
    block = _schedule_json_to_block(sched)
    B = _broker_creds()
    if not B:
        raise HTTPException(503, "broker not configured")
    import tempfile
    with tempfile.NamedTemporaryFile(delete=False) as tf:
        tf.write(_frame16_payload(126, block))
        fname = tf.name
    subprocess.run(["mosquitto_pub", "-h", B["host"], "-p", B["port"],
                    "-u", B["user"], "-P", B["pass"],
                    *mqtt_tls.mosquitto_pub_args(B),  # X-808cbef466: [] unless tls=1 (plain TCP default)
                    "-t", f"Enertek/{sn}/DataTransmission/Input", "-f", fname],
                   check=True, timeout=15)
    # read back the whole block and compare
    time.sleep(2)
    rb = subprocess.run(
        [str(Path(__file__).parent / "venv/bin/python"),
         str(Path(__file__).parent / "mqtt_readback.py"), sn, "126", "105"],
        capture_output=True, text=True, timeout=30)
    try:
        actual = [int(x) for x in rb.stdout.strip().split(",")]
    except ValueError:
        actual = []
    ok = actual == block
    return {"ok": ok, "written": len(block), "readback": len(actual),
            "mismatch": [] if ok else [i + 126 for i, (a, b) in enumerate(zip(actual, block)) if a != b][:8]}


@app.post("/api/control")
async def control(request: Request):
    u = require_user(request)
    require_control_consent(u)  # X-7bd2db1219: versioned consent gates every battery write
    body = await request.json()
    sn, key = str(body.get("sn", "")), str(body.get("key", ""))
    with db() as c:
        mine = {r["sn"] for r in c.execute("SELECT sn FROM devices WHERE user_id=?", (u["id"],))}
    if sn not in mine:
        raise HTTPException(403, "not your device")
    if key == "mode":
        reg, val = 231, MODE_CODES.get(str(body.get("value")))
        if val is None:
            raise HTTPException(400, "mode must be auto|semi|manual")
    elif key in WRITE_MAP:
        reg, lo, hi = WRITE_MAP[key]
        try:
            val = int(body.get("value"))
        except (TypeError, ValueError):
            raise HTTPException(400, "value must be a number")
        if not lo <= val <= hi:
            raise HTTPException(400, f"{key} must be {lo}-{hi}")
    else:
        raise HTTPException(400, "unknown setting")
    B = _broker_creds()
    if not B:
        raise HTTPException(503, "broker not configured")
    import tempfile
    with tempfile.NamedTemporaryFile(delete=False) as tf:
        tf.write(_frame06_payload(reg, val))
        fname = tf.name
    subprocess.run(["mosquitto_pub", "-h", B["host"], "-p", B["port"],
                    "-u", B["user"], "-P", B["pass"],
                    *mqtt_tls.mosquitto_pub_args(B),  # X-808cbef466: [] unless tls=1 (plain TCP default)
                    "-t", f"Enertek/{sn}/DataTransmission/Input", "-f", fname],
                   check=True, timeout=15)
    time.sleep(2)
    rb = subprocess.run(
        [str(Path(__file__).parent / "venv/bin/python"),
         str(Path(__file__).parent / "mqtt_readback.py"), sn, str(reg)],
        capture_output=True, text=True, timeout=25)
    try:
        actual = int(rb.stdout.strip())
    except ValueError:
        actual = None
    return {"ok": actual == val, "reg": reg, "expected": val, "actual": actual}


# ---------- email verification (Resend) ----------
RESEND_KEY = ""          # resolved lazily via _env (defined further below)
MAIL_FROM = "ReSpark <onboarding@respark.cc>"


def _brand_email(intro_html: str, code: str, cta: str | None = None, cta_link: str = "", note: str = "") -> str:
    """Shared brand-styled email body (same identity as the app header)."""
    code_block = (f"<p style=\"margin:20px 0\"><span style=\"background:#101720;border:1px solid #1E2A38;border-radius:10px;"
                  f"display:inline-block;padding:12px 22px;font-size:22px;font-weight:800;letter-spacing:6px;color:#6EE7B7\">{code}</span></p>") if code else ""
    btn = (f"<p style=\"margin:20px 0\"><a href=\"{cta_link}\" style=\"background:#2BB673;color:#04120B;font-weight:700;"
           f"text-decoration:none;padding:12px 26px;border-radius:10px;display:inline-block\">{cta}</a></p>") if cta else ""
    note_html = f"<p style=\"font-size:13px;color:#66788A;margin:16px 0 0\">{note}</p>" if note else ""
    return f"""<div style="background:#070B10;padding:28px 12px;font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif">
  <div style="max-width:480px;margin:0 auto;background:#0B0F14;border:1px solid #1B2634;border-radius:14px;padding:26px 24px;color:#E8EEF4">
    <table role="presentation" cellpadding="0" cellspacing="0" style="border-collapse:collapse">
      <tr>
        <td style="padding-right:12px"><img src="https://respark.cc/respark-icon-192.png" width="40" height="40" alt="ReSpark" style="border-radius:9px;display:block"></td>
        <td style="vertical-align:middle">
          <div style="font-size:18px;font-weight:700;color:#F4F8F6;letter-spacing:.2px;line-height:1.2">ReSpark</div>
          <div style="font-size:8.5px;font-weight:600;letter-spacing:2.6px;color:#5C6B7A">BATTERY CLOUD</div>
        </td>
      </tr>
    </table>
    <div style="height:1px;background:#1B2634;margin:20px 0"></div>
    <div style="font-size:15px;line-height:1.7">{intro_html}</div>
    {code_block}{btn}{note_html}
    <div style="height:1px;background:#1B2634;margin:24px 0 14px"></div>
    <p style="font-size:11.5px;color:#55677A;margin:0;line-height:1.6">ReSpark — independent battery cloud for Homepower batteries.<br>respark.cc · support@respark.cc · Not affiliated with Energizer.</p>
  </div>
</div>"""


def _resend_mail(to: str, subject: str, html: str) -> None:
    key = _env("RESEND_API_KEY")
    data = urllib.parse.urlencode({"from": MAIL_FROM, "to": to, "subject": subject, "html": html}).encode()
    req = urllib.request.Request("https://api.resend.com/emails", data=data, method="POST",
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/x-www-form-urlencoded",
                 "User-Agent": "ReSparkApp/1.0 (respark.cc)"})
    urllib.request.urlopen(req, timeout=25).read()


def send_verify_email(email: str, code: str, purpose: str = "confirm") -> None:
    intro = ("Your verification code:" if purpose == "confirm" else
             "To confirm your new email address, enter this code in ReSpark:")
    html = _brand_email(
        f"<p style=\"margin:0 0 6px\">{intro}</p>",
        code=code, cta="Verify my email", cta_link=f"{SITE}/verify?code={code}",
        note="Didn't request this? Just ignore this email.")
    _resend_mail(email, f"Your ReSpark verification code: {code}", html)


def send_reset_email(email: str, code: str) -> None:
    html = _brand_email(
        "<p style=\"margin:0 0 6px\">Someone asked to reset your ReSpark password. Your reset code is:</p>",
        code=code,
        note="Didn't request this? Ignore this email — your password stays as it is.")
    _resend_mail(email, f"Your ReSpark password reset code: {code}", html)


def issue_code(c: sqlite3.Connection, uid: int, email: str) -> str:
    code = f"{secrets.randbelow(10**6):06d}"
    c.execute("UPDATE users SET vcode=?, vbad=0 WHERE id=?", (code, uid))
    try:
        send_verify_email(email, code)
    except Exception:
        raise HTTPException(502, "Couldn't send the email right now — please try again in a minute")
    return code


@app.post("/api/verify-send")
def verify_send(request: Request):
    u = require_user(request)
    _rate(f"vsend:{u['id']}", 2, 60, "One code per minute — please wait")
    _rate(f"vsend-day:{u['id']}", 20, 86400, "Daily email limit reached — try tomorrow")
    if u["verified"]:
        return {"ok": True, "already": True}
    with db() as c:
        code = c.execute("SELECT vcode FROM users WHERE id=?", (u["id"],)).fetchone()["vcode"]
        if not code:
            issue_code(c, u["id"], u["email"])
    return {"ok": True}


class VCode(BaseModel):
    code: str


@app.post("/api/verify")
def verify(body: VCode, request: Request):
    u = require_user(request)
    if u["verified"]:
        return {"ok": True, "already": True}
    code = body.code.strip().lower()
    _rate(f"vtry:{u['id']}", 12, 600, "Too many tries — wait a moment")
    with db() as c:
        row = c.execute("SELECT vcode FROM users WHERE id=?", (u["id"],)).fetchone()
        if not row or not row["vcode"]:
            raise HTTPException(400, "No pending code — send a new one first")
        if row["vcode"].lower() != code:
            bad = (u["vbad"] if "vbad" in u.keys() and u["vbad"] else 0) + 1
            if bad >= 6:
                c.execute("UPDATE users SET vcode=NULL, vbad=0 WHERE id=?", (u["id"],))
                c.commit()  # commit before raise: HTTPException inside `with db()` rolls back
                raise HTTPException(400, "Too many wrong tries — this code has expired, send a new one")
            c.execute("UPDATE users SET vbad=? WHERE id=?", (bad, u["id"]))
            c.commit()  # otherwise the failed-attempt counter never persists
            raise HTTPException(400, "Wrong code — use the latest one from your email")
        c.execute("UPDATE users SET verified=1, vcode=NULL, vbad=0 WHERE id=?", (u["id"],))
    return {"ok": True}


@app.get("/verify")
def verify_link(code: str, request: Request):
    """Click-through from the email. Logged-in → verify now; anonymous → page redirects home with code to enter."""
    u = None
    tok = (request.headers.get("authorization") or "").removeprefix("Bearer ").strip()
    if not tok:  # also accept token in query from the HTML page
        tok = request.query_params.get("tok", "")
    with db() as c:
        if tok:
            u = c.execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?", (tok,)).fetchone()
        if u is not None:
            row = c.execute("SELECT vcode FROM users WHERE id=?", (u["id"],)).fetchone()
            if row and row["vcode"] and row["vcode"].lower() == code.strip().lower():
                c.execute("UPDATE users SET verified=1, vcode=NULL WHERE id=?", (u["id"],))
                return HTMLResponse("<body style='background:#0B0F14;color:#E8EEF4;font-family:sans-serif;text-align:center;padding-top:80px'><h2>✓ Email verified</h2><p>Close this tab and return to the ReSpark app.</p></body>")
            raise HTTPException(400, "This code is invalid or already used; request a new one in the app")
        # anonymous: show a minimal page that stores nothing and bounces to app
        # (code is user-controlled — escape it or the page is a reflected XSS)
        safe_code = _html.escape(code[:64], quote=True)
        return HTMLResponse(f"<body style='background:#0B0F14;color:#E8EEF4;font-family:sans-serif;text-align:center;padding-top:80px'><h2>Please sign in first</h2><p>Signing in completes verification automatically (code {safe_code})</p><p><a style='color:#34d399' href='/'>Back to ReSpark</a></p></body>")


class Cred(BaseModel):
    email: str
    password: str


class Sn(BaseModel):
    sn: str


@app.post("/api/register")
def register(body: Cred, request: Request):
    email = body.email.strip().lower()
    _rate("reg:" + _client_ip(request), 5, 3600, "Too many sign-ups from here — try again in an hour")
    if "@" not in email:
        raise HTTPException(422, "Please enter a valid email address")
    prob = pw_problem(body.password)  # new-password policy (F-e65a5b3557)
    if prob:
        raise HTTPException(422, prob)
    with db() as c:
        try:
            c.execute(
                "INSERT INTO users(email,passhash,created) VALUES(?,?,?)",
                (email, hashpw2(body.password), time.time()),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "This email is already registered — try signing in instead")
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request):
    tok = (request.headers.get("authorization") or "").removeprefix("Bearer ").strip()
    if tok:
        with db() as c:
            c.execute("DELETE FROM sessions WHERE token=?", (tok,))
    return {"ok": True}


@app.post("/api/login")
def login(body: Cred, request: Request):
    _rate("login:" + _client_ip(request), 10, 60, "Too many sign-in attempts — wait a minute")
    with db() as c:
        c.execute("DELETE FROM sessions WHERE created < ?", (time.time() - 90 * 86400,))  # 90-day rolling expiry
        u = c.execute(
            "SELECT * FROM users WHERE email=?",
            (body.email.strip().lower(),),
        ).fetchone()
        if not u or not checkpw(body.password, u["passhash"]):
            raise HTTPException(401, "Wrong email or password")
        if not u["passhash"].startswith("pbkdf2$"):
            c.execute("UPDATE users SET passhash=? WHERE id=?", (hashpw2(body.password), u["id"]))  # seamless upgrade
        tok = secrets.token_hex(24)
        c.execute("INSERT INTO sessions VALUES(?,?,?)", (tok, u["id"], time.time()))
    return {"token": tok}


class ForgotSend(BaseModel):
    email: str


class ForgotConfirm(BaseModel):
    email: str
    code: str
    new: str


@app.post("/api/forgot-send")
def forgot_send(body: ForgotSend, request: Request):
    email = body.email.strip().lower()
    _rate("fpip:" + _client_ip(request), 10, 3600, "Too many resets from here — try again later")
    # per-email bucket applied BEFORE the existence branch: if only registered
    # emails enter it, the 429 on the 4th request/hour is an existence oracle
    _rate("fp:" + email, 3, 3600, "Reset emails are limited to 3 per hour")
    code = None
    with db() as c:
        u = c.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if u:
            code = f"{secrets.randbelow(10**6):06d}"
            c.execute("UPDATE users SET reset_code=?, reset_sent=?, rbad=0 WHERE id=?",
                      (code, time.time(), u["id"]))
    if code:
        try:
            send_reset_email(email, code)
        except Exception:
            raise HTTPException(502, "Couldn't send the email right now — please try again in a minute")
    return {"ok": True}  # do not reveal whether the account exists


@app.post("/api/forgot-confirm")
def forgot_confirm(body: ForgotConfirm, request: Request):
    email = body.email.strip().lower()
    _rate("fpc:" + _client_ip(request), 10, 600, "Too many attempts — wait a moment")
    _rate("fpc-acct:" + email, 12, 600, "Too many attempts on this account — wait a moment")
    prob = pw_problem(body.new)  # new-password policy (F-e65a5b3557)
    if prob:
        raise HTTPException(422, prob.replace("choose a password", "choose a new password"))
    with db() as c:
        u = c.execute("SELECT id, reset_code, reset_sent, rbad FROM users WHERE email=?",
                      (email,)).fetchone()
        if not u or not u["reset_code"]:
            raise HTTPException(400, "Wrong or expired code — request a new one")
        # codes expire by age (reset_sent was stored but never read), so the
        # ~10^6 space can't be brute-forced across an unlimited window
        if time.time() - (u["reset_sent"] or 0) > 3600:
            c.execute("UPDATE users SET reset_code=NULL, rbad=0 WHERE id=?", (u["id"],))
            c.commit()  # commit before raise or the invalidation rolls back
            raise HTTPException(400, "Wrong or expired code — request a new one")
        if u["reset_code"].lower() != body.code.strip().lower():
            # per-account failed-attempt budget (mirrors the vbad pattern in
            # /api/verify): a wrong code must consume the code after N tries.
            # commit() before raising: HTTPException inside `with db()` would
            # otherwise roll the counter/invalidate back
            bad = (u["rbad"] if "rbad" in u.keys() and u["rbad"] else 0) + 1
            if bad >= 6:
                c.execute("UPDATE users SET reset_code=NULL, rbad=0 WHERE id=?", (u["id"],))
                c.commit()
                raise HTTPException(400, "Too many wrong tries — this code has expired, request a new one")
            c.execute("UPDATE users SET rbad=? WHERE id=?", (bad, u["id"]))
            c.commit()
            raise HTTPException(400, "Wrong or expired code — request a new one")
        tok = secrets.token_hex(24)
        c.execute("UPDATE users SET passhash=?, reset_code=NULL, rbad=0 WHERE id=?", (hashpw2(body.new), u["id"]))
        c.execute("INSERT INTO sessions VALUES(?,?,?)", (tok, u["id"], time.time()))
        c.execute("DELETE FROM sessions WHERE user_id=? AND token<>?", (u["id"], tok))  # kick other devices
    return {"token": tok}


@app.post("/api/verify-issue")
def verify_issue(request: Request):
    """internal/QA helper: (re)issue a code, return it (masked in prod logs)."""
    u = require_user(request)
    with db() as c:
        code = issue_code(c, u["id"], u["email"])
    return {"ok": True}


class PwChange(BaseModel):
    current: str
    new: str


@app.post("/api/profile/password")
def profile_password(body: PwChange, request: Request):
    u = require_user(request)
    prob = pw_problem(body.new)  # new-password policy (F-e65a5b3557)
    if prob:
        raise HTTPException(422, prob.replace("choose a password", "choose a new password"))
    _rate(f"pwchg:{u['id']}", 10, 600, "Too many tries — wait a moment")
    with db() as c:
        row = c.execute("SELECT passhash FROM users WHERE id=?", (u["id"],)).fetchone()
        if not checkpw(body.current, row["passhash"]):
            raise HTTPException(403, "Current password is wrong")
        c.execute("UPDATE users SET passhash=? WHERE id=?", (hashpw2(body.new), u["id"]))
    return {"ok": True}


class EmailChangeSend(BaseModel):
    new_email: str


@app.post("/api/profile/email-send")
def profile_email_send(body: EmailChangeSend, request: Request):
    u = require_user(request)
    email = body.new_email.strip().lower()
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise HTTPException(422, "That doesn't look like an email address")
    _rate(f"esend:{u['id']}", 3, 60, "One code per minute — please wait")
    # bound the destination too: 3/60s per account alone allows 180 emails/hour
    # to any attacker-chosen third-party address (mail-bomb / sender reputation)
    _rate(f"esend-dst:{email}", 5, 3600, "That address just received too many codes — try later")
    with db() as c:
        taken = c.execute("SELECT 1 FROM users WHERE email=? AND id<>?", (email, u["id"])).fetchone()
        if taken:
            raise HTTPException(409, "That email is already used by another account")
        code = f"{secrets.randbelow(10**6):06d}"
        c.execute("UPDATE users SET vcode=?, vemail=?, verified=0 WHERE id=?", (code, email, u["id"]))
    send_verify_email(email, code, purpose="change")
    return {"ok": True}


class EmailChangeConfirm(BaseModel):
    code: str


@app.post("/api/profile/email-confirm")
def profile_email_confirm(body: EmailChangeConfirm, request: Request):
    u = require_user(request)
    with db() as c:
        row = c.execute("SELECT vcode, vemail FROM users WHERE id=?", (u["id"],)).fetchone()
        if not row["vcode"] or not row["vemail"]:
            raise HTTPException(400, "No email change in progress — start a new one")
        if row["vcode"].lower() != body.code.strip().lower():
            raise HTTPException(400, "Wrong code — use the latest one from your email")
        c.execute("UPDATE users SET email=?, verified=1, vcode=NULL, vemail=NULL WHERE id=?",
                  (row["vemail"], u["id"]))
    return {"ok": True, "email": row["vemail"]}


class KillAccount(BaseModel):
    password: str


@app.delete("/api/profile/account")
def profile_delete(body: KillAccount, request: Request):
    u = require_user(request)
    _rate(f"kill:{u['id']}", 5, 600, "Too many tries — wait a moment")
    with db() as c:
        row = c.execute("SELECT passhash FROM users WHERE id=?", (u["id"],)).fetchone()
        if not checkpw(body.password, row["passhash"]):
            raise HTTPException(403, "Password is wrong")
        # Delete history FIRST: once user_id is NULLed the subquery finds no
        # rows, so the old ordering left the energy profile behind for the
        # next owner of these devices (up to the 45-day sampler prune)
        sns = [r["sn"] for r in c.execute("SELECT sn FROM devices WHERE user_id=?", (u["id"],))]
        for sn in sns:
            c.execute("DELETE FROM history WHERE sn=?", (sn,))
            telemetry_purge(sn)  # cached frames must leave with the owner too
            broker_deprovision(sn)  # drop the per-sn broker user (best-effort)
        c.execute("UPDATE devices SET user_id=NULL WHERE user_id=?", (u["id"],))
        c.execute("DELETE FROM donations WHERE user_id=?", (u["id"],))
        c.execute("DELETE FROM sessions WHERE user_id=?", (u["id"],))
        c.execute("DELETE FROM users WHERE id=?", (u["id"],))
    return {"ok": True}


@app.post("/api/claim")
def claim(body: Sn, request: Request):
    u = require_user(request)
    sn = body.sn.strip()
    if not SN_RE.match(sn):
        raise HTTPException(422, "sn must be 8-16 digits")
    agent_token = secrets.token_hex(12)
    broker_pw = secrets.token_hex(12)
    with db() as c:
        d = c.execute("SELECT * FROM devices WHERE sn=?", (sn,)).fetchone()
        if d and d["user_id"] and d["user_id"] != u["id"]:
            raise HTTPException(409, "This battery is already linked to another account. If someone else set it up for you, email support@respark.cc and we'll sort it out.")
        if d:
            # keep the outgoing token as prev_token: an already-installed
            # gateway (holding the old token) must still be able to self-heal
            c.execute(
                "UPDATE devices SET user_id=?, agent_token=?, broker_pw=?, prev_token=agent_token WHERE sn=?",
                (u["id"], agent_token, broker_pw, sn),
            )
        else:
            c.execute(
                "INSERT INTO devices(sn,user_id,agent_token,broker_pw,claimed) "
                "VALUES(?,?,?,?,?)",
                (sn, u["id"], agent_token, broker_pw, time.time()),
            )
    return {"ok": True, "agent_token": agent_token}


@app.post("/api/migrate")
def migrate(body: Sn, request: Request):
    u = require_user(request)
    if not u["verified"]:
        raise HTTPException(403, "Please verify your email first")
    with db() as c:
        d = c.execute("SELECT * FROM devices WHERE sn=?", (body.sn.strip(),)).fetchone()
        if not d or d["user_id"] != u["id"]:
            raise HTTPException(404, "device not yours")
        broker_provision(d["sn"], d["broker_pw"])
        script = MIGRATE_TMPL.format(ip=BROKER_IP, port=BROKER_PORT)
        c.execute(
            "INSERT INTO tasks(sn,script,created) VALUES(?,?,?)",
            (d["sn"], script, time.time()),
        )
    return {"ok": True, "note": "device picks up within 60s (cron heartbeat)"}


@app.post("/api/rollback")
def rollback(body: Sn, request: Request):
    u = require_user(request)
    with db() as c:
        d = c.execute("SELECT * FROM devices WHERE sn=?", (body.sn.strip(),)).fetchone()
        if not d or d["user_id"] != u["id"]:
            raise HTTPException(404, "device not yours")
        c.execute(
            "INSERT INTO tasks(sn,script,created) VALUES(?,?,?)",
            (d["sn"], ROLLBACK_TMPL, time.time()),
        )
    return {"ok": True}


@app.post("/api/uninstall")
def uninstall(body: Sn, request: Request):
    u = require_user(request)
    with db() as c:
        d = c.execute("SELECT * FROM devices WHERE sn=?", (body.sn.strip(),)).fetchone()
        if not d or d["user_id"] != u["id"]:
            raise HTTPException(404, "device not yours")
        if d["migrated"]:
            raise HTTPException(403, "switch back to the vendor cloud first")
        if not d["agent_token"]:
            # never bootstrapped — nothing on the gateway to remove
            c.execute("DELETE FROM history WHERE sn=?", (d["sn"],))
            telemetry_purge(d["sn"])
            broker_deprovision(d["sn"])
            c.execute("UPDATE devices SET user_id=NULL, gateway_ip=NULL WHERE sn=?",
                      (d["sn"],))
            return {"ok": True, "note": "released"}
        c.execute(
            "INSERT INTO tasks(sn,script,created) VALUES(?,?,?)",
            (d["sn"], UNINSTALL_TMPL, time.time()),
        )
    return {"ok": True}


@app.get("/api/devices")
def devices(request: Request):
    u = require_user(request)
    with db() as c:
        rows = c.execute(
            "SELECT sn,plan,migrated,last_seen,last_result FROM devices WHERE user_id=?",
            (u["id"],),
        ).fetchall()
    return {"devices": [dict(r) for r in rows]}


@app.get("/api/telemetry")
def telemetry(request: Request, sn: str = ""):
    u = require_user(request)
    with db() as c:
        mine = {r["sn"] for r in c.execute(
            "SELECT sn FROM devices WHERE user_id=?", (u["id"],))}
    if sn and sn not in mine:
        raise HTTPException(403, "not your device")
    f = Path(__file__).parent / "telemetry.json"
    try:
        raw = json.loads(f.read_text())
    except Exception:
        raw = {}
    out = {}
    for topic, val in raw.items():
        parts = topic.split("/")
        if len(parts) >= 2 and parts[1] in mine and (not sn or parts[1] == sn):
            out[topic] = val
    return {"telemetry": out}


# ---------- history (sampled 10-min snapshots -> energy buckets) ----------

@app.get("/api/history")
def history(request: Request, sn: str, rng: str = "24h", off: float = 0):
    u = require_user(request)
    with db() as c:
        mine = {r["sn"] for r in c.execute(
            "SELECT sn FROM devices WHERE user_id=?", (u["id"],))}
        if sn not in mine:
            raise HTTPException(403, "not your device")
        span = {"24h": 86400, "7d": 7 * 86400, "14d": 14 * 86400, "30d": 30 * 86400}.get(rng)
        if not span:
            raise HTTPException(400, "range must be 24h|7d|14d|30d")
        now = time.time()
        rows = c.execute(
            "SELECT ts, pv, exp, imp FROM history WHERE sn=? AND ts>=? ORDER BY ts",
            (sn, now - span - 86400)).fetchall()
        first = c.execute("SELECT MIN(ts) FROM history WHERE sn=?", (sn,)).fetchone()[0]
        try:
            dev_tz = c.execute("SELECT tz FROM devices WHERE sn=?", (sn,)).fetchone()["tz"]
        except (sqlite3.OperationalError, KeyError):
            dev_tz = None
    if not rows:
        return {"buckets": [], "totals": {"pv": 0, "imp": 0, "exp": 0}, "first_ts": None}

    # per-sample energy deltas from daily-reset cumulative counters
    deltas = []  # (ts, pv_wh, imp_wh, exp_wh)
    prev = None
    for r in rows:
        d = {}
        for k in ("pv", "exp", "imp"):
            v = r[k] or 0.0
            if prev is None:
                d[k] = None                      # baseline sample, no delta yet
            elif v + 0.05 < (prev[k] or 0.0):
                d[k] = max(v, 0.0)               # counter reset (new local day)
            else:
                d[k] = max(v - (prev[k] or 0.0), 0.0)
        if prev is not None:
            deltas.append((r["ts"], d["pv"], d["imp"], d["exp"]))
        prev = r

    # Battery-local bucketing (owner decision 12-21): the device's daily counters reset at
    # the battery's own local midnight (verified live), so cut days there — not in the
    # viewer's timezone. Falls back to the legacy fixed `off` for devices without a tz.
    windows = None
    if dev_tz:
        try:
            tz = ZoneInfo(dev_tz)
            if rng == "24h":
                h0 = int(now) - int(now) % 3600
                windows = []
                for i in range(24):
                    t0 = h0 - (23 - i) * 3600
                    t1 = t0 + 3600 if i < 23 else now + 1
                    label = datetime.fromtimestamp(t0, tz).strftime("%H:00")
                    windows.append((t0, t1, label))
            else:
                nb = int(rng[:-1])
                today = datetime.now(tz).date()
                mids = [datetime.combine(today - timedelta(days=k), dtime.min, tzinfo=tz).timestamp()
                        for k in range(nb - 1, -1, -1)]
                windows = []
                for i in range(nb):
                    t0 = mids[i]
                    t1 = mids[i + 1] if i + 1 < nb else now + 1
                    dt = datetime.fromtimestamp(t0, tz)
                    windows.append((t0, t1, f"{dt.month}/{dt.day}"))
        except Exception:
            windows = None
    buckets = []
    if windows:
        for t0, t1, label in windows:
            pv = imp = exp = 0.0
            for ts, dp, di, de in deltas:
                if t0 <= ts < t1:
                    pv += dp or 0; imp += di or 0; exp += de or 0
            buckets.append({"t": t0, "label": label,
                            "pv": round(pv, 2), "imp": round(imp, 2), "exp": round(exp, 2)})
    else:
        hour_off = int(max(-14.0, min(14.0, float(off))) * 3600)  # clamp: sane timezone, no gmtime blowups
        if rng == "24h":
            nb, step, fmt = 24, 3600, "hour"
        else:
            nb, step, fmt = int(rng[:-1]), 86400, "day"
        start = (int(now) - hour_off) // step * step + hour_off - (nb - 1) * step
        for i in range(nb):
            t0 = start + i * step
            pv = imp = exp = 0.0
            for ts, dp, di, de in deltas:
                if t0 <= ts < t0 + step:
                    pv += dp or 0; imp += di or 0; exp += de or 0
            lt = time.gmtime(t0 + hour_off)
            label = (f"{lt.tm_hour:02d}:00" if fmt == "hour" else f"{lt.tm_mon}/{lt.tm_mday}")
            buckets.append({"t": t0, "label": label,
                            "pv": round(pv, 2), "imp": round(imp, 2), "exp": round(exp, 2)})
    tot = {k: round(sum(b[k] for b in buckets), 2) for k in ("pv", "imp", "exp")}
    return {"buckets": buckets, "totals": tot, "first_ts": first}



# ---------- agent channel (plain text, busybox-friendly) ----------

def agent_ok(sn: str, token: str) -> bool:
    with db() as c:
        r = c.execute(
            "SELECT 1 FROM devices WHERE sn=? AND agent_token=?", (sn, token)
        ).fetchone()
    return bool(r)


def _device_token(request: Request, token: str = "") -> str:
    """Device credential: prefer the X-Respark-Token header over the query.
    Query strings accumulate in access logs; the query path stays supported
    for gateways installed before the header existed."""
    return request.headers.get("x-respark-token") or token


def agent_auth(sn: str, token: str) -> bool:
    """Accept matching token; or, within 10 min of a (re)claim, adopt the presented
    token once — but only if it is the token the gateway could actually have
    (the pre-claim agent_token). An sn-guesser presenting arbitrary text is
    rejected, so the self-heal window no longer hands the device channel to
    whoever hits /agent/task first."""
    with db() as c:
        r = c.execute("SELECT agent_token, prev_token, claimed, last_seen FROM devices WHERE sn=?", (sn,)).fetchone()
        if not r:
            return False
        if r["agent_token"] == token:
            return True
        # self-heal only while no agent has checked in since (re)claim, and
        # only for the gateway's previous token — never for arbitrary input
        if (token and r["prev_token"] and token == r["prev_token"]
                and time.time() - (r["claimed"] or 0) < 600
                and not (r["last_seen"] or 0) > (r["claimed"] or 0)):
            c.execute("UPDATE devices SET agent_token=?, prev_token=NULL WHERE sn=?", (token, sn))
        else:
            return False
    if token != r["agent_token"]:  # adoption happened above; rate-limit the adoption churn
        _rate("selfheal:" + sn, 5, 600, "too many token swaps")
    return True


@app.get("/agent/task")
def agent_task(request: Request, sn: str, token: str = ""):
    _rate("agent:" + sn[:20], 60, 60, "agent polling too fast")
    if not agent_auth(sn, _device_token(request, token)):
        raise HTTPException(403, "bad agent")
    with db() as c:
        c.execute("UPDATE devices SET last_seen=? WHERE sn=?", (time.time(), sn))
        t = c.execute(
            "SELECT * FROM tasks WHERE sn=? AND status='pending' ORDER BY id LIMIT 1",
            (sn,),
        ).fetchone()
        if t:
            c.execute("UPDATE tasks SET status='sent' WHERE id=?", (t["id"],))
            return Response(t["script"], media_type="text/plain")
    return Response(status_code=204)


@app.post("/agent/ack")
async def agent_ack(request: Request, sn: str, token: str = ""):
    _rate("agent:" + sn[:20], 60, 60, "agent polling too fast")
    if not agent_auth(sn, _device_token(request, token)):
        raise HTTPException(403, "bad agent")
    out = (await request.body())[:2000].decode(errors="replace")
    with db() as c:
        t = c.execute(
            "SELECT id FROM tasks WHERE sn=? AND status='sent' ORDER BY id DESC LIMIT 1",
            (sn,),
        ).fetchone()
        if t:
            c.execute("UPDATE tasks SET status='ack' WHERE id=?", (t["id"],))
        migrated = 1 if "MIGRATION-DONE" in out else 0
        rolled_back = "ROLLBACK-DONE" in out
        if migrated:
            c.execute(
                "UPDATE devices SET last_result=?, migrated=1 WHERE sn=?", (out, sn)
            )
        elif rolled_back:
            c.execute(
                "UPDATE devices SET last_result=?, migrated=0 WHERE sn=?", (out, sn)
            )
        elif "UNINSTALL-DONE" in out:
            # device leaves the account and its energy profile goes with it —
            # a next owner must not inherit the previous one's history
            c.execute("DELETE FROM history WHERE sn=?", (sn,))
            telemetry_purge(sn)  # ...nor its cached telemetry frames
            broker_deprovision(sn)  # and its broker account
            c.execute(
                "UPDATE devices SET user_id=NULL, last_result=?, agent_token=NULL, "
                "gateway_ip=NULL, migrated=0 WHERE sn=?",
                (out, sn),
            )
        else:
            c.execute("UPDATE devices SET last_result=? WHERE sn=?", (out, sn))
    return {"ok": True}


# ---------- static wizard ----------

@app.get("/", response_class=HTMLResponse)
def index():
    f = Path(__file__).parent / "static" / "index.html"
    return HTMLResponse(f.read_text(), headers={"Cache-Control": "no-store"})


@app.get("/logo.svg")
def logo():
    f = Path(__file__).parent / "static" / "logo.svg"
    return FileResponse(f, media_type="image/svg+xml")


@app.get("/manifest-darkfix.json")
def manifest_darkfix():
    return FileResponse(Path(__file__).parent / "static" / "manifest-darkfix.json",
                        media_type="application/manifest+json",
                        headers={"Cache-Control": "no-cache"})


@app.get("/manifest.json")
def manifest():
    f = Path(__file__).parent / "static" / "manifest.json"
    return FileResponse(f, media_type="application/manifest+json",
                        headers={"Cache-Control": "no-cache"})


# ---------- SEO: robots + sitemap (served from app/ so deploys keep them fresh) ----------

@app.get("/robots.txt")
def robots_txt():
    return FileResponse(Path(__file__).parent / "static" / "robots.txt",
                        media_type="text/plain",
                        headers={"Cache-Control": "no-store"})


@app.get("/sitemap.xml")
def sitemap_xml():
    return FileResponse(Path(__file__).parent / "static" / "sitemap.xml",
                        media_type="application/xml",
                        headers={"Cache-Control": "no-store"})


@app.get("/{name}.png")
def app_icon(name: str):
    if name not in {"icon-192", "icon-512", "apple-touch-icon", "apple-touch-icon-precomposed",
                    "respark-icon-180", "respark-icon-192", "respark-icon-512",
                    "rs180p", "rs192p", "rs512p", "rs2180", "rs2192", "rs2512",
                    "rs180-darkfix", "rs192-darkfix", "rs512-darkfix"}:
        raise HTTPException(status_code=404)
    return FileResponse(Path(__file__).parent / "static" / f"{name}.png",
                        media_type="image/png",
                        headers={"Cache-Control": "no-cache"})


@app.get("/legal/{page}", response_class=HTMLResponse)
def legal(page: str):
    if page == "refund":  # superseded by the donations policy
        from fastapi.responses import RedirectResponse
        return RedirectResponse("/legal/donations", status_code=301)
    if page not in {"terms", "privacy", "donations", "help"}:
        raise HTTPException(status_code=404)
    f = Path(__file__).parent / "static" / "legal" / f"{page}.html"
    return HTMLResponse(f.read_text(), headers={"Cache-Control": "no-store"})


# ---------- gateway bootstrap (setup wizard) ----------

def _person(sn: str, tk: str):
    sn = "".join(ch for ch in sn if ch.isdigit())[:16]
    tk = "".join(ch for ch in tk if ch in "0123456789abcdef")[:32]
    return sn, tk


def _inject(fname: str, sn: str, tk: str) -> Response:
    # Device runtime calls carry the token in the X-Respark-Token header now
    # (see _device_token); the setup URLs below still pass tk in the query as
    # one-time setup fetches — do not extend that pattern to device calls.
    body = (Path(__file__).parent / "static" / fname).read_text()
    body = body.replace("__SN__", sn).replace("__TK__", tk)
    body = body.replace("__BIP__", BROKER_IP).replace("__BPORT__", str(BROKER_PORT))
    return Response(body, media_type="text/plain", headers={"Cache-Control": "no-store"})


@app.get("/start", response_class=HTMLResponse)
def start_wizard():
    f = Path(__file__).parent / "static" / "start.html"
    return HTMLResponse(f.read_text(), headers={"Cache-Control": "no-store"})


@app.get("/go")
@app.get("/agent.sh")
def go_script(sn: str = "", tk: str = ""):
    sn, tk = _person(sn, tk)
    return _inject("agent.sh", sn, tk)


@app.get("/find")
def find_sh(sn: str = "", tk: str = ""):
    sn, tk = _person(sn, tk)
    return _inject("find.sh", sn, tk)


@app.get("/find.ps1")
def find_ps1(sn: str = "", tk: str = ""):
    sn, tk = _person(sn, tk)
    return _inject("find.ps1", sn, tk)


@app.get("/api/setup-done")
def setup_done(request: Request, sn: str, tk: str = ""):
    # The installer flips hosts/DNAT itself and reports here, so a fresh
    # gateway is on the ReSpark cloud with zero button presses.
    if not agent_auth(sn, _device_token(request, tk)):
        raise HTTPException(403, "bad token")
    with db() as c:
        c.execute(
            "UPDATE devices SET migrated=1 WHERE sn=? AND user_id IS NOT NULL", (sn,)
        )
    return {"ok": True}


@app.post("/api/gwip")
def gwip_report(request: Request, sn: str = "", tk: str = "", ip: str = ""):
    sn, tk = _person(sn, tk)
    hdr = "".join(ch for ch in request.headers.get("x-respark-token", ""))[:32]
    tk = hdr or tk  # header beats query (see _device_token); query kept for legacy callers
    if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", ip or "") or not agent_auth(sn, tk):
        raise HTTPException(403, "bad report")
    with db() as c:
        c.execute("UPDATE devices SET gateway_ip=? WHERE sn=?", (ip, sn))
    return {"ok": True}


@app.get("/api/setup-cmd")
def setup_cmd(request: Request):
    u = require_user(request)
    with db() as c:
        rows = c.execute(
            "SELECT sn, agent_token, migrated, gateway_ip FROM devices "
            "WHERE user_id=? ORDER BY migrated, sn",
            (u["id"],),
        ).fetchall()
    rows = [r for r in rows if r["agent_token"]]
    if not rows:
        raise HTTPException(404, "bind your serial first")
    d = rows[0]
    return {"sn": d["sn"], "tk": d["agent_token"], "migrated": bool(d["migrated"]),
            "gateway_ip": d["gateway_ip"] or ""}


# ---------- subscriptions (Stripe) ----------
import hmac
import urllib.error
import urllib.parse
import urllib.request


def _env(name: str, default: str = "") -> str:
    v = os.environ.get(name)
    if v:
        return v
    try:  # .env next to app (uvicorn may start without shell export)
        for line in (Path(__file__).parent / ".env").read_text().splitlines():
            k, _, val = line.partition("=")
            if k.strip() == name:
                return val.strip()
    except Exception:
        pass
    return default


STRIPE_SECRET = _env("STRIPE_SECRET_KEY")
STRIPE_WH = _env("STRIPE_WEBHOOK_SECRET")
SITE = "https://respark.cc"


def stripe_api(path: str, **form) -> dict:
    data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(
        "https://api.stripe.com" + path, data=data,
        headers={"Authorization": "Bearer " + STRIPE_SECRET,
                 "Content-Type": "application/x-www-form-urlencoded"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=25).read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode()[:300]
        try:
            detail = json.loads(detail)["error"]["message"]
        except Exception:
            pass
        raise HTTPException(502, f"stripe: {detail}")


class Donate(BaseModel):
    amount: float  # dollars in chosen currency, 1..500, max 2 decimals
    currency: str = "nzd"  # nzd | aud
    note: str = ""


@app.get("/api/me")
def me(request: Request):
    u = require_user(request)
    return {"email": u["email"], "plan": u["plan"] or "free", "verified": bool(u["verified"])}


@app.get("/api/version")
def version():
    v = "dev"
    try:
        v = (Path(__file__).resolve().parent / "VERSION").read_text().strip()
    except Exception:
        pass
    return {"version": v}


@app.post("/api/donate")
def donate(body: Donate, request: Request):
    u = require_user(request)
    cur = (body.currency or "nzd").strip().lower()
    if cur not in ("nzd", "aud"):
        raise HTTPException(422, "Currency must be NZD or AUD")
    amt = round(float(body.amount), 2)
    if amt < 1 or amt > 500:
        raise HTTPException(422, "Please choose an amount between 1 and 500")
    cents = int(round(amt * 100))
    cust = u["stripe_customer_id"]
    if not cust:
        cust = stripe_api("/v1/customers", email=u["email"],
                          **{"metadata[user_id]": str(u["id"])})["id"]
        with db() as c:
            c.execute("UPDATE users SET stripe_customer_id=? WHERE id=?", (cust, u["id"]))
    sess = stripe_api(
        "/v1/checkout/sessions", mode="payment",
        client_reference_id=str(u["id"]), customer=cust,
        **{"line_items[0][price_data][currency]": cur,
           "line_items[0][price_data][unit_amount]": str(cents),
           "line_items[0][price_data][product_data][name]": "ReSpark Donation Support",
           "line_items[0][price_data][product_data][description]": "Thanks for keeping this little project powered ♡",
           "line_items[0][quantity]": "1",
           "success_url": SITE + "/?sub=ok", "cancel_url": SITE + "/?sub=cancel"})
    with db() as c:  # aud_cents stores cents in `currency` (column name is legacy)
        c.execute("INSERT INTO donations(user_id, aud_cents, note, created, currency) VALUES(?,?,?,?,?)",
                  (u["id"], cents, body.note[:80], time.time(), cur))
    return {"url": sess["url"]}


@app.post("/api/stripe/webhook")
async def stripe_webhook(request: Request):
    if not STRIPE_WH:
        # empty secret = HMAC with an empty key anyone can compute: fail closed
        raise HTTPException(503, "webhook not configured")
    body = await request.body()
    parts = dict(kv.split("=", 1) for kv in request.headers.get("stripe-signature", "").split(",") if "=" in kv)
    ts, s1 = parts.get("t", ""), parts.get("v1", "")
    try:  # reject replays older than 5 minutes
        if abs(time.time() - int(ts)) > 300:
            raise HTTPException(400, "stale webhook")
    except ValueError:
        raise HTTPException(400, "bad webhook timestamp")
    mac = hmac.new(STRIPE_WH.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(mac, s1):
        raise HTTPException(400, "bad signature")
    ev = json.loads(body)
    obj = ev.get("data", {}).get("object", {})
    with db() as c:
        if ev["type"] == "checkout.session.completed" and obj.get("client_reference_id"):
            uid = int(obj["client_reference_id"])
            if obj.get("mode") == "payment":
                cur = c.execute("SELECT id FROM donations WHERE user_id=? AND paid=0 ORDER BY id DESC LIMIT 1",
                                (uid,)).fetchone()
                if cur:
                    c.execute("UPDATE donations SET paid=1 WHERE id=?", (cur["id"],))
            else:
                c.execute("UPDATE users SET plan='paid', stripe_sub_id=? WHERE id=?",
                          (obj.get("subscription") or "", uid))
        elif ev["type"] in ("customer.subscription.updated", "customer.subscription.deleted"):
            plan = "paid" if obj.get("status") in ("active", "trialing", "past_due") else "free"
            cid = obj.get("customer")
            if isinstance(cid, str):
                c.execute("UPDATE users SET plan=? WHERE stripe_customer_id=?", (plan, cid))
    return {"ok": True}

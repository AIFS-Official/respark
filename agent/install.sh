#!/bin/sh
# ReSpark Agent Install Script for OpenWrt 19.07
# Target: weclouds wegw7628, MIPS MT7628, 16MB flash, 128MB RAM

set -e

AGENT_VERSION="2.0.0-99"
INSTALL_DIR="/opt/respark-agent"
LOG_DIR="/var/log"
CONFIG_DIR="/etc/respark"
LOG_FILE="/var/log/respark-agent.log"
INIT_SCRIPT="/etc/init.d/respark-agent"
CRON_FILE="/etc/crontabs/root"

echo "=== ReSpark Agent Install v${AGENT_VERSION} ==="

# --- 1. Environment checks ------------------------------------------------

echo "[1/7] Checking environment..."

# Check for python3
if ! command -v python3 >/dev/null 2>&1; then
    echo "  python3 not found, attempting install..."
    opkg update && opkg install python3-light python3-pip || {
        echo "ERROR: Cannot install python3. Install manually: opkg install python3-light python3-pip"
        exit 1
    }
fi

echo "  python3: $(python3 --version 2>&1)"

# Check for pip
if ! command -v pip3 >/dev/null 2>&1; then
    echo "  pip3 not found, attempting install..."
    opkg install python3-pip || {
        echo "ERROR: Cannot install pip3."
        exit 1
    }
fi

echo "  pip3: $(pip3 --version 2>&1)"

# --- 2. Install Python dependencies ----------------------------------------

echo "[2/7] Installing Python dependencies..."

# websockets pinned <13: the agent uses the legacy client API
# (connect(extra_headers=...), ws.open); >=13 defaults to the new asyncio
# client where those break and the device goes permanently offline
pip3 install --no-cache-dir "websockets>=10,<13" pyserial requests aiohttp pyyaml cryptography || {
    echo "WARNING: Some packages may have failed. Agent may not work correctly."
}

echo "  Dependencies installed."

# --- 3. Create directory structure ------------------------------------------

echo "[3/7] Creating directories..."

mkdir -p "$INSTALL_DIR"
mkdir -p "$CONFIG_DIR"
mkdir -p "$LOG_DIR"
touch "$LOG_FILE"

echo "  Directories created."

# --- 4. Copy agent files -----------------------------------------------------

echo "[4/7] Installing agent files..."

# Assume install script is in the agent source directory
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)

cp -f "$SCRIPT_DIR/main.py" "$INSTALL_DIR/"
cp -f "$SCRIPT_DIR/config.py" "$INSTALL_DIR/"
cp -f "$SCRIPT_DIR/logger.py" "$INSTALL_DIR/"
cp -f "$SCRIPT_DIR/modbus.py" "$INSTALL_DIR/"
cp -f "$SCRIPT_DIR/iptables.py" "$INSTALL_DIR/"
cp -f "$SCRIPT_DIR/uninstall.py" "$INSTALL_DIR/"
touch "$INSTALL_DIR/__init__.py"

echo "  Files installed to $INSTALL_DIR"

# --- 5. Create init script -----------------------------------------------------

echo "[5/7] Creating init script..."

cat > "$INIT_SCRIPT" << 'INIT_EOF'
#!/bin/sh /etc/rc.common

USE_PROCD=1
START=95
STOP=10

PROG="/opt/respark-agent/main.py"
PYTHON="/usr/bin/python3"

start_service() {
    procd_open_instance
    procd_set_param command "$PYTHON" "$PROG"
    procd_set_param respawn 3600 5 5
    procd_set_param stdout 1
    procd_set_param stderr 1
    procd_set_param pidfile /var/run/respark-agent.pid
    procd_close_instance
}

stop_service() {
    # Stop ONLY this service. The old 'killall -9 python3' SIGKILLed every
    # unrelated python3 process on the router, and SIGKILLed the agent itself
    # when the VPS triggered a self-uninstall through this path.
    # procd already tracks this instance (pidfile param above).
    procd_kill "$NAME" 2>/dev/null || true
    if [ -f /var/run/respark-agent.pid ]; then
        kill "$(cat /var/run/respark-agent.pid)" 2>/dev/null || true
    fi
}

reload_service() {
    stop
    start
}

service_triggers() {
    procd_add_reload_trigger "respark"
}
INIT_EOF

chmod +x "$INIT_SCRIPT"

echo "  Init script created at $INIT_SCRIPT"

# --- 6. Setup logrotate --------------------------------------------------------

echo "[6/7] Setting up logrotate..."

cat > /etc/logrotate.d/respark-agent << 'LOGROTATE_EOF'
/var/log/respark-agent.log {
    daily
    rotate 90
    compress
    delaycompress
    missingok
    notifempty
    create 0644 root root
    sharedscripts
    postrotate
        # Signal the agent to reopen log file if needed — only this service,
        # not every python3 process on the box
        [ -f /var/run/respark-agent.pid ] && kill -HUP "$(cat /var/run/respark-agent.pid)" 2>/dev/null || true
    endscript
}
LOGROTATE_EOF

echo "  Logrotate configured (90-day retention)."

# --- 6.5. Generate encryption key pair (D30) --------------------------------------

echo "[*] Generating encryption key pair..."

python3 -c "
try:
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives import serialization
    from pathlib import Path
    import os
    
    key_dir = Path('$CONFIG_DIR/keys')
    key_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(str(key_dir), 0o700)
    
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    
    priv_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    (key_dir / 'private.pem').write_bytes(priv_pem)
    os.chmod(str(key_dir / 'private.pem'), 0o600)  # secret: default umask left it world-readable
    
    pub_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    (key_dir / 'public.pem').write_bytes(pub_pem)
    
    print('  Key pair generated: RSA-2048')
except ImportError:
    print('  WARNING: cryptography not installed, skipping key generation')
except Exception as e:
    print(f'  WARNING: Key generation failed: {e}')
" 2>/dev/null || echo "  WARNING: Key generation failed"

# --- 7. Setup crontab -----------------------------------------------------------

echo "[7/7] Setting up crontab..."

# Ensure crontab file exists
touch "$CRON_FILE"

# Add logrotate cron entry if not present
if ! grep -q "respark" "$CRON_FILE"; then
    echo "0 0 * * * /usr/sbin/logrotate /etc/logrotate.d/respark-agent" >> "$CRON_FILE"
fi

# Restart cron
/etc/init.d/cron restart 2>/dev/null || true

echo "  Crontab configured."

# --- 8. Install iptables DNAT ---------------------------------------------------

echo "[*] Installing iptables DNAT rules..."

python3 -c "
import sys
sys.path.insert(0, '$INSTALL_DIR')
import asyncio
from iptables import IptablesDNATManager

async def install():
    mgr = IptablesDNATManager()
    ok = await mgr.install_dnat()
    print(f'  DNAT install: {\"ok\" if ok else \"FAILED\"}')

asyncio.run(install())
" 2>/dev/null || echo "  WARNING: DNAT rules not installed (will retry on agent start)"

# --- 9. Start agent -----------------------------------------------------------------

echo "[*] Starting agent..."

/etc/init.d/respark-agent enable
/etc/init.d/respark-agent start

echo ""
echo "=== ReSpark Agent v${AGENT_VERSION} installed successfully ==="
echo "  Log: $LOG_FILE"
echo "  Config: $CONFIG_DIR/agent.conf"
echo "  Status: /etc/init.d/respark-agent status"
echo ""
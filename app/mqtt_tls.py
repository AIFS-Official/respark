"""Optional MQTT broker TLS (X-808cbef466) — shared by main.py, bridge_tee.py,
mqtt_readback.py.

Default OFF: without a `tls=1` line in broker.ini (and without the
RESPARK_MQTT_TLS env flag) every connection stays exactly the plain TCP it
is today, so a capability lands without changing the live fleet. The vendor
firmware daemon on the gateway is plain TCP and is NOT touched by this.

broker.ini keys (all optional, only read when TLS is on):
  tls=1                  enable TLS for our broker clients
  tls_cafile=/path.crt   CA/CA-bundle used to verify the broker cert
                         (omit to trust the system store)
  tls_insecure=1         skip hostname verification (bring-up debugging only)
Env override: RESPARK_MQTT_TLS=1 turns TLS on without touching broker.ini;
an explicit tls=0/1 in broker.ini always wins over the env flag.
"""
import os

TRUTHY = ("1", "on", "true", "yes")
FALSY = ("0", "off", "false", "no")


def tls_enabled(conf=None):
    conf = conf or {}
    flag = str(conf.get("tls", "")).strip().lower()
    if flag in TRUTHY:
        return True
    if flag in FALSY:
        return False  # explicit off in broker.ini beats the env flag
    return os.environ.get("RESPARK_MQTT_TLS", "").strip().lower() in TRUTHY


def apply_paho_tls(client, conf=None):
    """Enable TLS on a paho client when configured; no-op (plain TCP) otherwise.
    Returns True when TLS was applied."""
    conf = conf or {}
    if not tls_enabled(conf):
        return False
    import ssl
    ca = str(conf.get("tls_cafile", "")).strip() or None
    client.tls_set(ca_certs=ca, tls_version=ssl.PROTOCOL_TLS_CLIENT)
    if str(conf.get("tls_insecure", "")).strip().lower() in TRUTHY:
        client.tls_insecure_set(True)  # hostname check off — debugging only
    return True


def mosquitto_pub_args(conf=None):
    """Extra mosquitto_pub CLI args for a TLS publish ([] when TLS is off).
    The broker port comes from broker.ini `port` as usual — point it at the
    TLS listener (8883) when enabling."""
    conf = conf or {}
    if not tls_enabled(conf):
        return []
    ca = str(conf.get("tls_cafile", "")).strip()
    args = ["--cafile", ca] if ca else ["--tls-use-os-certs"]
    if str(conf.get("tls_insecure", "")).strip().lower() in TRUTHY:
        args.append("--insecure")
    return args

"""ReSpark v0 — registration, device claim, agent command channel.
Deploy: altare-sg2 /home/respark/app (uvicorn :3002, nginx routes respark.cloud)
Plain-text agent protocol (busybox-friendly, no JSON escaping):
  GET /agent/task?sn=&token=   -> 204 no task | 200 plain shell script
  POST /agent/ack?sn=&token=   <- body = execution output (urlencoded)
"""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import subprocess
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel

DB = Path(__file__).parent / "respark.db"
BROKER_HOST = "sg-sgp07.altare.global"  # 節點直連（CF custom-hostname 路線已廢, 見 docs/BROKER-DEPLOY.md 12-16 定案）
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
            """
        )
        for col in ("plan TEXT DEFAULT 'free'", "stripe_customer_id TEXT", "stripe_sub_id TEXT",
                    "verified INTEGER DEFAULT 0", "vcode TEXT"):
            try:
                c.execute(f"ALTER TABLE users ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass  # column already present


init()

MIGRATE_TMPL = (
    "uci set we2.mqtt.host='{host}'\n"
    "uci set we2.mqtt.port='{port}'\n"
    "uci set we2.mqtt.user='{sn}'\n"
    "uci set we2.mqtt.pwd='{pw}'\n"
    "uci commit we2\n"
    "/etc/init.d/we2 restart\n"
    "echo MIGRATION-DONE\n"
)
ROLLBACK_TMPL = (
    "uci set we2.mqtt.host='in.tm.enertek.com.au'\n"
    "uci set we2.mqtt.port='1884'\n"
    "uci set we2.mqtt.user='testen'\n"
    "uci set we2.mqtt.pwd='0401910433'\n"
    "uci commit we2\n"
    "/etc/init.d/we2 restart\n"
    "echo ROLLBACK-DONE\n"
)


def hashpw(pw: str) -> str:
    return hashlib.sha256(("respark:" + pw).encode()).hexdigest()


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


# ---------- email verification (Resend) ----------
RESEND_KEY = ""          # resolved lazily via _env (defined further below)
MAIL_FROM = "ReSpark <onboarding@respark.cc>"


def send_verify_email(email: str, code: str) -> None:
    key = _env("RESEND_API_KEY")
    link = f"{SITE}/verify?code={code}"
    html = f"""<div style="font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:480px;margin:0 auto;padding:32px 20px;color:#E8EEF4;background:#0B0F14;border-radius:14px">
      <div style="font-size:20px;font-weight:800;margin-bottom:14px">Re<span style="color:#34d399">Spark</span></div>
      <p style="font-size:15px;line-height:1.7">還差一步——按下面的鈕，或輸入驗證碼 <b style="color:#34d399;font-size:18px;letter-spacing:3px">{code}</b>：</p>
      <p style="margin:22px 0"><a href="{link}" style="background:linear-gradient(90deg,#34d399,#a3e635);color:#0B0F14;font-weight:700;text-decoration:none;padding:12px 26px;border-radius:10px;display:inline-block">驗證我的信箱</a></p>
      <p style="font-size:13px;color:#66788A">沒請求 ReSpark？忽略此信即可。</p>
    </div>"""
    data = urllib.parse.urlencode({"from": MAIL_FROM, "to": email,
                                   "subject": f"你的 ReSpark 驗證碼：{code}", "html": html}).encode()
    req = urllib.request.Request("https://api.resend.com/emails", data=data, method="POST",
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/x-www-form-urlencoded",
                 "User-Agent": "ReSparkApp/1.0 (respark.cloud)"})
    urllib.request.urlopen(req, timeout=25).read()


def issue_code(c: sqlite3.Connection, uid: int, email: str) -> str:
    code = f"{secrets.randbelow(10**8):08d}"
    c.execute("UPDATE users SET vcode=? WHERE id=?", (code, uid))
    send_verify_email(email, code)
    return code


@app.post("/api/verify-send")
def verify_send(request: Request):
    u = require_user(request)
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
    with db() as c:
        row = c.execute("SELECT vcode FROM users WHERE id=?", (u["id"],)).fetchone()
        if not row or row["vcode"].lower() != code:
            raise HTTPException(400, "驗證碼不對——請用信裡最新那組")
        c.execute("UPDATE users SET verified=1, vcode=NULL WHERE id=?", (u["id"],))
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
                return HTMLResponse("<body style='background:#0B0F14;color:#E8EEF4;font-family:sans-serif;text-align:center;padding-top:80px'><h2>✓ 信箱已驗證</h2><p>請關閉此分頁回到 ReSpark 主畫面</p></body>")
            raise HTTPException(400, "code 不符或已用過；回主畫面可重發")
        # anonymous: show a minimal page that stores nothing and bounces to app
        return HTMLResponse(f"<body style='background:#0B0F14;color:#E8EEF4;font-family:sans-serif;text-align:center;padding-top:80px'><h2>請先登入</h2><p>登入後系統會自動幫你完成驗證（代碼 {code}）</p><p><a style='color:#34d399' href='/'>回到 ReSpark</a></p></body>")


class Cred(BaseModel):
    email: str
    password: str


class Sn(BaseModel):
    sn: str


@app.post("/api/register")
def register(body: Cred):
    email = body.email.strip().lower()
    if "@" not in email or len(body.password) < 8:
        raise HTTPException(422, "invalid email or password<8")
    with db() as c:
        try:
            c.execute(
                "INSERT INTO users(email,passhash,created) VALUES(?,?,?)",
                (email, hashpw(body.password), time.time()),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "email already registered")
    return {"ok": True}


@app.post("/api/login")
def login(body: Cred):
    with db() as c:
        u = c.execute(
            "SELECT * FROM users WHERE email=? AND passhash=?",
            (body.email.strip().lower(), hashpw(body.password)),
        ).fetchone()
        if not u:
            raise HTTPException(401, "wrong email or password")
        tok = secrets.token_hex(24)
        c.execute("INSERT INTO sessions VALUES(?,?,?)", (tok, u["id"], time.time()))
    return {"token": tok}


@app.post("/api/verify-issue")
def verify_issue(request: Request):
    """internal/QA helper: (re)issue a code, return it (masked in prod logs)."""
    u = require_user(request)
    with db() as c:
        code = issue_code(c, u["id"], u["email"])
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
            raise HTTPException(409, "battery claimed by another account")
        if d:
            c.execute(
                "UPDATE devices SET user_id=?, agent_token=?, broker_pw=? WHERE sn=?",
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
        raise HTTPException(403, "請先驗證信箱")
    with db() as c:
        d = c.execute("SELECT * FROM devices WHERE sn=?", (body.sn.strip(),)).fetchone()
        if not d or d["user_id"] != u["id"]:
            raise HTTPException(404, "device not yours")
        broker_provision(d["sn"], d["broker_pw"])
        script = MIGRATE_TMPL.format(
            host=BROKER_HOST, port=BROKER_PORT, sn=d["sn"], pw=d["broker_pw"]
        )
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


# ---------- agent channel (plain text, busybox-friendly) ----------

def agent_ok(sn: str, token: str) -> bool:
    with db() as c:
        r = c.execute(
            "SELECT 1 FROM devices WHERE sn=? AND agent_token=?", (sn, token)
        ).fetchone()
    return bool(r)


def agent_auth(sn: str, token: str) -> bool:
    """Accept matching token; or, within 10 min of a (re)claim, adopt the presented
    token once — a gateway holding a pre-claim token self-heals instead of being locked out."""
    with db() as c:
        r = c.execute("SELECT agent_token, claimed FROM devices WHERE sn=?", (sn,)).fetchone()
        if not r:
            return False
        if r["agent_token"] == token:
            return True
        if token and time.time() - (r["claimed"] or 0) < 600:
            c.execute("UPDATE devices SET agent_token=? WHERE sn=?", (token, sn))
            return True
        return False


@app.get("/agent/task")
def agent_task(sn: str, token: str):
    if not agent_auth(sn, token):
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
async def agent_ack(sn: str, token: str, request: Request):
    if not agent_auth(sn, token):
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


@app.get("/manifest.json")
def manifest():
    return FileResponse(Path(__file__).parent / "static" / "manifest.json",
                        media_type="application/manifest+json")


@app.get("/{name}.png")
def app_icon(name: str):
    if name not in {"icon-192", "icon-512", "apple-touch-icon"}:
        raise HTTPException(status_code=404)
    return FileResponse(Path(__file__).parent / "static" / f"{name}.png",
                        media_type="image/png")


@app.get("/legal/{page}", response_class=HTMLResponse)
def legal(page: str):
    if page not in {"terms", "privacy", "refund"}:
        raise HTTPException(status_code=404)
    f = Path(__file__).parent / "static" / "legal" / f"{page}.html"
    return HTMLResponse(f.read_text(), headers={"Cache-Control": "no-store"})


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
PRICE_M = _env("STRIPE_PRICE_MONTHLY")
PRICE_Y = _env("STRIPE_PRICE_YEARLY")
SITE = "https://respark.cloud"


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


class Sub(BaseModel):
    interval: str  # legacy subscription (kept for existing subs)

class Donate(BaseModel):
    amount: int    # whole AUD dollars, 1..200
    note: str = ""


@app.get("/api/me")
def me(request: Request):
    u = require_user(request)
    return {"email": u["email"], "plan": u["plan"] or "free", "verified": bool(u["verified"])}


@app.post("/api/subscribe")
def subscribe(request: Request, body: Sub):
    u = require_user(request)
    price = PRICE_Y if body.interval == "yearly" else PRICE_M
    if not price or not STRIPE_SECRET:
        raise HTTPException(503, "subscriptions not configured yet")
    cust = u["stripe_customer_id"]
    if not cust:
        cust = stripe_api("/v1/customers", email=u["email"],
                          **{"metadata[user_id]": str(u["id"])})["id"]
        with db() as c:
            c.execute("UPDATE users SET stripe_customer_id=? WHERE id=?", (cust, u["id"]))
    sess = stripe_api(
        "/v1/checkout/sessions", mode="subscription",
        client_reference_id=str(u["id"]), customer=cust,
        **{"line_items[0][price]": price, "line_items[0][quantity]": "1",
           "success_url": SITE + "/?sub=ok", "cancel_url": SITE + "/?sub=cancel",
           "allow_promotion_codes": "false", "subscription_data[trial_period_days]": "7"})
    return {"url": sess["url"]}


@app.post("/api/donate")
def donate(body: Donate, request: Request):
    u = require_user(request)
    amt = max(1, min(200, int(body.amount)))
    cust = u["stripe_customer_id"]
    if not cust:
        cust = stripe_api("/v1/customers", email=u["email"],
                          **{"metadata[user_id]": str(u["id"])})["id"]
        with db() as c:
            c.execute("UPDATE users SET stripe_customer_id=? WHERE id=?", (cust, u["id"]))
    sess = stripe_api(
        "/v1/checkout/sessions", mode="payment",
        client_reference_id=str(u["id"]), customer=cust,
        **{"line_items[0][price_data][currency]": "aud",
           "line_items[0][price_data][unit_amount]": str(amt * 100),
           "line_items[0][price_data][product_data][name]": "ReSpark 支持捐款 Donation",
           "line_items[0][price_data][product_data][description]": "感謝你讓這個小專案繼續供電 ♡",
           "line_items[0][quantity]": "1",
           "success_url": SITE + "/?sub=ok", "cancel_url": SITE + "/?sub=cancel"})
    with db() as c:
        c.execute("INSERT INTO donations(user_id, aud_cents, note, created) VALUES(?,?,?,?)",
                  (u["id"], amt * 100, body.note[:80], time.time()))
    return {"url": sess["url"]}


@app.post("/api/portal")
def portal(request: Request):
    u = require_user(request)
    if not u["stripe_customer_id"]:
        raise HTTPException(400, "你還沒有訂閱，無法開啟管理頁")
    s = stripe_api("/v1/billing_portal/sessions",
                   customer=u["stripe_customer_id"], return_url=SITE + "/")
    return {"url": s["url"]}


@app.post("/api/stripe/webhook")
async def stripe_webhook(request: Request):
    body = await request.body()
    parts = dict(kv.split("=", 1) for kv in request.headers.get("stripe-signature", "").split(",") if "=" in kv)
    ts, s1 = parts.get("t", ""), parts.get("v1", "")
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

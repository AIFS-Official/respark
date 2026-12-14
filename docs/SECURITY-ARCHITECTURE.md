# ReSpark — Security Architecture

**Version:** v0.1
**Date:** 2026-10-14
**Author:** Lenna（專案負責人）

---

## 1. Overview

This document describes the security architecture for the ReSpark service — a cloud monitoring and management platform for orphaned devices whose manufacturer cloud service has been discontinued.

**Core Principle:** Zero Knowledge — user credentials never leave their local Agent.

---

## 2. Threat Model

### 2.1 Assets

| Asset | Location | Sensitivity |
|---|---|---|
| Gateway password (`123456`) | User's gateway | 🔴 Critical |
| MQTT credentials (`we2.mqtt.*`) | User's gateway | 🔴 Critical |
| Battery telemetry data | User's gateway + VPS | 🟡 Medium |
| User email | VPS | 🟡 Medium |
| Payment information | Stripe (never on our servers) | 🟢 Low (delegated) |
| Agent source code | VPS + user's gateway | 🟡 Medium |

### 2.2 Threats

| Threat | Likelihood | Impact |
|---|---|---|
| VPS compromise | Medium | High — user data exposed |
| Agent compromise | Medium | High — user gateway accessible |
| Network interception | Low | High — credentials exposed |
| Insider threat | Low | High |
| Physical access to gateway | Low | Critical |
| Supply chain attack | Low | High |

---

## 3. Architecture Layers

```
┌─────────────────────────────────────────────────────────┐
│                    User's Home                           │
│                                                         │
│  ┌─────────────┐    ┌──────────────┐    ┌───────────┐ │
│  │  Battery GW  │    │   Agent      │    │  Local    │ │
│  │  (OpenWrt)   │◄──►│  (Python)    │◄──►│  Broker   │ │
│  │  root only   │    │  root (OST)  │    │  (mosq.)  │ │
│  └─────────────┘    └──────┬───────┘    └───────────┘ │
│                            │                            │
│                     mTLS 443 (outbound only)            │
└────────────────────────────┼────────────────────────────┘
                             │
┌────────────────────────────┼────────────────────────────┐
│                    Cloud (VPS)                          │
│                            │                            │
│  ┌─────────────┐    ┌──────▼───────┐    ┌───────────┐ │
│  │   Caddy     │    │   FastAPI    │    │ PostgreSQL │ │
│  │   (443)     │    │   (Hub)      │    │   (DB)     │ │
│  └─────────────┘    └──────┬───────┘    └───────────┘ │
│                            │                            │
│  ┌─────────────┐    ┌──────▼───────┐                    │
│  │   Resend    │    │  Mosquitto   │                    │
│  │  (Email)    │    │  (MQTT)      │                    │
│  └─────────────┘    └──────────────┘                    │
└─────────────────────────────────────────────────────────┘
```

---

## 4. Gateway (OpenWrt) Security

### 4.1 OpenWrt Limitations

| Limitation | Impact | Mitigation |
|---|---|---|
| **Root-only environment** | All services run as root | Minimize Agent functionality |
| **No user isolation** | Cannot create restricted user | Accept as platform limitation |
| **No AppArmor/SELinux** | No mandatory access control | Code review, minimal functionality |
| **No sudo** | No privilege separation | Not applicable (already root) |
| **16MB flash** | Limited logging capability | Log to /tmp (RAM), forward to VPS |

### 4.2 Agent Security Measures

#### 1. Minimal Functionality

Agent ONLY does:
- MQTT message forwarding (bridge mode)
- Topic remapping (`Enertek/<serial>/#` → `hp/v1/agent/<device_id>/#`)
- TLS tunnel (stunnel) to VPS

Agent does NOT:
- ❌ Modify firmware
- ❌ Access BMS parameters
- ❌ Modify electrical settings
- ❌ Read sensitive files (`/etc/shadow`, `/etc/passwd`)
- ❌ Install additional packages
- ❌ Modify iptables (done during install only)

#### 2. Network Restrictions

```bash
# Agent can ONLY connect to:
# - Local Mosquitto (127.0.0.1:1885)
# - VPS via mTLS (stunnel, outbound 443)

# Block all other outbound connections
iptables -A OUTPUT -p tcp --dport 443 -j ACCEPT   # stunnel → VPS
iptables -A OUTPUT -p tcp --dport 1885 -j ACCEPT # → local broker
iptables -A OUTPUT -j DROP                        # block everything else
```

#### 3. Logging

All Agent operations are logged:
```bash
# Log format: TIMESTAMP | ACTION | DETAIL
2026-10-14 12:00:00 | MQTT_CONNECT | broker=127.0.0.1:1885
2026-10-14 12:00:01 | MQTT_PUBLISH | topic=hp/v1/agent/abc123/up
2026-10-14 12:00:02 | STUNNEL_START | dest=vps:443
```

Logs are:
- Stored locally at `/tmp/respark/agent.log`
- Forwarded to VPS for centralized monitoring
- Retained for 2 years (audit requirement)

#### 4. Update Mechanism

- Agent checks for updates on each connection
- Updates are signed and verified
- User is notified before update is applied

---

## 5. VPS Security

### 5.1 Network Security

| Measure | Implementation |
|---|---|
| **Firewall (ufw)** | Only 22 (Tailscale), 80/443 (Caddy) |
| **Fail2ban** | SSH brute-force protection |
| **DDoS protection** | Cloudflare (in front of Caddy) |
| **TLS** | Let's Encrypt via Caddy auto-renewal |

### 5.2 Application Security

| Measure | Implementation |
|---|---|
| **Authentication** | JWT with 24h expiry |
| **Authorization** | Per-device ACL (topic-based) |
| **Rate limiting** | 100 req/min per IP |
| **Input validation** | Pydantic models |
| **SQL injection prevention** | SQLAlchemy ORM |
| **XSS prevention** | React escaping + CSP headers |
| **CSRF protection** | SameSite cookies + CSRF tokens |
| **Secrets management** | `.env` file (600 permissions), never in git |

### 5.3 Database Security

| Measure | Implementation |
|---|---|
| **Encryption at rest** | PostgreSQL TDE or filesystem encryption |
| **Access control** | Separate DB user per service |
| **Backups** | Daily encrypted backups to separate location |
| **Retention** | Raw telemetry 90 days, aggregated 13 months |

### 5.4 MQTT Security

| Measure | Implementation |
|---|---|
| **mTLS** | Client certificate authentication |
| **ACL** | Per-device topic isolation |
| **No anonymous access** | `allow_anonymous false` |
| **Certificate rotation** | 90-day expiry, 21-day renewal window |

---

## 6. Data Protection

### 6.1 Zero Knowledge Principle

```
User's Gateway
  ├── SSH password: "123456" ─── NEVER leaves gateway
  ├── MQTT user: "testen"  ─── NEVER leaves gateway
  └── MQTT password:<_REDACTED> ─── NEVER leaves gateway

Cloud (VPS)
  ├── mTLS certificates (per-device)
  ├── User email
  └── Telemetry data
```

**Even if the VPS is fully compromised, attackers cannot:**
- Access user gateways
- Control user batteries
- Read user credentials

### 6.2 Data Classification

| Data | Classification | Storage | Retention |
|---|---|---|---|
| Gateway password | 🔴 Critical | Nowhere (local only) | N/A |
| MQTT credentials | 🔴 Critical | Nowhere (local only) | N/A |
| mTLS private keys | 🔴 Critical | Agent + VPS | 90 days |
| User email | 🟡 Medium | VPS (encrypted) | Account lifetime |
| Telemetry data | 🟡 Medium | VPS (partitioned) | 90 days raw, 13 months aggregated |
| Payment data | 🟢 Low | Stripe (never on VPS) | N/A |
| Audit logs | 🟡 Medium | VPS | 2 years |

---

## 7. Control Functionality Security

### 7.1 Default Disabled

Control functionality is **disabled by default**. Users must:
1. Explicitly enable it in settings
2. Acknowledge risks in a versioned consent form
3. Re-consent if the consent version changes

### 7.2 Whitelist

Only these parameters can be controlled:

| Parameter | Original App | Range |
|---|---|---|
| Application mode | ✅ Available | Automatic / Semi-Auto / Manual |
| Maximum State of Charge | ✅ Available | 0–100% |
| Reserve Limit | ✅ Available | 0–100% |
| Charging schedule | ✅ Available | Time-based |

**Never controllable:**
- ❌ **All voltage readings** (Pack Voltage, AC Voltage, Grid Frequency)
- ❌ **All current readings** (Module 1 Current, Module 2 Current)
- ❌ **All power readings** (Charge/Discharge Power DC/AC, Solar PV, Grid Import/Export, Backup Load)
- ❌ **All temperature readings** (Battery Temp, Inverter Temp)
- ❌ Firmware settings
- ❌ BMS protection parameters
- ❌ Cell-level settings
- ❌ Grid-tie (AS4777) parameters
- ❌ DRM settings

> 🔴 **紅線**：所有電壓、電流、功率、溫度參數為**唯讀**，Agent 永遠不可寫入！

### 7.3 Safety Measures

| Measure | Implementation |
|---|---|
| **Write-back verification** | Every write is read back and verified |
| **Range validation** | Server-side AND Agent-side validation |
| **Rate limiting** | 10 commands/minute per device |
| **Audit logging** | Who, when, old value, new value, verification result |
| **Rollback** | One-click restore to original values |
| **DST handling** | Read device clock, calculate offset, rewrite after DST change |

---

## 8. Incident Response

### 8.1 Incident Levels

| Level | Description | Response Time |
|---|---|---|
| **P1 — Critical** | Data breach, unauthorized control | 1 hour |
| **P2 — High** | Service outage, certificate expiry | 4 hours |
| **P3 — Medium** | Performance degradation, minor bug | 24 hours |
| **P4 — Low** | UI issue, documentation error | 72 hours |

### 8.2 Breach Notification

**New Zealand (Privacy Act 2020):**
- Notify Privacy Commissioner within **72 hours**
- Notify affected individuals **as soon as practicable**
- Document the breach and response

**Australia (Privacy Act 1988):**
- Notify OAIC and affected individuals per NDB scheme
- Assess eligible data breach criteria

### 8.3 Incident Response Process

```
1. DETECT    → Monitoring alerts, user reports
2. CONTAIN   → Isolate affected systems, revoke certificates
3. ERADICATE → Remove threat, patch vulnerabilities
4. RECOVER   → Restore service, verify integrity
5. REVIEW    → Post-incident review, update procedures
```

---

## 9. Compliance

### 9.1 New Zealand

| Requirement | Implementation |
|---|---|
| Privacy Act 2020 | This security architecture |
| Privacy Officer | [TBD] |
| Breach notification | Section 8.2 |
| IPP 5 (Security) | Encryption, access controls, audit logs |
| IPP 12 (Cross-border) | User consent for AU VPS transfer |

### 9.2 Australia

| Requirement | Implementation |
|---|---|
| ACL Consumer Guarantees | EULA with proper disclaimers |
| Privacy Act 1988 | Privacy policy, data handling procedures |
| AS/NZS 4777 | Not applicable (no grid-tie modifications) |

---

## 10. Security Checklist

### 10.1 Agent Security

- [ ] Minimal functionality (MQTT bridge only)
- [ ] Network restrictions (iptables)
- [ ] Complete logging
- [ ] Code review completed
- [ ] Update mechanism implemented
- [ ] No hardcoded credentials
- [ ] Input validation on all commands
- [ ] Write-back verification for all writes
- [ ] Rate limiting on control commands
- [ ] Whitelist enforcement (server + Agent)

### 10.2 VPS Security

- [ ] Firewall configured (ufw)
- [ ] Fail2ban configured
- [ ] TLS certificates auto-renewed
- [ ] Database encrypted
- [ ] Backups encrypted and tested
- [ ] Rate limiting configured
- [ ] Input validation on all endpoints
- [ ] JWT authentication with expiry
- [ ] Per-device MQTT ACL
- [ ] Secrets in .env (600 permissions)
- [ ] No sensitive data in logs

### 10.3 Operational Security

- [ ] Privacy Officer designated
- [ ] Breach notification procedure documented
- [ ] Incident response plan tested
- [ ] Security audit schedule (quarterly)
- [ ] Dependency update policy
- [ ] Access control review (quarterly)

---

## 11. Version History

| Version | Date | Changes |
|---|---|---|
| v0.1 | 2026-10-14 | Initial draft |

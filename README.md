# ReSpark

**Give orphaned home batteries a second life.**

The Energizer HomePower (HP-6M / HP-6S) batteries sold in Australia and New
Zealand lost their cloud in late 2025 — overnight, a "smart" battery became a
dumb brick with no app, no dashboards, and no time-of-use control. ReSpark is
an independent rescue project: a small gateway agent plus a lightweight web
service that brings these batteries back online, without a vendor subscription.

**Live service:** <https://respark.cc> — free, account in two minutes, no
hardware to buy beyond what you already own.

## What it does

- Live dashboard: state of charge, solar yield, grid import/export, battery flow
- 24-hour and monthly history
- Time-of-use schedules (grid charge / solar charge / discharge windows)
- Controls: operating mode, reserve levels, surplus-solar share, charge limit
  (max SOC for grid charging — same semantics as the original app)
- Migration in and back out again ("migrate to ReSpark / back to Manufacture
  cloud") with an on-screen wizard

## How it works

A small Python agent runs on the battery's own gateway (OpenWrt-based),
tapping the modem's serial path so it can observe and — within a conservative
allowlist — write Modbus registers over the battery's MQTT transport. Telemetry
flows to the ReSpark server over an authenticated WebSocket; commands are
write-then-verify (every control readback is confirmed before the UI claims
success).

Details and reverse-engineering notes: [`docs/`](docs/) — including
`BATTERY-PARAMETERS.md` (register map) and `RISK-REGISTER.md` (what could go
wrong and what we did about it).

## Getting started

1. Create an account at <https://respark.cc>
2. Add your battery (serial number is on the gateway label)
3. Follow the onboarding wizard — your gateway pulls the agent itself, no
   soldering, no laptop, no command line

The site is a PWA: installable on phones, works on any browser.

## Open source & the hosted service

The platform, agent, and all protocol documentation here are open source under
the MIT license. The hosted service at `respark.cc` is run by volunteers as a
**donation-funded gift**: no subscription, no ads, no data resale — and no
SLA. Your telemetry and account data stay on our servers and are *not* part of
this repository. If you would rather self-host, the source is yours to do that,
and `docs/BROKER-DEPLOY.md` documents the MQTT path you will need.

Donations keep the servers, email, and domain alive:
<https://respark.cc> → *Donate* (NZD / AUD).

## Legal

Use at your own risk; modifying a battery's operating parameters can void
warranties and, done badly, can do worse. Read the
[EULA](https://respark.cc/legal/terms),
[privacy policy](https://respark.cc/legal/privacy), and
[risk register](docs/RISK-REGISTER.md) before pointing anything at your
hardware. ReSpark is an independent third-party service and is not affiliated
with, endorsed by, or representing Energizer Brands, LLC, Enertek Holdings
Pty Ltd, 8 Star Energy, or their affiliates.

## License

MIT — see [LICENSE](LICENSE). Third-party reference material and its
attribution: [reference/NOTICE.md](reference/NOTICE.md).

# ReSpark

**Give orphaned home batteries a second life.**

Energizer HomePower HP-6M and HP-6S batteries sold in Australia and New Zealand lost their vendor cloud in late 2025. Overnight, a "smart" battery became a dumb brick with no app, no dashboards, and no time-of-use control. ReSpark is an independent rescue project that brings these batteries back online without a vendor subscription. It consists of a small gateway agent and a lightweight web service.

**Live service:** <https://respark.cc>. It is free, takes about two minutes to set up an account, and requires no hardware beyond what you already own.

## What it does

- Live dashboard showing state of charge, solar yield, grid import/export, and battery flow
- 24-hour and monthly history
- Time-of-use schedules for grid charge, solar charge, and discharge windows
- Controls for operating mode, reserve levels, surplus-solar share, and charge limit (max SOC for grid charging, with the same semantics as the original app)
- Migration to ReSpark and back to the manufacturer cloud, guided by an on-screen wizard

## How it works

A small Python agent runs on the battery's own gateway (OpenWrt-based). It taps the modem's serial path so it can observe the battery and, within a conservative allowlist, write Modbus registers over the battery's MQTT transport. Telemetry flows to the ReSpark server over an authenticated WebSocket. Commands are write-then-verify: every control readback is confirmed before the UI reports success.

For implementation details and reverse-engineering notes, see [`docs/`](docs/). It includes:

- [`BATTERY-PARAMETERS.md`](docs/BATTERY-PARAMETERS.md), the register map
- [`RISK-REGISTER.md`](docs/RISK-REGISTER.md), which covers what could go wrong and what we did about it

## Getting started

1. Create an account at <https://respark.cc>.
2. Add your battery. The serial number is on the gateway label.
3. Follow the onboarding wizard. Your gateway pulls the agent itself, so no soldering, laptop, or command line is needed.

The site is a PWA. It can be installed on phones and works in any browser.

## Open source and the hosted service

The platform, the agent, and all protocol documentation in this repository are open source under the MIT license.

The hosted service at `respark.cc` is run by volunteers as a **donation-funded gift**. There is no subscription, no advertising, and no data resale, and there is no SLA. Your telemetry and account data are stored on our servers and are *not* part of this repository.

To self-host, the source is yours to use. [`docs/BROKER-DEPLOY.md`](docs/BROKER-DEPLOY.md) documents the MQTT path you will need.

Donations keep the servers, email, and domain running. Visit <https://respark.cc> and select *Donate* (NZD or AUD).

## Legal

Use this software at your own risk. Modifying a battery's operating parameters can void warranties and, if done badly, can cause damage. Before pointing anything at your hardware, read the [EULA](https://respark.cc/legal/terms), the [privacy policy](https://respark.cc/legal/privacy), and the [risk register](docs/RISK-REGISTER.md).

ReSpark is an independent third-party service. It is not affiliated with, endorsed by, or representing Energizer Brands, LLC, Enertek Holdings Pty Ltd, 8 Star Energy, or their affiliates.

## License

MIT. See [LICENSE](LICENSE). Third-party reference material and its attribution are in [reference/NOTICE.md](reference/NOTICE.md).
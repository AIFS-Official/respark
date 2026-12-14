# ReSpark — Privacy Policy

**Effective Date:** [Date]
**Last Updated:** 2026-10-15
**Version:** v0.1 (Draft)

---

## 1. Introduction

ReSpark ("we", "us", "our") is a New Zealand-registered service that provides cloud monitoring and management for products whose original manufacturer cloud service has been discontinued. Initially focused on Energizer Homepower (Enertek HP-series) battery systems.

This Privacy Policy explains what personal information we collect, why we collect it, how we use it, who we share it with, and what rights you have in relation to your personal information.

**We are committed to protecting your privacy. This policy follows the strictest applicable privacy standards, including the New Zealand Privacy Act 2020 and the EU General Data Protection Regulation (GDPR), regardless of where you are located.**

---

## 2. Who We Are

| Item | Detail |
|---|---|
| **Service Name** | ReSpark |
| **Country of Registration** | New Zealand |
| **Service Type** | Cloud monitoring and management for orphaned products (initially battery systems) |
| **Website** | ReSpark.cloud |
| **Contact Email** | [Email TBD] |
| **Privacy Officer** | [Name TBD] — [Email TBD] |

---

## 3. What Personal Information We Collect

### 3.1 Information You Provide Directly

| Data | Purpose | Required? |
|---|---|---|
| **Email address** | Account identification, login, communication | Yes |
| **Password** (hashed) | Account security | Yes |
| **Payment information** (via Stripe) | Subscription billing | Yes, if subscribing |

### 3.2 Information Collected Automatically

| Data | Purpose |
|---|---|
| **IP address** | Security, rate limiting, fraud prevention |
| **User agent** (browser type, version) | Service optimization, debugging |
| **Timestamps** | Audit trail, debugging |

### 3.3 Battery Telemetry Data

| Data | Purpose |
|---|---|
| **State of Charge (SoC)** | Display battery status |
| **Power flows** (solar, grid, house load) | Energy monitoring |
| **Battery health metrics** | System monitoring |
| **Device model and serial number** | Device identification |

**Telemetry data is uploaded to our VPS in real-time and is not retained on the local device.**

### 3.4 Agent Operation Logs

| Data | Purpose |
|---|---|
| **Agent operation logs** | Debugging, audit trail, dispute resolution |

**Local retention:** Agent operation logs are retained on your local gateway for a rolling period of 90 days.

**Encryption and upload upon cancellation:** When you cancel your subscription or delete a device, the 90-day logs are encrypted using your public key and uploaded to our VPS in an end-to-end encrypted format. We cannot read these logs.

**VPS retention:** Encrypted logs are retained on our VPS for 90 days and are then automatically deleted.

**Key management:** At registration, a cryptographic keypair is generated for your account. Your private key is encrypted with your password and stored on our VPS. Your public key is stored on our VPS and used to encrypt your logs. We never store your password in plaintext.

**Dispute resolution:** In the event of a dispute, you may enter your password to decrypt your private key, which can then decrypt your logs to serve as evidence. We cannot access your logs without your password.

### 3.5 What We NEVER Collect

- ❌ Your name (unless you provide it)
- ❌ Your phone number
- ❌ Your physical address
- ❌ Your date of birth
- ❌ Precise geolocation (we only infer country/region from IP)

---

## 4. How We Use Your Information

| Purpose | Legal Basis |
|---|---|
| **Provide the service** | Contractual necessity |
| **Authenticate your account** | Contractual necessity |
| **Process payments** | Contractual necessity |
| **Secure the service** | Legitimate interest |
| **Improve the service** | Legitimate interest |
| **Communicate with you** | Consent / Contractual necessity |
| **Comply with legal obligations** | Legal obligation |

**We do NOT:**
- ❌ Sell your personal information
- ❌ Use your data for advertising
- ❌ Share your data with third parties for marketing purposes
- ❌ Use automated decision-making that produces legal or significant effects on you

---

## 5. Data Storage and Cross-Border Transfer

### 5.1 Where Your Data Is Stored

| Data | Location |
|---|---|
| **Account information** | Sydney, Australia (VPS) |
| **Battery telemetry data** | Sydney, Australia (VPS) |
| **Payment information** | Processed by Stripe (USA); we never store full card numbers |
| **Email communications** | Processed by Resend (transactional emails) |

### 5.2 Cross-Border Transfer

Your personal information may be transferred to and processed in countries other than your country of residence, including:

- **Australia** (where our VPS is located)
- **United States** (where Stripe and Resend process data)

**We ensure that all cross-border transfers are protected by:**
1. **Encryption in transit** (TLS 1.2+)
2. **Encryption at rest** (database encryption)
3. **Contractual safeguards** with our service providers
4. **Your explicit consent** (obtained during registration)

---

## 6. Telemetry Data Retention

### 6.1 High-Frequency Telemetry

| Data Type | Collection Frequency | Retention Period | Purpose |
|---|---|---|---|
| **Raw telemetry** (SoC, power flows, battery health) | Every 5–15 seconds | 90 days | Real-time display, short-term trends |

### 6.2 Daily Statistics

| Data Type | Aggregation Level | Retention Period | Purpose |
|---|---|---|---|
| **Daily statistics** | Aggregated from raw telemetry | 2 years | Seasonal comparison, monthly trends |

### 6.3 Monthly Statistics

| Data Type | Aggregation Level | Retention Period | Purpose |
|---|---|---|---|
| **Monthly statistics** | Aggregated from daily statistics | Permanent | Year-over-year comparison, long-term trends |

### 6.4 Cross-Year Data Comparison

You may compare current data with historical data from previous years. For example, you can compare this spring's energy production against last spring's to assess battery degradation or seasonal patterns.

### 6.5 Account Data and Other Records

| Data Type | Retention Period |
|---|---|
| **Account data** | Duration of account + 30 days (soft delete) |
| **Payment records** | As required by law (typically 7 years) |
| **Audit logs** | 2 years |

**Account deletion:** If you delete your account, your personal information is deleted within 30 days, except where we are required by law to retain it.

---

## 7. Your Rights

Depending on your country of residence, you may have the following rights:

### 7.1 All Users

| Right | How to Exercise |
|---|---|
| **Access** | Request a copy of your personal information |
| **Correction** | Update or correct inaccurate information |
| **Deletion** | Request deletion of your personal information |
| **Withdraw consent** | Withdraw consent to data processing at any time |
| **Lodge a complaint** | Contact us, or your local privacy regulator |

### 7.2 EU/EEA/UK Users (GDPR)

| Right | How to Exercise |
|---|---|
| **Right to data portability** | Request your data in a structured, machine-readable format |
| **Right to restriction** | Request that we restrict processing of your data |
| **Right to object** | Object to processing based on legitimate interests |
| **Right to non-discrimination** | We never discriminate against you for exercising your rights |

### 7.3 Australian Users

You have rights under the *Privacy Act 1988* (Cth), including the right to access and correct your personal information.

### 7.4 New Zealand Users

You have rights under the *Privacy Act 2020*, including the right to access and correct your personal information, and the right to complain to the Office of the Privacy Commissioner.

### 7.5 Encrypted Log Access and Dispute Resolution

If you have encrypted operation logs stored on our VPS (see Section 3.4), you have the right to:

- **Access your encrypted logs** at any time during the 90-day retention period
- **Decrypt your logs** by providing your password to decrypt your private key
- **Use decrypted logs as evidence** in any dispute resolution process

We cannot access, read, or decrypt your operation logs without your password. In the event of a dispute, you may voluntarily provide your password to decrypt the logs for use as evidence.

---

## 8. Security

We implement appropriate technical and organisational measures to protect your personal information:

| Measure | Detail |
|---|---|
| **Encryption in transit** | TLS 1.2+ for all connections |
| **Encryption at rest** | Database encryption |
| **Zero knowledge** | Your gateway password and MQTT credentials are never sent to our servers |
| **Access controls** | Role-based access, audit logging |
| **Regular updates** | Security patches applied promptly |

**Data breach notification:** If a breach occurs that is likely to result in serious harm, we will notify:
- **New Zealand users:** The Office of the Privacy Commissioner and affected individuals within 72 hours
- **Australian users:** The OAIC and affected individuals as required
- **EU/EEA users:** The relevant supervisory authority within 72 hours

---

## 9. Third-Party Service Providers

We use the following third-party service providers:

| Provider | Purpose | Location |
|---|---|---|
| **Stripe** | Payment processing | USA |
| **Resend** | Email notifications and receipts | [Location TBD] |
| **OVHcloud (Sydney)** | VPS hosting — server infrastructure for the cloud service | Australia |

**We ensure all providers:**
- ✅ Have appropriate security measures
- ✅ Are bound by data processing agreements
- ✅ Only process data as instructed by us
- ✅ Do not sell or independently use your data

---

## 10. Cookies and Tracking

| Type | Purpose |
|---|---|
| **Session cookies** | Authentication (essential) |
| **Preference cookies** | Remember your settings (optional) |

**We do NOT use:**
- ❌ Advertising cookies
- ❌ Third-party tracking cookies
- ❌ Analytics cookies that track you across sites

---

## 11. Children's Privacy

Our service is not directed at children under 16. We do not knowingly collect personal information from children under 16. If you believe we have collected information from a child under 16, please contact us.

---

## 12. Changes to This Policy

We may update this Privacy Policy from time to time. We will notify you of material changes via:
- Email to your registered address
- Prominent notice on our website

**Your continued use of the service after changes take effect constitutes acceptance of the revised policy.**

---

## 13. Contact Information

If you have questions about this Privacy Policy or wish to exercise your rights, please contact:

| Method | Detail |
|---|---|
| **Email** | [Email TBD] |
| **Privacy Officer** | [Name TBD] |
| **Postal Address** | [Address TBD, New Zealand] |

**You may also lodge a complaint with:**
- **New Zealand:** Office of the Privacy Commissioner (www.privacy.org.nz)
- **Australia:** Office of the Australian Information Commissioner (www.oaic.gov.au)
- **EU/EEA:** Your local Data Protection Authority

---

## 14. Disclaimer

ReSpark is an **independent third-party service** and is **not affiliated with, endorsed by, or representing** Energizer Brands, LLC, Enertek Holdings Pty Ltd, or any of their affiliates.

---

## Version History

| Version | Date | Changes |
|---|---|---|
| v0.1 | 2026-10-14 | Initial draft |
| v0.2 | 2026-10-15 | Added Agent Operation Logs (3.4), tiered telemetry retention (6), encrypted log access rights (7.5), real-time upload clarification (3.3) |

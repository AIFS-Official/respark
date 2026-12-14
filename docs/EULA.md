# ReSpark — End User License Agreement (EULA)

**Effective Date:** [Date]
**Last Updated:** 2026-10-14
**Version:** v0.1 (Draft)

---

## 1. Introduction

This End User License Agreement ("Agreement") is a legal agreement between you ("User", "you", "your") and ReSpark ("we", "us", "our") for the use of the ReSpark cloud monitoring and management service ("Service").

**ReSpark is an independent third-party service and is not affiliated with, endorsed by, or representing** Energizer Brands, LLC, Enertek Holdings Pty Ltd, 8 Star Energy, or any of their affiliates.

By using the Service, you agree to be bound by this Agreement. If you do not agree, do not use the Service.

---

## 2. Description of Service

ReSpark provides cloud monitoring and management for products whose original manufacturer cloud service has been discontinued. Initially focused on Energizer Homepower (Enertek HP-series) battery systems.

The Service includes:
- **Monitoring:** Real-time display of battery status, power flows, and energy data
- **Management:** Remote configuration of battery settings (optional, disabled by default)
- **History:** Historical data and trends
- **Notifications:** Email alerts for system events

---

## 3. User Responsibilities

### 3.1 Account Security

- You are responsible for maintaining the confidentiality of your account credentials
- You are responsible for all activities that occur under your account
- You must notify us immediately of any unauthorized use of your account

### 3.2 Acceptable Use

You agree to use the Service only for its intended purpose and in accordance with all applicable laws and regulations.

You agree NOT to:
- Use the Service for any illegal purpose
- Attempt to reverse-engineer our Service beyond what is documented
- Interfere with or disrupt the Service
- Use the Service to control devices you do not own or have permission to access
- Resell or redistribute our Service without written permission
- Use automated scripts to abuse the Service

### 3.3 Device Ownership

You represent and warrant that:
- You own or have legal authority to manage the devices you connect to our Service
- You have the right to modify the network settings of your devices
- Your use of the Service does not violate any agreement with third parties

---

## 4. Service Limitations

### 4.1 No Guarantee of Availability

**THE SERVICE IS PROVIDED "AS IS" AND "AS AVAILABLE" WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED.**

We do not warrant that:
- The Service will be uninterrupted or error-free
- Defects will be corrected
- The Service is free of viruses or harmful components

### 4.2 Third-Party Dependencies

Our Service depends on third-party infrastructure, including:
- **OVHcloud** (VPS hosting, Sydney, Australia)
- **Stripe** (payment processing)
- **Resend** (email notifications)

We are not responsible for the acts or omissions of these third parties.

### 4.3 Battery Safety

**WE DO NOT CONTROL YOUR BATTERY'S ELECTRICAL SYSTEMS.**

- Battery Management Systems (BMS) operate independently of our Service
- We do not modify firmware, BMS protection parameters, cell settings, or grid-tie parameters
- Any battery safety issues are the responsibility of the battery manufacturer and your installer
- We strongly recommend you maintain appropriate insurance coverage for your battery system

---

## 5. Control Functionality

### 5.1 Optional Feature

Control functionality (remote configuration of battery settings) is **disabled by default**. You must explicitly enable it in your account settings.

### 5.2 Risk Acknowledgment

By enabling control functionality, you acknowledge and accept the following risks:

| Risk | Description |
|---|---|
| **Software bugs** | Our software may contain bugs that could cause incorrect commands to be sent to your battery |
| **Network issues** | Network latency or interruptions could cause commands to be delayed, duplicated, or lost |
| **Misconfiguration** | Incorrect settings could cause your battery to behave unexpectedly |
| **Security breaches** | Our platform could be compromised, allowing unauthorized access to your battery |

### 5.3 Limitations

- We only allow control of parameters that were available in the original manufacturer's app
- We do not allow control of firmware, BMS protection parameters, cell settings, or grid-tie parameters
- All control commands are logged and can be audited
- You can disable control functionality at any time

### 5.4 No Professional Advice

**WE DO NOT PROVIDE PROFESSIONAL ADVICE.**

Our Service is a tool for monitoring and managing your devices. We do not provide:
- Electrical engineering advice
- Battery safety advice
- Compliance advice (electrical codes, grid-tie regulations)
- Financial advice (return on investment, energy savings)

You should consult qualified professionals for advice specific to your situation.

---

## 6. Data and Privacy

### 6.1 Data Collection

We collect and process your personal information as described in our Privacy Policy. By using the Service, you consent to such processing.

### 6.2 Zero Knowledge Principle

Your gateway password and MQTT credentials are **never** sent to our servers. They are stored only on your local Agent.

### 6.3 Data Retention

| Data Type | Retention Period |
|---|---|
| Raw telemetry data | 90 days |
| Aggregated telemetry (1-min) | 13 months |
| Aggregated telemetry (1-hour) | 5 years |
| Account data | Duration of account + 30 days (soft delete) |
| Payment records | As required by law (typically 7 years) |
| Audit logs | 2 years |

---

## 7. Payment and Subscription

### 7.1 Subscription Fee

- **Price:** NZ$3.00 per month (GST inclusive), charged in NZD
- **Billing cycle:** Monthly, automatically charged via Stripe
- **First month:** Free trial

### 7.2 Currency

- All prices are listed in **NZD** (New Zealand Dollars)
- Australian users' banks will convert the amount and may charge a foreign-currency fee
- We are not responsible for any exchange rate differences or bank fees

### 7.3 Cancellation

You can cancel your subscription at any time:
- Via the account settings in the web app
- By emailing us at [Email TBD]

**What happens when you cancel:**
- Your subscription stops renewing immediately
- You retain access until the end of the paid period
- Your account is permanently deleted 30 days after cancellation

### 7.4 Refunds

- All sales are final unless otherwise stated
- We do not offer refunds for change of mind
- Refunds may be issued at our sole discretion for: duplicate charges, service not delivered, or billing errors

---

## 8. Limitation of Liability

### 8.1 Maximum Extent Permitted by Law

**TO THE MAXIMUM EXTENT PERMITTED BY LAW:**

- **WE ARE NOT LIABLE** for any indirect, incidental, special, consequential, or punitive damages
- **OUR TOTAL LIABILITY** for any claims arising from this Agreement shall not exceed the amount you paid us in the 12 months preceding the claim
- **WE ARE NOT RESPONSIBLE** for any damage to your battery, property, or person arising from use of our Service

### 8.2 Consumer Protection Laws

**Nothing in this Agreement excludes or limits any rights you may have under:**
- **New Zealand:** Consumer Guarantees Act 1993, Fair Trading Act 1986
- **Australia:** Australian Consumer Law (Competition and Consumer Act 2010)

These laws provide guarantees and rights that cannot be excluded by contract. If any provision of this Agreement conflicts with these laws, the relevant law prevails.

### 8.3 Battery and Electrical Safety

**WE ARE NOT RESPONSIBLE FOR:**
- Any damage to your battery, inverter, or electrical system
- Any injury or death arising from battery failure
- Any property damage arising from battery failure
- Any loss of data or business interruption
- Any fines or penalties imposed by regulatory authorities

**You are responsible for:**
- Maintaining appropriate insurance coverage for your battery system
- Ensuring your battery installation complies with all applicable electrical codes and regulations
- Consulting qualified professionals for battery safety and compliance

---

## 9. Intellectual Property

- Our Service, including the website, web app, and software, is owned by us
- You may not copy, modify, or distribute our software without permission
- Battery telemetry data belongs to you; we only process it on your behalf
- Trademarks of Energizer, Enertek, and their affiliates remain the property of their respective owners

---

## 10. Termination

### 10.1 Termination by You

You may terminate this Agreement at any time by canceling your subscription and deleting your account.

### 10.2 Termination by Us

We may terminate this Agreement and your access to the Service if:
- You breach any provision of this Agreement
- You fail to pay your subscription fees
- We are required to do so by law
- We discontinue the Service

### 10.3 Effect of Termination

Upon termination:
- Your right to use the Service immediately ceases
- We will delete your personal information within 30 days (except records required by law)
- Any outstanding fees remain due

---

## 11. Governing Law

- This Agreement is governed by the laws of **New Zealand**
- Any disputes will be resolved in the courts of **住家, New Zealand**
- If you are located in the European Union, you may have additional rights under your local consumer protection laws

---

## 12. Changes to This Agreement

- We may update this Agreement from time to time
- Material changes will be communicated via email at least 30 days before taking effect
- Your continued use of the Service after changes take effect constitutes acceptance

---

## 13. Contact Information

| Method | Detail |
|---|---|
| **Email** | [Email TBD] |
| **Website** | ReSpark.cloud |

---

## 14. Acknowledgment

By using the ReSpark Service, you acknowledge that:
1. You have read and understood this Agreement
2. You agree to be bound by its terms
3. You understand the risks associated with using the Service
4. You understand that we are not affiliated with the original manufacturer
5. You understand that we do not provide professional advice
6. You are responsible for maintaining appropriate insurance coverage

---

## Version History

| Version | Date | Changes |
|---|---|---|
| v0.1 | 2026-10-14 | Initial draft |

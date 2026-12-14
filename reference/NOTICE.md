# 參考來源與授權聲明

本目錄下的以下檔案來自社群專案，**MIT 授權**，僅作技術參考。

| 檔案 | 來源 |
|---|---|
| `openhomepower-hass-registers.yaml` | https://github.com/seanlewis/openhomepower-hass （`custom_components/openhomepower/registers.yaml`） |
| `openhomepower-hass-protocol.py` | 同上（`custom_components/openhomepower/protocol.py`） |
| `openhomepower-hass-README.md` | 同上（README） |
| `openhomepower-hass-manifest.json` | 同上（`manifest.json`） |
| `openhomepower-broker-README.md` | https://github.com/seanlewis/openhomepower-broker （README） |
| `openhomepower-broker-DOCS.md` | 同上（`broker/DOCS.md`） |

抓取日期：2026-10-14（此時 openhomepower-hass 為 v0.7.4、broker 為 v0.2.2+，register map `spec_version: 1`，
已驗證機型 HP6 12.2 kWh，gateway `weclouds wegw7628` / OpenWrt 19.07）。

## 使用規則

1. 本專案若採用其 register map 或解析邏輯，**必須在 README 標註來源與 MIT 授權**。
2. **不要**直接修改 `registers.yaml` 內既有條目。若自家電池數值不同，
   依原作者要求**新增模型區塊**（`models:`），以免破壞已驗證硬體的相容性。
3. 每欄位的 `confidence` 等級（`confirmed` / `candidate` / `derived`）在我們的 UI 上
   **必須可視化區分**，不可把未驗證數值當成確認值呈現給用戶。

## 原作者

Sean Lewis（紐西蘭車主，Energizer Homepower Owners NZ 社群成員）— P2 邀請制受測車主的潛在合作人選。

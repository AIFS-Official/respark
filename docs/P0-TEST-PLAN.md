# P0 實機驗證計畫（P0 Test Plan）

> 專案：ReSpark ｜ 文件版本：**v0.3（Lenna 審閱補強，實質重寫）** ｜ 日期：2026-10-14
> 維護者：Lenna（專案負責人）｜ 文件狀態：**待擁有者放行才可執行**
> 適用對象：**非工程師的車主（擁有者）照著跑也能看懂**；工程師可直接複製指令。
> 相關文件：`../PROJECT-MEMORY.md`、`../DESIGN.md` §7、`./ARCHITECTURE.md`、`./AGENT-GATEWAY-PLAN.md`、`../reference/*`
> 標記規則：`【已證實】`＝有實測／社群已驗證；`【推測】`＝合理但未驗證；`【待驗證】`＝必須實測才能確定。
> ⚠️ **本計畫尚未在 `192.168.1.5` 上實測過任何一步。** 所有「會看到什麼」都是**預期**，不是實測結果。

---

## 🔴 第 0 條：這份文件現在還不能執行

`192.168.1.5` 是擁有者自己的電池 gateway。

> **在擁有者明確說「P0 可以開始」之前，任何人都不得執行本文件任何一條指令。**
> 包含**禁止** ping、curl、埠掃描、SSH、以及任何「只是看看」的動作。

**綠燈條件（三者都要成立）**：
1. 擁有者明確說「P0 可以開始」。
2. 擁有者在場或可即時聯絡（手機／訊息）。
3. 擁有者知道「**電池會被暫時導離原廠雲端**」（階段 6 開始），並同意。

**黃燈（先問再動）**：任何與本文件不同的指令、任何「順便試一下」的念頭。
**紅燈（立刻停手並還原）**：見 §13「失敗即中止」清單。

---

## 0. 一頁看懂（給擁有者）

### 0.1 P0 到底要證明什麼

> **P0 的目標只有一句話：在不破壞電池的前提下，證明我們能「安全地看到數據」而且「隨時能還原」。**

P0 通過的定義（三項全部成立才算通過）：

| # | 條件 | 怎麼算達成 |
|---|---|---|
| 1 | 能從家端看到電池的**即時 SoC 與功率曲線**，且數字合理 | 階段 3 或階段 6 解出數值，並與原廠 portal（若還看得到）對得上 |
| 2 | 能**一鍵還原**回原廠 Enertek 連線 | 階段 7 執行後，portal 恢復顯示該電池 |
| 3 | 全程**沒有動到** firmware、BMS 參數、電芯設定、併網／AS4777 參數 | 逐項勾稽（§11 紀錄表） |

### 0.2 P0 分成兩半，順序不可顛倒

| 半 | 階段 | 性質 | 對電池的改動 | 可否只做一半 |
|---|---|---|---|---|
| **A. 唯讀勘查** | 階段 0–4 | 只看、只讀、不寫 | 完全沒有 | ✅ **只做 A 就有價值**（見 0.3） |
| **B. 接管測試** | 階段 5–7 | 改 iptables 把電池導向我們的 broker | 1 條可逆規則 + 重開機 | ❌ 階段 6/7 必須成對，不能只做 6 |

### 0.3 重要：A 與 B 是兩個獨立的里程碑

**這是本版新增的關鍵區分。**

- 社群事實【已證實，來自 `reference/openhomepower-hass-README.md`】：**大多數機型的「監看」不需要動 broker**，
  只要用 SSH 讀 gateway 的 `/tmp/wemonitor.log` 就能解碼遙測（社群稱 "SSH source"）。
- 因此 **P0-A（唯讀）就能達成「看到數據」**，而且**完全零改動**。
- **階段 6 的接管（DNAT）只有一個目的：讓「控制」不再依賴原廠雲端**，以及讓**不寫 log 的機型**也能取到數據。

> **建議路線**：先做完 P0-A 並**停在那裡**，讓擁有者用幾天確認數據正確；
> 再另開一個維護窗口做 P0-B。**不要同一天一次做完。**
> 理由：把「未知」拆成兩次小的未知，出錯時歸因容易，且電池暴露在風險中的時間最短。
>
> 【待驗證】社群說「大多數機型」不需 broker 即可監看，但**擁有者家這台是否屬於那一類尚未確認**
> —— 這正是階段 3 要回答的問題（`wemonitor.log` 是否存在、能否解碼）。

### 0.4 風險與時間

| 階段 | 內容 | 對電池風險 | 可還原？ | 預估時間（含等待） |
|---|---|---|---|---|
| 0 | 乾跑演練（紙上演練還原） | 無 | 不需要 | 15 分 |
| 1 | SSH 登入 | 極低 | 不需要 | 5–15 分 |
| 2 | 硬體盤點（flash／opkg／RAM） | 極低（唯讀） | 不需要 | 15 分 |
| 3 | 抓 log 並解碼 | 極低（唯讀） | 不需要 | 30 分 |
| 4 | 讀 MQTT 設定 | 極低（唯讀，憑證敏感） | 不需要 | 5 分 |
| — | **P0-A 到此結束（建議收工）** | — | — | **約 1.5 小時** |
| 5 | 起本地 broker（在 Agent 主機） | **無**（完全不碰電池） | 停掉即可 | 30–60 分 |
| 6 | 接管（DNAT）⚠️ | **中** | ✅ 階段 7 | 15 分 + 等 2–5 分 |
| 7 | 還原回 Enertek | 低 | — | 10 分 + 等 5–15 分 |
| — | **P0-B 到此結束** | — | — | **約 1.5–2 小時** |

---

## 1. 開跑前檢查表（Pre-flight，逐項打勾才可開始）

- [ ] **綠燈三條件**成立（§0 紅框）。
- [ ] **維護窗口**已選定：電池會被暫時導離原廠雲端，選一個**家中用電不敏感、有人在家**的時段。
- [ ] **擁有者在場**，且能同時操作一台與電池同網路的電腦。
- [ ] 這台電腦有終端機：macOS「終端機」／Windows 10、11 內建「PowerShell」／Linux shell。
- [ ] 這台電腦有 SSH：macOS／Linux 內建；Windows 10/11 內建 `ssh`（在 PowerShell 打 `ssh -V` 應有回應）。
- [ ] **P0 記錄夾**已建立（例如 `~/hp-p0-20261014/`），用來放：截圖、log、`frames.txt`、解碼結果、紀錄表。
- [ ] **離線備份位置**可用（USB 或你信任的位置），用來放 `firewall.user` 備份。
- [ ] 手機／相機可拍下**機身貼紙**（型號：HP6 / HP-6M / HP-6S）。
- [ ] 已讀過 §2.2「憑證處理規則」，並同意照做。
- [ ] **確認沒有在跑任何自動化**：不要同時進行其他專案的 gateway 實驗。

> ⚠️ **不得自行安裝任何軟體**（apt / pip / npm / brew / docker 一律禁止）。
> 需要 `mosquitto-clients`（`mosquitto_sub` / `mosquitto_pub`）等工具時，
> **向 維護 agent 提出**，由 維護 agent 在「跑 Agent 的那臺機器」上安裝。
> 本文件所有步驟在**不安裝任何東西**的前提下都能走完（解碼用 `reference/` 的純函式）。

### 1.1 需要準備的工具（都不需要安裝）

| 工具 | 用途 | 取得方式 |
|---|---|---|
| `ssh` | 登入 gateway | 系統內建 |
| Python 3 | 解碼遙測 frame | macOS／多數 Linux 內建；Windows 可用 WSL 或請 維護 agent 協助 |
| `reference/openhomepower-hass-protocol.py` | 解碼純函式 | 已在專案目錄 |
| `reference/openhomepower-hass-registers.yaml` | register 對照表 | 已在專案目錄 |

---

## 2. 名詞、座標與規矩

### 2.1 座標表

| 符號 | 意思 | 本專案的值 |
|---|---|---|
| `<battery-ip>` | 電池 gateway 在區網的 IP | `192.168.1.5`（經 Tailscale 可達，76 ms） |
| `<agent-host>` | 跑「家端 Agent」的機器 | P0 可先用開發機或一台家端主機（形態 B） |
| gateway 登入 | SSH／Web 帳密 | `homepower` / `123456`（**預設值**；P0 要順便確認是否還是預設） |
| MQTT 對外埠 | 電池寫死去連的埠 | `1884`（**明文**，位址寫死於韌體，改不了） |
| Topic 命名 | 每臺電池一組（**只在家內使用**） | `Enertek/<10 位 topic serial>/#` |
| 我們的雲端 topic | 我們自己的命名空間（雲端只看得到這個） | `hp/v1/...`（見 `ARCHITECTURE.md`） |

### 2.2 憑證處理規則（**強制**，違反等於破壞零知識紅線）

`we2.mqtt.user` / `we2.mqtt.pwd` 是**電池連 broker 用的帳密**。規則：

1. **只准**寫進「跑 Agent 那臺機器」上的本機設定檔，權限 `600`。
2. **永不**上傳雲端、**永不**貼進任何對話（包含 AI 對話）、**永不**進 git、**永不**進雲端筆記。
3. 截圖時**必須遮蔽**這兩行；`uci show we2 | grep mqtt` 的完整輸出不要整段貼給任何人。
4. 記錄表只記「有／沒有讀到」與 `topic serial`，**不記帳密內容**。
5. P0 結束後，若該檔案不再需要，**刪掉它**。

### 2.3 給擁有者看的「安全禮儀」（每次開跑前念一次）

1. 每一步都有「**改動**」欄位。寫「❌ 無」的，做完就沒事了。
2. 看到 **⚠️ 會改設定** 的步驟，代表**有寫入**，一定要做完整、並在最後做**階段 7 還原**。
3. 出現**沒見過的錯誤**，或**電池失聯超過 10 分鐘**沒回來 → **停手、回報、不要自己亂試**。
4. 全程**不要**碰：firmware 頁面／升級、BMS 參數、電芯設定、併網／AS4777 參數。
5. 任何時刻覺得「不對勁」，**就做階段 7 還原**。**還原永遠是安全的**，也是我們唯一的信任基礎。

---

## 3. 階段總覽

```
┌─ P0-A 唯讀勘查（完全不改動任何東西）───────────────────┐
│  階段 0  乾跑演練      → 先演練「怎麼還原」，再動手        │
│  階段 1  連得上嗎      → SSH 進 gateway（唯讀）            │
│  階段 2  這台是什麼    → 機型／架構／韌體／flash／RAM／opkg │
│  階段 3  抓遙測 log    → 取 wemonitor.log 並在本地解碼      │
│  階段 4  讀 MQTT 設定  → uci show we2（憑證只留本機）       │
└──────────── ★ 建議在此收工，觀察數日 ★ ────────────────┘
┌─ P0-B 接管測試（改 1 條可逆規則）──────────────────────┐
│  階段 5  起本地 broker → 在 <agent-host> 準備好，還沒連過來  │
│  階段 6  接管（可逆）⚠️ → DNAT :1884 → Agent，並驗證        │
│  階段 7  還原          → 一鍵還原回 Enertek                 │
└──────────── 階段 6/7 必須成對執行 ─────────────────────┘
```

---

## 階段 0｜乾跑演練（不動任何東西，15 分）

| 欄位 | 內容 |
|---|---|
| **目的** | 在動任何設定之前，**先把「怎麼還原」走一遍**。可回滾不是靠勇氣，是靠事前演練。 |
| **改動** | ❌ 無（完全不碰電池） |
| **誰做** | 擁有者 + 工程師一起 |

**做三件事：**

1. **寫下還原指令卡**（一張紙或手機記事，放在手邊）。內容就是階段 7 的兩行：
   ```sh
   sed -i '/--dport 1884 -j DNAT/d' /etc/firewall.user
   reboot
   ```
   > 這兩行**現在不用執行**。它們只是「出事時要貼的東西」。確認你能在 60 秒內拿到它們。

2. **確認還原的驗證方式**：用原廠 portal（`portal.energizerhomepower.com`）或手機上若還留著的 App，
   **現在先看一次**你的電池在不在、顯示什麼數字，**截圖存檔**。
   > 這是「還原成功」的比較基準。**沒有這個基準，我們無法證明還原成功。**

3. **確認電池在接管前的正常狀態**：記下現在的 SoC、正在充電還是放電、有沒有排程在跑。

**預期結果：** 手邊有還原指令卡、有原廠 portal 的基準截圖。
**失敗處理：** 如果 portal 現在就已經看不到你的電池 → **先停下來回報**，因為「還原成功」將無從驗證。
**還原：** 不需要（什麼都沒做）。

---

## 階段 1｜連得上嗎（SSH 登入，唯讀）

| 欄位 | 內容 |
|---|---|
| **目的** | 確認能從你的電腦 SSH 進電池 gateway，並記錄密碼是否仍為預設值。 |
| **改動** | ❌ 無（只是登入，不寫任何設定） |
| **前置** | 綠燈三條件成立；§1 檢查表全部打勾。 |
| **預估** | 5–15 分 |

**指令：**

```sh
ssh -p 34522 -o HostKeyAlgorithms=+ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa homepower@<battery-ip>
```

- 第一次連會問 `Are you sure you want to continue connecting?` → 輸入 `yes`。
- 接著要密碼 → 輸入 `123456`（**螢幕不會顯示任何字元，這是正常的**）。
- 成功會出現提示字元（社群觀察為 `root@...` 或 OpenWrt 風格提示）。

**預期輸出：** 進入 shell。
**記錄：** 登入成功／失敗；密碼是否仍為預設。

**失敗處理：**

| 症狀 | 原因 | 處理 |
|---|---|---|
| `no matching host key type found` | 你的 SSH 比 gateway 新 | 確認有加 `-o HostKeyAlgorithms=+ssh-rsa`；再不行再加 `PubkeyAcceptedAlgorithms=+ssh-rsa` |
| `Permission denied` | 密碼不是預設，或打錯 | **不要暴力嘗試**（連錯會留紀錄也可能鎖住）。回報擁有者 |
| `Connection timed out` | 不在同區網／Tailscale 沒通 | 用**你手上已知可達的方式**確認網路（例如 ping 你家的路由器）。**不要對電池做埠掃描** |
| 輸入密碼後被立即斷線 | gateway 忙碌／殘留連線 | 等 30 秒再試一次；連續失敗 3 次就停 |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | 你之前連過不同裝置用同 IP | **停手回報**（可能是 IP 被別的裝置拿走） |

**還原：** 不需要（輸入 `exit` 登出）。

---

## 階段 2｜這台 gateway 是什麼（硬體盤點，唯讀）

| 欄位 | 內容 |
|---|---|
| **目的** | 量到：CPU 架構、OpenWrt 版本、**flash 剩餘空間**、**RAM 剩餘**、`/tmp` 可否執行、`opkg` 是否可用。 |
| **改動** | ❌ 無（全部是讀檔／讀 `/proc`） |
| **預估** | 15 分 |

**指令（在同一個 SSH session 內逐條貼）：**

```sh
# 2.1 你是誰
uname -a
cat /etc/openwrt_release
cat /proc/cpuinfo | head -20

# 2.2 flash / 分割區（關鍵：還要多少空間）
df -h
df -k
cat /proc/mtd

# 2.3 這是 overlay 嗎（寫 /etc 會不會真的落到 flash）
mount | grep -E 'overlay|jffs2|/tmp|/rom'

# 2.4 RAM（影響能不能跑 broker + TLS）
free -m 2>/dev/null || cat /proc/meminfo | head -5

# 2.5 /tmp 能不能放並執行檔案（tmpfs 通常在 RAM）
ls -ld /tmp
touch /tmp/hp_probe && chmod +x /tmp/hp_probe && /tmp/hp_probe ; echo "exec-exit=$?"
rm -f /tmp/hp_probe

# 2.6 opkg 可用性（先只看版本，不要 update）
opkg --version 2>&1 | head -3
opkg list-installed 2>&1 | head -40
cat /etc/opkg/distfeeds.conf 2>/dev/null || cat /etc/opkg.conf

# 2.7 這臺有沒有 USB（外部儲存的可能性）
ls /dev/sd* 2>/dev/null ; lsusb 2>/dev/null | head -5 ; echo "usb-check-done"
```

**預期輸出（關鍵值）：**

- `uname -a` → 含 `mips`。MT7628 = **mipsel / mips_24kc**（小端、soft-float）。
- `openwrt_release` → `DISTRIB_RELEASE='19.07.x'`、`DISTRIB_TARGET='ramips/mt76x8'`。
- `df -h` → **看 `/overlay` 或 `/` 的 Available**，這就是「flash 還剩多少」。
  社群資料【已證實】總量通常僅 **16 MB**，可自由使用的常常**只剩幾 MB**。
- `mount` → 確認 `/tmp` 是 `tmpfs`（在 RAM）：**放這裡的東西重開機就消失**（對我們是好事：不磨損 flash）。
- `free -m` → 記下 available。社群未提供此數值【待驗證】。
- `opkg --version` → 有回應代表 opkg 存在。

**失敗處理：**

| 症狀 | 原因 | 處理 |
|---|---|---|
| `df -h` 沒有 overlay 那行 | 分割命名不同 | 貼 `df -k` 全文回報，**不要猜** |
| `/tmp/hp_probe` 執行被拒（Permission denied / noexec） | `/tmp` 掛了 `noexec` | **重要發現**：代表「執行檔放 /tmp 直接跑」不通 → 記下，見 `AGENT-GATEWAY-PLAN.md` |
| `opkg: not found` | 韌體精簡 | 記下 → 只能走「靜態執行檔」路線 |
| `opkg list-installed` 輸出極長 | 正常 | 用 `| head -40` |
| `free`／`lsusb` 不存在 | 精簡韌體 | 正常，改用 `/proc/meminfo`；記「無 lsusb」 |

**還原：** 不需要（`/tmp/hp_probe` 已刪；`/tmp` 是 RAM，重開機自動清空）。

> ⚠️ **不要在階段 2 執行 `opkg update`。**
> 它會寫入 flash、並連外抓套件清單；OpenWrt 19.07 已 EOL【已證實，社群與 OpenWrt 官方一致】，
> 官方 feed 多半已移往 `archive.openwrt.org`【推測，需驗證】，很可能失敗並浪費 flash。
> 要不要跑留到看完剩餘空間再決定（見 `AGENT-GATEWAY-PLAN.md` §4）。

---

## 階段 3｜把遙測 log 抓下來解碼（唯讀）

| 欄位 | 內容 |
|---|---|
| **目的** | 從 gateway 的本地日誌取出真實 frame，**在本地**解碼成 SoC／功率，證明協定可讀。 |
| **改動** | ❌ 無（只讀 `/tmp/wemonitor.log`） |
| **預估** | 30 分 |

**指令（SSH 內）：**

```sh
# 3.1 先確認 log 存在、多大
ls -la /tmp/wemonitor.log
wc -l /tmp/wemonitor.log

# 3.2 看看裡面長什麼樣（前 40 行）
head -40 /tmp/wemonitor.log

# 3.3 確認有 frame（0104 = function 0x04 的 frame 開頭）
grep -oE '0104[0-9a-fA-F]+' /tmp/wemonitor.log | head -20

# 3.4 找 topic serial（遙測主題裡的 10 位數字）
grep -oE 'Enertek/[0-9]+/' /tmp/wemonitor.log | head -1
```

**預期輸出：** `0104...` 開頭的成對 hex 字串（每條含 CRC 結尾）；`Enertek/<10 位數字>/`。

**把 frame 帶回本地解碼（在「你的電腦」上，不在 gateway 上）：**

1. 抓一批 frame 存成 `frames.txt`（一行一條，**只留 hex，不要含帳密**）：
   ```sh
   grep -oE '0104[0-9a-fA-F]+' /tmp/wemonitor.log > /tmp/frames.txt
   wc -l /tmp/frames.txt
   ```
   然後把 `/tmp/frames.txt` 內容複製回你的電腦（或直接把上面那行改成 `> /dev/stdout` 貼回）。
2. **把解碼器複製一份、改名**（`reference/` 內的檔案**不准修改**，所以用複製的）：
   ```sh
   mkdir -p ~/hp-p0-20261014/tools
   cp <repo>/reference/openhomepower-hass-protocol.py \
      ~/hp-p0-20261014/tools/protocol.py
   ```
   > 為什麼要改名：Python 不能 import 含連字號 `-` 的檔名。
   > （v0.2 草稿寫的 `import_module("openhomepower-hass-protocol")` **不會成功**，本版已修正。）
3. 解碼（把 `frames.txt` 路徑換成實際位置）：
   ```python
   import sys, pathlib
   sys.path.insert(0, str(pathlib.Path.home() / "hp-p0-20261014" / "tools"))
   import protocol as p

   lines = pathlib.Path.home().joinpath("hp-p0-20261014", "frames.txt").read_text().splitlines()
   frames = p.iter_frames(lines)
   regs = p.merge(frames)
   print("frames:", len(frames), "regs:", len(regs))
   print("SoC%   :", regs.get(5))
   print("Volt   :", (regs.get(4) or 0) * 0.1, "V")
   print("ChgW   :", regs.get(17))
   print("DisW   :", regs.get(16))
   print("SolarW :", regs.get(7))
   print("Clock  :", p.decode_clock(regs))
   print("FWsn   :", p.decode_ascii(regs, range(120, 125)))
   ```

**判讀：** SoC 應在 0–100；電壓約 50–54 V（HP6）；充／放電功率不應同時為大值；
`Clock` 應接近現在時間（裝置時鐘**不隨日光節約調整**，差 1 小時是正常的）。

**解碼規則速查**（完整見 `reference/openhomepower-hass-registers.yaml`）：

| register | 意義 | scale | confidence |
|---|---|---|---|
| 5 | SoC % | ×1 | confirmed |
| 4 | 電池電壓 | ×0.1 V | confirmed |
| 17 | 充電功率（AC） | ×1 W | confirmed |
| 16 | 放電功率（AC） | ×1 W | confirmed |
| 7 | 太陽能 PV 功率（signed） | ×1 W | confirmed |
| 26 / 27 | 併網輸出／輸入 | ×1 W | confirmed |
| 0 | 運作模式（0=自動、32=強制電網充電） | — | confirmed |
| 76–78 | 裝置時鐘（packed byte pairs） | — | confirmed |
| 120–124 | 韌體序號（ASCII） | — | confirmed |
| 88 | 電池健康度（SOH） | ×1 % | candidate |
| 141 / 142 | 溫度 1／2（signed） | ×1 °C | candidate |

> 每欄位的 `confidence`（`confirmed` / `candidate` / `derived`）**在我們的 UI 上必須可視化區分**
> （`../reference/NOTICE.md` 規則 3）。P0 的紀錄表也要標明哪些數字是 confirmed。

**失敗處理：**

| 症狀 | 原因 | 處理 |
|---|---|---|
| `grep` 找不到 `0104` | 這臺不寫這種 log（部分機型只走 MQTT） | **重要發現**：記下 → 數據只能從階段 5–6 的 MQTT 取得 |
| 解碼全部 `CRC mismatch` | 抓到 gateway 重啟期的壞 frame | 正常，`iter_frames` 會自動跳過；多抓一些 |
| `frames: 0` 但檔案有內容 | frame 被截斷／混雜其他文字 | 檢查 `frames.txt` 是否一行一條純 hex |
| SoC 明顯不合理（例如 7000） | 抓錯 register 語意或該機型不同 | 對照 `registers.yaml` 的 confidence，**保留 raw frame 回報** |
| `/tmp/wemonitor.log` 不存在 | 該機型無此檔 | 記下 → 改走 MQTT 路線（階段 5–6） |

**還原：** 不需要（全程唯讀）。
**記錄：** 存 `frames.txt`、解碼結果、`topic serial` 進 P0 記錄夾。
**證據完整性（新增）**：對 `frames.txt` 與解碼輸出做一次雜湊，方便日後比對：
```sh
sha256sum ~/hp-p0-20261014/frames.txt | tee -a ~/hp-p0-20261014/evidence.sha256
```

---

## 階段 4｜讀 MQTT 設定（唯讀，⚠️ 憑證敏感）

| 欄位 | 內容 |
|---|---|
| **目的** | 取出電池連 broker 用的帳密與 broker 位址（供階段 5 設定本地 broker；位址也會用來做階段 6 的**外科式**規則）。 |
| **改動** | ❌ 無 |
| **預估** | 5 分 |

**指令（SSH 內）：**

```sh
uci show we2 | grep mqtt
```

**預期輸出：** 類似

```
we2.mqtt.user='...'
we2.mqtt.pwd='...'
we2.mqtt.host='...'      # 寫死的位址（改不了）
we2.mqtt.port='1884'
```

> 🔴 **憑證零知識紅線**：`we2.mqtt.user` / `we2.mqtt.pwd` **只准**存在 Agent 主機的本機設定檔（權限 600）。
> **永不上傳雲端、永不貼進對話、決不進 git**（見 §2.2）。

**記錄（謹慎）：** 只在本機臨時筆記留 `topic serial` 與 broker **位址**；帳密寫進 Agent 的本機設定檔。
**額外好處：** 記下 `we2.mqtt.host` 的**位址**，階段 6 可以用它把規則縮到最小範圍。

**失敗處理：**

| 症狀 | 原因 | 處理 |
|---|---|---|
| 沒有 `we2` 節點 | 韌體設定命名不同 | 貼 `uci show | grep -i mqtt` 的結果回報（**遮蔽帳密**） |
| 顯示空白 | 設定在別處 | 從 `/tmp/wemonitor.log` 反推（階段 3.4） |
| 沒有 `host` 欄位 | broker 位址寫在別的地方 | 記下，階段 6 只能用「不指定目的地」的規則（較不外科） |

**還原：** 不需要。

---

## ✅ 建議收工點：P0-A 結束

做完階段 0–4，你已經有：機型／flash／opkg 數據、真實遙測解碼、topic serial。
**建議先停在這裡 1–3 天**，讓擁有者看數字對不對，再決定要不要做 P0-B。

**分支決策（依階段 2 結果）：**

| 階段 2 觀察 | 結論 | 下一步 |
|---|---|---|
| flash 剩餘 ≥ 3 MB、opkg 可用、RAM 夠 | 可考慮形態 A（Agent 直裝 gateway） | 見 `AGENT-GATEWAY-PLAN.md` |
| flash 剩餘 < 1 MB、或 `/tmp` noexec、或 opkg 不可用 | **走形態 B（家端獨立主機）** | 階段 5 的 `<agent-host>` 用一台常開主機 |
| `wemonitor.log` 不存在 | 只能靠 MQTT 取數 | 必須做 P0-B 才能「看到數據」 |

---

## 階段 5｜起本地 broker（在 `<agent-host>`，完全不碰電池）

| 欄位 | 內容 |
|---|---|
| **目的** | 在**你自己可控的機器**上先準備好一個能接受電池連入的 broker（明文、port 1885）+ 兩種登入 + ACL。 |
| **改動** | 只改 `<agent-host>`；**電池完全沒動** |
| **預估** | 30–60 分 |

**要做的事（給工程師；擁有者只需知道「這步還沒碰電池」）：**

1. 在 `<agent-host>` 安裝並啟動 mosquitto，監聽 `1885`（明文，**僅限區網**）。
   > 安裝動作由 **維護 agent** 執行（本專案不得自行安裝軟體）。
2. 建立**兩種登入**：
   - **電池登入**：帳密 = 階段 4 取到的 `we2.mqtt.user/pwd`；
     ACL 只允許 `Enertek/<topic-serial>/#`。
   - **客戶端登入**：帳號 = `topic-serial`，密碼自訂（新設）；
     ACL `pattern readwrite Enertek/%u/#`。
3. 確認 broker log 能正常啟動，並出現 provisioned 兩種 login 的訊息。

**最小設定參考（mosquitto 風格）：**

```conf
# /etc/mosquitto/conf.d/respark-p0.conf（僅 P0 測試用）
listener 1885 0.0.0.0
allow_anonymous false
password_file /etc/mosquitto/respark.passwd
acl_file      /etc/mosquitto/respark.acl
persistence false
log_dest stderr
```

```conf
# respark.acl
user <battery-username>
topic readwrite Enertek/<topic-serial>/#      # 電池只能碰自己的主題
user <topic-serial>
topic readwrite Enertek/<topic-serial>/#      # 客戶端同理
pattern readwrite Enertek/%u/#
```

**預期輸出：** broker 啟動成功；log 出現 provisioned 兩種 login 的訊息。
**驗證（新增，不動電池）**：在 `<agent-host>` 自己用 `mosquitto_pub`／`mosquitto_sub` 對
`Enertek/<topic-serial>/test` 做一次收發（需要 維護 agent 裝 `mosquitto-clients`）。
**若無法安裝工具**：跳過此驗證，直接靠階段 6 的 broker log 判斷。

**失敗處理：**

| 症狀 | 原因 | 處理 |
|---|---|---|
| 1885 被占用 | 別的服務在用 | 換埠（例如 1886），**後續階段 6 的指令同步改** |
| 起不來 | 設定語法錯 | 看 log；先確保「不影響任何既有服務」 |
| ACL 語法被拒 | mosquitto 版本差異 | 先用最小設定（只留 listener）確認能起，再逐步加 |

**還原：** 停掉 `<agent-host>` 上的測試 broker 即可（**電池未受影響**）。

> ⚠️ **絕對不要把 1885 開到公網。** 電池的連線是**明文**，只能在信任的區網使用。

---

## 階段 6｜接管電池（可逆）⚠️ **本階段會改設定**

| 欄位 | 內容 |
|---|---|
| **目的** | 用**一條可逆的** iptables 規則，把電池寫死的 `:1884` 流量導到我們的 broker，並確認電池連上。 |
| **改動** | ✅ gateway 新增 1 條 DNAT 規則 + 寫入開機持久化；**不動 firmware** |
| **前提** | 階段 5 **必須先完成**（broker 與電池登入都備妥），否則電池會被拒連 |
| **需同意** | ✅ 此步**必須**擁有者再次口頭確認 |
| **預估** | 15 分 + 等 2–5 分 |

### 6.0 執行前檢查（新增）

```sh
# 確認目前沒有殘留的同類規則（應為空）
iptables -t nat -S OUTPUT | grep 1884 || echo "no-existing-rule"

# 確認 nat 表可用（應印出規則或空清單，不應報錯）
iptables -t nat -L -n | head -5
```

- 若**已經有** 1884 的規則 → **停手**，先問清楚來源（可能是之前實驗留下的），並先做階段 7。

### 6.1 執行前備份（可還原的關鍵）

```sh
cp -a /etc/firewall.user /tmp/firewall.user.bak 2>/dev/null || true
cat /etc/firewall.user ; echo "---end---"
```

把輸出**複製回你的電腦**存成 `firewall.user.bak`（離線保存），並雜湊存證：

```sh
sha256sum /tmp/firewall.user.bak
```

> ⚠️ **不確定點【待驗證】**：OpenWrt 19.07 預設 `/etc/firewall.user` 由 `/etc/config/firewall`
> 的 `config include` 載入。本機型**是否仍保留這個 include** 未經實測。
> 若被移除，規則不會在開機後生效 → 症狀是「reboot 後電池連回原廠」。
> 驗證方式：階段 6.4 之後**再 reboot 一次**，確認規則還在（這會多花一次重開機時間）。

### 6.2 新增接管規則（**外科式**，本版改進）

先把 `<agent-host-ip>`、`<broker-addr>` 換成實際值（`<broker-addr>` = 階段 4 讀到的 `we2.mqtt.host`）。

```sh
# 6.2a 立即生效：只針對「原本要去的 broker 位址」做導向（最小影響面）
iptables -t nat -A OUTPUT -p tcp -d <broker-addr> --dport 1884 -j DNAT --to-destination <agent-host-ip>:1885

# 6.2b 若階段 4 沒讀到 host，退而用不指定目的地（影響面較大，但仍可逆）
# iptables -t nat -A OUTPUT -p tcp --dport 1884 -j DNAT --to-destination <agent-host-ip>:1885

# 6.3 開機後仍生效（冪等，可重複執行）
grep -q 'dport 1884 -j DNAT' /etc/firewall.user || \
  echo "iptables -t nat -A OUTPUT -p tcp -d <broker-addr> --dport 1884 -j DNAT --to-destination <agent-host-ip>:1885" >> /etc/firewall.user

# 6.4 確認規則在（兩處都要有）
iptables -t nat -S OUTPUT | grep 1884
grep 1884 /etc/firewall.user

# 6.5 讓電池乾淨重連
reboot
```

> **為什麼要 reboot？**【已證實，社群實務】規則只影響**新**連線，而這版韌體單獨重啟電池軟體
> 可能留下舊連線；reboot 才能確保一條乾淨的導向連線。SSH 會斷線，這是預期的。

### 6.6 驗證（等約 2 分鐘）

在 `<agent-host>` 的 broker log 找一行類似：

```
New client connected from <battery-ip>:... as <battery-username>
```

這代表**電池已連到我們的 broker**。

**再加一層驗證（新增）**：用 `mosquitto_sub` 訂 `Enertek/<topic-serial>/#`，看有沒有**持續**的遙測進來
（不是只有一次）。連續觀察至少 3 分鐘。

### 6.7 失敗處理

| 症狀 | 原因 | 處理 |
|---|---|---|
| 5 分鐘內沒看到連線 | 規則不在／IP 錯／`-d` 位址寫錯 | SSH 回去 `iptables -t nat -S OUTPUT \| grep 1884` 確認 |
| log 顯示 `not authorised` / bad user | 階段 5 的電池帳密不吻合 | **修 broker 設定並重啟 broker（不需再碰電池）** |
| 電池連上又斷（循環） | broker 設定／ACL／IP 衝突 | 看 broker log；**必要時先做階段 7** 再排查 |
| 電池整個失聯超 10 分鐘 | 規則指向不存在或不可達的位址 | **立刻做階段 7** |
| 原廠 portal 同時還看得到電池 | 可能有兩條連線或規則未生效 | 記下並回報（社群說法：電池只能連一個 broker） |
| 家中的 gateway 管理頁（`http://<battery-ip>/`）打不開 | 規則影響到其他流量 | 立刻做階段 7 |

**還原：** 見階段 7。

---

## 階段 7｜一鍵還原回 Enertek

| 欄位 | 內容 |
|---|---|
| **目的** | 刪掉接管規則、恢復原廠連線，讓原廠 portal／App 能再次看到電池。 |
| **改動** | ✅ 移除階段 6 的規則（回到原狀） |
| **預估** | 10 分 + 等 5–15 分 |

### 7.1 最小還原（推薦，先做這個）

```sh
sed -i '/--dport 1884 -j DNAT/d' /etc/firewall.user
iptables -t nat -D OUTPUT -p tcp --dport 1884 -j DNAT --to-destination <agent-host-ip>:1885 2>/dev/null || true
reboot
```

> 新增的第二行是**立即生效的移除**（不必等重開機）。若規則當初有加 `-d <broker-addr>`，
> 這裡的刪除指令要**完全對應**（`-d <broker-addr>` 也要帶）。
> **若不確定**：直接 `reboot` 也可以 —— 因為 `/etc/firewall.user` 已被清乾淨。

### 7.2 整檔還原（選用，更保險）

```sh
cp -a /tmp/firewall.user.bak /etc/firewall.user
reboot
```

### 7.3 出廠級還原（最後手段）

若 7.1／7.2 都無效（規則還在、或 gateway 行為異常）：
在 Web 介面（`http://<battery-ip>/`，`homepower` / `123456`）找 **Restore / Factory reset** 之類的選項，
或改用**救援 AP**：連上電池自帶熱點 → `http://10.9.8.1`（密碼 = 10 位數字網路名）。

> ⚠️ **出廠重置前先問擁有者與 維護 agent。** 這會清掉 Wi-Fi 設定，需要重新配網。

### 7.4 驗證還原成功

- 用原廠 portal 或 App 確認能再次看到該電池，數字與階段 0 的基準截圖對得上。
- 在 `<agent-host>` 的 broker log 應該**不再**有電池連線。

**失敗處理：** 若還原後 portal 一直沒回來 → **不再嘗試任何修補**，立即回報擁有者與 維護 agent。

---

## 11. P0 紀錄表（請填寫並交回）

**基本**

| 項目 | 結果 | 備註 |
|---|---|---|
| 日期／執行者 | | |
| 機身貼紙型號 | | HP6 / HP-6M / HP-6S？ |
| SSH 可登入 | ☐ 是 ☐ 否 | |
| 密碼是否仍為 `123456` | ☐ 是 ☐ 否 | |

**硬體（階段 2）**

| 項目 | 結果 | 備註 |
|---|---|---|
| `uname -a` 架構 | | 應為 mipsel / mips_24kc |
| OpenWrt 版本 | | 應為 19.07.x |
| **flash 剩餘空間** | | `df -h` 的 overlay Available |
| **RAM available** | | `free -m` 或 `/proc/meminfo` |
| `/tmp` 可執行檔 | ☐ 可 ☐ 不可 | 影響靜態檔策略 |
| `/tmp` 是 tmpfs | ☐ 是 ☐ 否 | |
| opkg 可用 | ☐ 可 ☐ 不可 | 版本：____ |
| 有 USB 埠／`/dev/sd*` | ☐ 有 ☐ 無 | 外部儲存可能性 |

**數據（階段 3–4）**

| 項目 | 結果 | 備註 |
|---|---|---|
| `wemonitor.log` 存在 | ☐ 有 ☐ 無 | |
| frame 數／成功解碼數 | | |
| SoC = ____ % | ☐ 與 portal 相符 | |
| 電壓 = ____ V ／ 充電 ____ W ／ 放電 ____ W ／ 太陽能 ____ W | | |
| 裝置時鐘與實際差 | | DST 差 1 小時為正常 |
| topic serial | | 10 位數字 |
| 讀到 `we2.mqtt.host` | ☐ 有 ☐ 無 | 帳密**不記錄** |
| 哪些欄位是 `candidate`（未確認） | | |

**接管與還原（階段 5–7，若執行）**

| 項目 | 結果 | 備註 |
|---|---|---|
| 本地 broker 啟動成功 | ☐ 是 ☐ 否 | 埠：____ |
| 電池連上本地 broker | ☐ 是 ☐ 否 | 等多久：____ |
| 連續遙測 ≥ 3 分鐘 | ☐ 是 ☐ 否 | |
| 規則在開機後仍存在 | ☐ 是 ☐ 否 | 需再 reboot 一次驗證 |
| **一鍵還原成功** | ☐ 是 ☐ 否 | 原廠 portal 是否恢復：☐ 是 ☐ 否 |
| 其他異常 | | |

**證據清單（打勾）**

- [ ] `frames.txt`（+ sha256）
- [ ] 解碼輸出
- [ ] `firewall.user` 備份（+ sha256）
- [ ] 階段 0 的原廠 portal 基準截圖
- [ ] broker log 片段（**已遮蔽帳密**）

---

## 12. 常見坑（社群已遇過）

| 現象 | 說明 |
|---|---|
| `ssh: no matching host key type found` | 加 `-o HostKeyAlgorithms=+ssh-rsa`（必要時加 `PubkeyAcceptedAlgorithms=+ssh-rsa`） |
| 密碼打不進去 | 密碼輸入時畫面不會顯示，正常；`123456` |
| 電池只在區網可見 | **不能**用 guest Wi-Fi；要與 Agent 同網段 |
| 接管後原廠 App／portal 看不到電池 | **正常**：電池一次只能連一個 broker |
| 資料突然變怪值 | 多半是 gateway 重啟期間的壞 frame，CRC 會擋掉 |
| 想遠端存取 | 用 VPN（Tailscale），**絕不**把明文埠開到公網 |
| 電池自己掉線又回來 | 社群觀察：gateway 偶爾會短暫掉 Wi-Fi。短暫掉線不是故障 |

---

## 13. 失敗即中止（Abort criteria，新增）

**出現以下任何一項，立刻停止後續步驟並執行階段 7：**

1. 電池失聯超過 **10 分鐘**。
2. `http://<battery-ip>/` 的管理頁打不開。
3. 電池出現**異音、異味、發熱、冒煙、跳電**（**人身安全優先：先斷電、找人、再談專案**）。
4. 家中其他設備（尤其逆變器、太陽能）出現異常。
5. 你看到任何**不認識的錯誤訊息**，且 30 秒內想不出原因。
6. 擁有者說「停」。

**中止後的動作順序：** 階段 7 還原 → 截圖／存 log → 回報擁有者與 維護 agent → **不要當場繼續實驗**。

---

## 14. 卡住了怎麼辦

| 你遇到的 | 你該做的 |
|---|---|
| SSH 連不上 | 確認在區網、Tailscale 有通、密碼正確（**不要掃埠**） |
| 解碼全是 CRC mismatch | 多抓一些 frame；gateway 重啟期資料會壞 |
| 電池失聯超過 10 分鐘 | **立刻做階段 7 還原**，然後回報 |
| broker 一直沒看到連線 | 先確認階段 5 的 broker 有啟動、防火牆沒擋、`-d` 位址正確 |
| 出現任何沒見過的錯誤 | **停機、截圖、回報擁有者與 維護 agent**，不要自己亂試 |

> 🟢 **最重要的一條**：任何時刻覺得「不對勁」，就做階段 7 還原。**還原永遠是安全的。**

---

## 15. 與後續階段的接點

- **P0-A 通過** → 可直接進 **P1 的唯讀部分**：悉尼 VPS 起 `api` / `hub` / `web`（**走 Tailscale、不開公網**），
  用 SSH log 來源先看即時數據（見 `ARCHITECTURE.md`）。
- **P0-B 通過** → P1 加上控制路徑（預設關閉）。
- **若 flash 不足 / `/tmp` 不可執行 / opkg 不可用** → 依 `AGENT-GATEWAY-PLAN.md` 的決策樹退回**形態 B**。
- **若 `wemonitor.log` 不存在** → 必須完成 P0-B 才能有數據。

---

## 16. 版本、出處與授權

- 遙測解碼規則、register map、broker 接管／還原步驟來自 **MIT 授權**社群專案：
  `github.com/seanlewis/openhomepower-hass`、`github.com/seanlewis/openhomepower-broker`
  （見 `../reference/NOTICE.md`）。本計畫沿用其指令順序並改寫為**可回滾清單**，**未重新逆向**。
- **本專案不得修改 `reference/` 內任何檔案**；本文件的所有引用都是複製後使用。

**版本歷史**

| 版本 | 日期 | 作者 | 變更 |
|---|---|---|---|
| v0.1 | 2026-10-14 | 維護 agent | 初稿 |
| v0.2 | 2026-10-14 | （草稿內標示 Lenna 審閱，**但 `PROJECT-MEMORY.md` 無對應日誌，來源待釐清**） | 加入成功標準頁、卡住速查、SSH 參數 |
| **v0.3** | **2026-10-14** | **Lenna** | **實質審閱補強（見下）；加入誠實標記規則與「尚未實測」聲明** |

**v0.3 變更（Lenna 審閱，本輪）**

1. **新增 §0.3「A 與 B 是兩個獨立里程碑」**：釐清「唯讀勘查就能看到數據」，建議 P0-A 後先收工觀察。
   （依據：`reference/openhomepower-hass-README.md` 明確指出 SSH 來源不需 broker。）
2. **新增階段 0「乾跑演練」**：先演練還原、先取原廠 portal 基準截圖 —— 沒有基準就無法證明還原成功。
3. **新增 §13「失敗即中止」清單**（含人身安全優先條款）。
4. **修正階段 3 的 Python 解碼範例**：v0.2 的 `import_module("openhomepower-hass-protocol")`
   因檔名含連字號**必然失敗**；改為「複製成 `protocol.py` 再 import」，並補上 `decode_ascii`。
5. **階段 6 改為外科式規則**：加上 `-d <broker-addr>`，把影響面縮到最小；並新增 6.0 前置檢查
   （避免與殘留規則打架）與 7.1 的立即移除指令。
6. **新增「開機持久化未驗證」的明確警告**：`/etc/firewall.user` 是否被 `/etc/config/firewall` include 需實測。
7. **新增 §1 Pre-flight 檢查表**、§2.2 **憑證處理規則**（可執行、可檢查）、§11 紀錄表擴充
   （flash／RAM／USB／confidence／證據雜湊）。
8. **新增階段 5 最小設定範例**與「不動電池的自我驗證」方法。
9. **全篇標註 `【已證實】` / `【推測】` / `【待驗證】`**，並區分「社群已證實」與「本專案尚未實測」。
10. **新增 §15 分支決策**（依階段 2 量測結果決定形態 A 或 B）。

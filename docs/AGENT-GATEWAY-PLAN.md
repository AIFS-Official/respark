# Agent 直裝電池 OpenWrt Gateway — 可行性方案（AGENT-GATEWAY-PLAN.md）

> 專案：ReSpark ｜ 文件版本：**v0.1** ｜ 日期：2026-10-14 ｜ 作者：Lenna（專案負責人）
> 對應 `DESIGN.md` §3.2 形態 A、`PROJECT-MEMORY.md` §6.4、`P0-TEST-PLAN.md` 階段 2
> 標記規則：`【已證實】`＝有實測／有可查證來源；`【推測】`＝合理但未驗證；`【待驗證】`＝必須實測。

---

## 0. 一句話結論

> **【已證實】以 opkg `stunnel` 為主線在技術上可行，但真正的成本不是 stunnel 自己（73 KiB），
> 而是它硬依賴的 `libopenssl1.1`（962 KiB）。**
> 因此本方案成敗的關鍵，是 P0 階段 2 的一條指令：**gateway 上是否已經有 OpenSSL。**
>
> - **已經有** → 邊際成本約 **187 KiB**，形態 A 幾乎確定可行。
> - **沒有** → 需要約 **1.12 MiB** 的 overlay 空間；以 16 MB flash 機種常見只剩 1–3 MB 的實況，
>   **可能剛好塞不下**，需視 `df -h` 實測決定。
> - **塞不下** → 退路依序為：**① mbedTLS 系方案（小 3 倍，但沒有現成的 stunnel 等價物）**、
>   **② 靜態 mipsel 執行檔放 `/tmp`（RAM）**、**③ 形態 B（家端獨立主機）**。

> ⚠️ **本方案尚未實測。** 本文的套件大小來自 **OpenWrt 官方 19.07.7 feed 的 `Packages` 索引檔實測抓取**
> （見 §9 出處），**不是**來自目標 gateway 的量測。所有「gateway 上如何」的敘述都標為
> 【待驗證】，並在 §8 集中列出。**不要把本文件當成已驗證的事實。**

---

## 1. 目標硬體：`weclouds wegw7628`

| 項目 | 值 | 來源 |
|---|---|---|
| 型號 | `weclouds wegw7628` | 【已證實】`PROJECT-MEMORY.md` §3 |
| SoC | MediaTek **MT7628** | 【已證實】同上 |
| 架構 | **`mipsel_24kc`** — MIPS32r2、**小端（little-endian）**、**soft-float（無 FPU）** | 【已證實】MT7628 為 MIPS 24KEc 核心；OpenWrt 對應套件架構字串為 `mipsel_24kc` |
| 時脈 | 580 MHz | 【已證實】MT7628AN 規格（社群／廠商資料一致） |
| 韌體 | OpenWrt **19.07**（kernel **4.14**，target `ramips/mt76x8`） | 【已證實】`PROJECT-MEMORY.md` §3 |
| C library | **musl** | 【已證實】OpenWrt 19.07 全線 musl |
| Flash | **通常 16 MB**（squashfs + jffs2 overlay） | 【已證實】`PROJECT-MEMORY.md` §3 |
| RAM | MT7628 常見 **64 MB 或 128 MB** DDR2 | 【推測】廠商板級設計差異大；**gateway 實際值【待驗證】** |

### 1.1 MT7628 / MIPS 的六個坑（寫程式與挑套件時必須記住）

| # | 坑 | 後果 | 對策 |
|---|---|---|---|
| **M1** | **soft-float**（沒有 FPU） | 用硬浮點編譯的二進位檔會 **SIGILL 直接掛掉**。社群有真實前例：Tailscale 的 MIPS build 曾因「未用 soft-float 編譯」而在 OpenWrt 路由器上完全跑不起來。 | 一律使用 OpenWrt **官方 feed 的套件**（必然是 soft-float）；自編時必須用官方 SDK 的 `mipsel_24kc` toolchain，**不要**用發行版的 `mipsel-linux-gnu-gcc`（那是硬浮點） |
| **M2** | **little-endian** | 誤用 `mips`（big-endian）的執行檔會立刻報 `Exec format error` | 認明 **`mipsel`**（結尾的 `el` = little-endian） |
| **M3** | **kernel module ABI 綁定** | `kmod-*` 套件依賴 `kernel (=<精確版本>-<build hash>)`。實測 19.07.7 的 `kmod-ipt-nat` 依賴 `kernel (=4.14.221-1-d92769dc5268e102503ae83fe968a56c)`。**廠商自製韌體的 kernel build hash 幾乎不可能相同** → `opkg install` 會直接以依賴錯誤失敗 | **優先用純 user-space 套件**（stunnel、mosquitto-nossl 都不依賴 kernel）；**避免任何 `kmod-*` 方案**（WireGuard、TUN、Tailscale） |
| **M4** | **flash 是 squashfs（唯讀）+ overlay（可寫）** | 寫 `/etc` 會落到 overlay，**消耗 flash 且磨損** | 常變的東西（log、暫存）放 `/tmp`（RAM）；只有「必須開機後還在」的才寫 overlay |
| **M5** | **CPU 慢（580 MHz 單核）** | TLS 握手在 MIPS 上偏慢；RSA-2048 握手可能數百毫秒 | 憑證用 **ECDSA P-256**（比 RSA 快得多、金鑰也小）；連線保持長連線、避免頻繁重握手 |
| **M6** | **無 RTC，開機時間可能未同步** | **TLS 憑證驗證會因時鐘錯誤而失敗**（`certificate is not yet valid`）。這是最容易被忽略、也最難 debug 的坑。 | 開機流程中**先等 NTP 同步再啟動 stunnel**（見 §5.3）；憑證有效期給足餘裕 |

> **M3 是本方案最重要的結論之一**：它把「用 WireGuard／Tailscale 解決加密」這條看似便宜的捷徑
> **在大多數情況下直接封死**（見 §6.3）。

---

## 2. 為什麼需要在 gateway 上做 TLS（問題回顧）

【已證實】電池的 MQTT 客戶端：

1. **明文**（不支援 TLS）。
2. **broker 位址寫死於韌體**（改不了）。
3. **用 `we2.mqtt.user` / `we2.mqtt.pwd` 做登入**。

如果讓電池直接連公網 broker → **用戶憑證在公網裸奔**，違反紅線 2（憑證零知識）。
因此必須在**家端**終止這條明文連線，再以加密通道外送。

**家端需要三件事**（缺一不可）：

| # | 需要什麼 | 為什麼 |
|---|---|---|
| 1 | **本地 MQTT broker** | 讓電池的 MQTT session **在家內終止** → `we2.mqtt.*` 永遠不離開家。**不能**用 stunnel 直接把 1884 隧道到雲端（那會把電池帳密送到 hub，違反零知識） |
| 2 | **TLS 外送通道** | 家外加密 |
| 3 | **兩者之間的橋接 + topic 重映射** | 把 `Enertek/<serial>/#` 換成 `hp/v1/agent/<device_id>/#`（紅線 P7：`Enertek/…` 不離開家） |

> **設計上的關鍵一步**：stunnel 在 gateway 上以 **client 模式**運作，
> `accept = 127.0.0.1:8883`（本地明文端）、`connect = <hub>:8883`（遠端 mTLS）。
> 這樣**本地 broker 的 bridge 只需要連 127.0.0.1:8883 的明文**，
> 於是我們**不需要 mosquitto 的 SSL 版本**（省下 `libmosquitto-ssl` 與 `libwebsockets-openssl`）。
> **stunnel 就是「幫不支援 TLS 的程式加上 TLS」的那一層** —— 這正是它存在的目的。

---

## 3. 主線方案：opkg `stunnel`

### 3.1 元件與實測大小

**以下數字【已證實】—— 2026-10-14 直接抓取 `downloads.openwrt.org/releases/19.07.7/packages/mipsel_24kc/` 的 `Packages` 索引檔所得，非估算。**

| 套件 | 版本 | **安裝後大小** | `.ipk` 大小 | 依賴 |
|---|---|---|---|---|
| `stunnel` | 5.55-2 | **75,102 B**（73.3 KiB） | 76,070 B | `libc, libopenssl1.1, zlib, libpthread` |
| `libopenssl1.1` | 1.1.1w-1 | **984,849 B**（961.8 KiB） | 975,907 B | `libc` |
| `zlib` | 1.2.11-4 | 37,827 B（36.9 KiB） | 38,604 B | `libc` |
| `libpthread` | — | 125 B | 879 B | `libgcc1` |
| `mosquitto-nossl`（本地 broker） | 1.6.15-1 | **78,553 B**（76.7 KiB） | 79,613 B | `libc, librt` |
| `libmosquitto-nossl`（若要 CLI 工具） | 1.6.15-1 | 27,472 B | 28,464 B | `libc, libpthread, librt, libcares` |
| `libcares` | 1.15.0-5 | 27,331 B | 28,160 B | `libc` |
| `mosquitto-client-nossl`（除錯用） | 1.6.15-1 | 18,898 B | 19,649 B | `libc, librt, libcares, libmosquitto-nossl` |

### 3.2 兩種成本情境（本方案的核心）

| 情境 | 需要新裝什麼 | overlay 成本 | 可行性 |
|---|---|---|---|
| **A：gateway 已有 OpenSSL** | `stunnel` + `mosquitto-nossl`（`zlib` 若無） | **75,102 + 78,553 ≈ 153,655 B（150 KiB）**；若 `zlib` 也要裝則 ≈ **191,482 B（187 KiB）** | ✅ 幾乎確定可行 |
| **B：gateway 沒有 OpenSSL** | 上述 **＋ `libopenssl1.1` 984,849 B** | **≈ 1,176,331 B（1.12 MiB）** | ⚠️ 取決於 `df -h`；16 MB flash 常見剩 1–3 MB，**可能剛好塞不下** |

> **【待驗證】gateway 上是否已有 OpenSSL？**
> OpenWrt 19.07 多數機種的預設 Wi-Fi 套件是 `wpad-basic`（**mbedTLS 版**，不含 OpenSSL），
> 因此**預設很可能是「沒有」** → 落在情境 B。
> 但本 gateway 是廠商自製韌體，可能因其他用途（例如 https 客戶端、`libustream-openssl`）而**已經裝了**。
> **這是 P0 階段 2 最該量的一件事**（指令見 §4.1 步驟 1）。

### 3.3 如果落在情境 B，先確認「1.12 MiB 到底夠不夠」

**不要猜，直接量。** 需要同時滿足：

```
(overlay 剩餘空間)  ≥  1.12 MiB + 安全餘裕 256 KiB  ≈  1.4 MiB
```

若 `df -h` 顯示 `/overlay`（或 `/`）Available **≥ 1.5 MiB** → 可以試。
若 **< 1.5 MiB** → 先做 §4.3 的「清理再評估」，或直接走 §6 的退路。

> ⚠️ **絕對不要在空間不足時硬裝。** opkg 寫到一半空間用盡，最壞情況是 overlay 損毀、
> gateway 需要 TFTP 救援 —— 那會讓用戶的電池完全失去管理介面。

### 3.4 `stunnel` 在 OpenWrt 上的既有資產

【待驗證】OpenWrt 的 `stunnel` 套件通常附帶：
- `/etc/init.d/stunnel`（procd 服務腳本）
- `/etc/config/stunnel`（UCI 設定）

若如此，**開機自啟與服務管理幾乎是免費的**（見 §5）。
若沒有，則用 §5.1 的自建 procd 腳本。

---

## 4. 施工流程（對應 `P0-TEST-PLAN.md` 階段 2）

> 🔴 **本節所有指令都必須在擁有者放行後才能執行。** 現在**不得**對 `192.168.1.5` 做任何操作。

### 4.1 步驟 1：先量「有沒有 OpenSSL」與「剩多少空間」（唯讀）

```sh
# ① 這臺的架構與韌體（確認是 mipsel_24kc / 19.07 / musl）
uname -a
cat /etc/openwrt_release
cat /proc/cpuinfo | head -12

# ② 關鍵：已經有哪些 TLS 相關套件？（決定情境 A 或 B）
opkg list-installed | grep -iE 'openssl|mbedtls|wolfssl|wpad|hostapd|libustream|libcares|zlib|mosquitto|stunnel'

# ③ 空間與 RAM
df -h
df -k
free -m 2>/dev/null || head -5 /proc/meminfo
cat /proc/mtd

# ④ 現有 feed 指向哪裡（19.07 已 EOL，要確認還能不能抓）
cat /etc/opkg/distfeeds.conf 2>/dev/null || cat /etc/opkg.conf

# ⑤ 時鐘（M6：TLS 驗證的前提）
date
ps w | grep -iE 'ntp|sysntpd' | grep -v grep
uci show system | grep -iE 'ntp|timezone'

# ⑥ /tmp 能不能執行檔（影響退路 ②）
touch /tmp/hp_probe && chmod +x /tmp/hp_probe && /tmp/hp_probe ; echo "exec-exit=$?"
rm -f /tmp/hp_probe
```

**判讀**：

| 觀察 | 結論 |
|---|---|
| `grep` 輸出**有** `libopenssl1.1` | → **情境 A**，成本 150–187 KiB，直接走 §4.2 |
| **沒有** `libopenssl1.1`，但有 `libmbedtls12` | → **情境 B**，但 §6.1 的 mbedTLS 路線值得一併評估 |
| `df -h` overlay Available ≥ 1.5 MiB | → 情境 B 可行 |
| `df -h` overlay Available < 1.5 MiB | → 走 §4.3 或 §6 |
| feed 指向 `downloads.openwrt.org/releases/19.07.x` | ✅ 【已證實】該路徑**現在仍可存取**（HTTP 200，見 §9） |
| feed 指向廠商自己的伺服器 | ⚠️ 可能已死 → 需改 `distfeeds.conf`（**會寫 flash**，且要備份） |

### 4.2 步驟 2：安裝（會寫 flash，屬「有改動」步驟）

```sh
# 先備份 feed 設定（萬一要還原）
cp -a /etc/opkg/distfeeds.conf /tmp/distfeeds.conf.bak 2>/dev/null || true
cat /etc/opkg/distfeeds.conf 2>/dev/null || cat /etc/opkg.conf
# → 把輸出複製回電腦保存

# 更新索引（會寫 flash；19.07 feed 已驗證可達）
opkg update

# 確認候選版本與大小（先看不裝）
opkg info stunnel
opkg info mosquitto-nossl

# 安裝（--noaction 先乾跑一次，看 opkg 自己算的空間需求）
opkg install --noaction stunnel mosquitto-nossl
#   確認沒有 "verify_pkg_installable: Only have X available ... needs Y" 之類的錯誤

# 真的裝
opkg install stunnel mosquitto-nossl

# 驗證
opkg list-installed | grep -E 'stunnel|mosquitto|openssl'
stunnel -version 2>&1 | head -5
which mosquitto
```

> **`opkg install --noaction` 是這一步最重要的安全閥。** 它讓 opkg 自己算出空間需求，
> **在真的寫入之前**就告訴你夠不夠。**永遠先乾跑。**

**失敗處理：**

| 症狀 | 原因 | 處理 |
|---|---|---|
| `Only have X available on filesystem /overlay, pkg Y needs Z` | 空間不足（情境 B） | **停手** → 走 §6 退路。**不要**嘗試刪系統檔案硬塞 |
| `opkg update` 全部 404 | feed 已下線 | 改 feed 為 `archive.openwrt.org`（【已證實】19.07.10 的 base／packages／target 三條 feed 皆 HTTP 200） |
| `Cannot satisfy the following dependencies` 提到 `kernel` | 你試裝了 `kmod-*` | **正常**（M3）。本方案不需要任何 kmod，改回 user-space 套件 |
| `stunnel: not found`（安裝後） | 路徑不在 `PATH` | 用 `/usr/sbin/stunnel` 或 `find / -name 'stunnel' 2>/dev/null` |
| 下載到一半斷線 | 網路不穩 | `opkg install` 可重跑；opkg 有 checksum 驗證，重跑安全 |

### 4.3 步驟 3（選用）：清理再評估

**只有在情境 B 且空間差一點點時才做。** 只考慮**明確安全**的項目：

| 可回收的 | 大小 | 風險 | 備註 |
|---|---|---|---|
| `opkg` 下載快取的 `.ipk`（`/tmp/opkg-lists`） | 視情況 | 無 | `/tmp` 是 RAM，重開機即清 |
| `luci-app-*` 不用的頁面 | 每個數十 KiB | 低 | **會影響用戶的 Web 介面** → 需擁有者同意 |
| `opkg` 本身（若確定不再裝東西） | 57,600 B | **中** | **不可逆**（沒 opkg 就無法再裝套件）→ **不建議** |
| `libustream-*`（若沒在用 https 下載） | 3,845 B | 低 | 收益極小，不值得 |
| IPv6 相關（`ip6tables` 等） | 小 | 中 | 收益小、風險中，不值得 |

> **誠實的結論：在 16 MB flash 上「清理」通常擠不出 1 MB。**
> 如果情境 B 且空間不足，**不要浪費時間清理**，直接走 §6 的退路。
> 清理只適合「差 100–300 KiB」的邊緣情況。

---

## 5. 設定與開機自動啟動

### 5.1 stunnel 設定（client 模式，mTLS）

```ini
# /etc/stunnel/respark.conf
foreground = no
debug = 4
output = /tmp/respark-stunnel.log        # 寫 RAM，不磨 flash

[respark-up]
client = yes
accept  = 127.0.0.1:8883                  # 本地明文端（broker 的 bridge 連這裡）
connect = <hub-host>:8883                 # 遠端（P0/P1 為 VPS 的 tailnet 位址）

; ---- 我們的憑證身分（Agent 出示）----
cert = /etc/respark/agent.crt
key  = /etc/respark/agent.key

; ---- 驗證 hub（伺服器）----
verifyChain = yes                          # 驗證鏈到我們的 CA
CAfile      = /etc/respark/ca.crt         # 只放我們自己的 CA（不必裝 ca-bundle，省 115 KiB）
checkHost   = <hub-host>                   # 驗證伺服器身分（不可省略！）

; ---- 只允許現代 TLS ----
sslVersionMin = TLSv1.2
```

> **`checkHost` 不可省略。** stunnel 官方文件明確指出：
> 「只設 `sni` 而沒有 `verifyChain` 與 `checkHost` 的設定，仍然可以被冒充。」
> **`sni` 只影響伺服器選哪張憑證，本身不提供任何認證。**

**憑證放哪：**

| 檔案 | 權限 | 說明 |
|---|---|---|
| `/etc/respark/agent.crt` | 600 | Agent 憑證（CN = `device_id`） |
| `/etc/respark/agent.key` | **600** | Agent 私鑰 |
| `/etc/respark/ca.crt` | 600 | 我們的 CA 憑證（僅供驗證 hub） |
| `/etc/respark/gw.json` | **600** | gateway 登入與 `we2.mqtt.*`（**零知識紅線：永不上傳**） |

> 三個憑證檔加起來約 3–5 KiB（ECDSA P-256 很小，不用 RSA 2048 的 ~2.5 KiB/檔）。

### 5.2 本地 broker 設定（mosquitto-nossl + bridge）

```conf
# /etc/mosquitto/respark.conf
# ① 電池連進來（明文，僅 loopback 與區網）
listener 1885 127.0.0.1
allow_anonymous false
password_file /etc/mosquitto/respark.passwd
acl_file      /etc/mosquitto/respark.acl
persistence false                       # 不寫 flash
log_dest stderr
log_type error
log_type warning

# ② 橋接到 stunnel 的本地明文端（stunnel 再包成 mTLS 送到 hub）
connection respark-up
address 127.0.0.1:8883
bridge_cafile /etc/respark/ca.crt      # 佔位：橋接本身走明文，TLS 由 stunnel 負責
bridge_insecure false
clientid respark-gw-<device_id>
cleansession true
start_type automatic
restart_timeout 5 30

# ③ topic 重映射：Enertek/… 永不離開家（紅線 P7）
topic Enertek/<serial>/#  hp/v1/agent/<device_id>/up/raw/#  out 0 "" ""
topic hp/v1/agent/<device_id>/down/raw/#  Enertek/<serial>/#  in 0 "" ""
```

> ⚠️ **【推測，高信心】`mosquitto-nossl` 支援 bridge 與 topic 重映射。**
> Bridge 是 mosquitto broker 的核心功能，不是 SSL 分支功能；`mosquitto-nossl` 的依賴只有 `libc, librt`，
> 說明它是「完整 broker，只是不編 SSL」。**但這必須實測**（見 §8 U6）。

> ⚠️ **【待驗證】bridge 的 ACL 與重映射語法**在 1.6.15 的細節（`out`／`in` 方向的 topic 對應順序、
> 是否需要在 hub 端也放行）。**這一條是 §8 U6，必須在實作前用兩台機器驗證。**

### 5.3 開機自動啟動（四種方式，建議用 ①）

| # | 方式 | 優點 | 缺點 | 建議 |
|---|---|---|---|---|
| **①** | **自建 procd init script** `/etc/init.d/respark` + `/etc/rc.d/S95respark` | 有 respawn、可 `start/stop/status`、可依賴 network | 需寫一個檔案到 flash（約 1 KiB） | ✅ **首選** |
| ② | `/etc/rc.local` | 最簡單 | 沒有 respawn、失敗不會重試、不易停用 | 除錯期可暫用 |
| ③ | 套件自帶的 `/etc/init.d/stunnel` + UCI | 現成 | 【待驗證】是否附帶、格式是否合用 | 若附帶則與 ① 併用 |
| ④ | `/etc/hotplug.d/iface/` | Wi-Fi 重連時自動重啟 | 時機難控、難除錯 | 不建議 |

**建議的 procd 腳本（①）：**

```sh
#!/bin/sh /etc/rc.common
# /etc/init.d/respark
START=95
STOP=05
USE_PROCD=1

start_service() {
    # 等時間同步（M6：TLS 憑證驗證需要正確時鐘）
    local i=0
    while [ $i -lt 30 ]; do
        if [ "$(date +%Y)" -ge 2025 ] 2>/dev/null; then break; fi
        sleep 2; i=$((i+1))
    done

    procd_open_instance
    procd_set_param command /usr/sbin/stunnel /etc/stunnel/respark.conf
    procd_set_param respawn 3600 5 5
    procd_set_param stderr 1
    procd_close_instance
}
```

> **時間同步那段（M6）不是裝飾。** 沒有 RTC 的裝置開機時時鐘可能是 1970 或上次斷電的時間；
> 在那個狀態下 stunnel 會因為憑證「尚未生效／已過期」而連不上，
> 而**錯誤訊息不會告訴你是時鐘的問題**。這是本方案最容易卡住的地方。
>
> **【待驗證】** gateway 是否有可用的 NTP。若沒有，退路是：
> (a) 讓 stunnel 重試直到時間正確（procd respawn 會處理）；
> (b) 用 `--pre` 之類的包裝腳本先做一次 HTTP 請求取得時間；
> (c) 放寬憑證有效期並接受時鐘偏移。

**開機自啟的驗證：**

```sh
ls -l /etc/rc.d/ | grep respark        # 應有 S95respark 符號連結
/etc/init.d/respark enable             # 若用 rc.common
/etc/init.d/respark start
logread | tail -40                       # 看 stunnel 與 mosquitto 的啟動訊息
```

### 5.4 iptables DNAT 規則（與 `P0-TEST-PLAN.md` 階段 6 相同）

```sh
iptables -t nat -A OUTPUT -p tcp -d <broker-addr> --dport 1884 \
  -j DNAT --to-destination 127.0.0.1:1885

grep -q 'dport 1884 -j DNAT' /etc/firewall.user || \
  echo "iptables -t nat -A OUTPUT -p tcp -d <broker-addr> --dport 1884 -j DNAT --to-destination 127.0.0.1:1885" >> /etc/firewall.user
```

> ⚠️ **【待驗證】`/etc/firewall.user` 是否仍被 `/etc/config/firewall` include。**
> OpenWrt 19.07 預設有，但廠商韌體可能移除。若被移除，規則開機後不會生效
> （症狀：reboot 後電池連回原廠）。**驗證方式：套用後再 reboot 一次，確認規則還在。**

### 5.5 一鍵還原（紅線 4）

```sh
# /usr/sbin/respark-revert
#!/bin/sh
sed -i '/--dport 1884 -j DNAT/d' /etc/firewall.user
iptables -t nat -D OUTPUT -p tcp --dport 1884 -j DNAT --to-destination 127.0.0.1:1885 2>/dev/null
/etc/init.d/respark stop
/etc/init.d/respark disable
echo "reverted; rebooting"
reboot
```

> **還原必須包含三件事**：移除 DNAT、停掉服務、取消開機自啟。
> 只做第一項，reboot 後服務又起來、又把規則加回去 —— 那是「假還原」。

---

## 6. 退路（依「成本效益」排序）

### 6.1 退路 ①：mbedTLS 系方案（比 OpenSSL 路線小約 3 倍）

**這是我在查 feed 時的實測發現，值得認真評估。**

| 套件 | 安裝大小 | 說明 |
|---|---|---|
| `libmbedtls12` | **178,976 B**（175 KiB） | mbedTLS 函式庫 |
| `mbedtls-util` | 6,813 B | 含 `ssl_client`（極簡 TLS 客戶端）與 `gen_key`／`cert_req` |
| `px5g-mbedtls` | 4,448 B | 極小 X.509 憑證產生器（**官方說明明確提到「適用於 stunnel、uhttpd 等」**） |
| `libustream-mbedtls20150806` | 3,845 B | ustream 的 mbedTLS 後端 |
| **合計** | **≈ 194,082 B（190 KiB）** | |

**與 OpenSSL 路線比較：**

| 路線 | TLS 函式庫 | TLS 工具 | 本地 broker | **總計** |
|---|---|---|---|---|
| OpenSSL + stunnel（主線） | `libopenssl1.1` 962 KiB | `stunnel` 73 KiB | `mosquitto-nossl` 77 KiB | **≈ 1.12 MiB** |
| mbedTLS 系 | `libmbedtls12` 175 KiB | ？ | `mosquitto-nossl` 77 KiB | **≈ 252 KiB＋工具** |

**問題在「工具」欄。** 【待驗證】：

- `mbedtls-util` 的 `ssl_client` 是**單次性**工具（類似 `openssl s_client`），
  **不是**常駐的 TCP↔TLS 中繼。**沒有現成的 stunnel 等價物。**
- 要把它變成隧道，需要**自己寫一個小的 mbedTLS 中繼程式**（約 200–400 行 C），
  用 OpenWrt SDK 編譯成 `mipsel_24kc` 動態連結 mbedTLS 的執行檔（預估 **20–50 KiB**）。
  → **這需要 維護 agent 協助安裝 SDK 與建置環境**（見 §10）。

**結論**：mbedTLS 路線在**空間上明顯更優（省約 900 KiB）**，
但需要**自建一個小工具**，多出開發與驗證成本。
**建議**：只有在「情境 B 且 stunnel 塞不下」時才啟動；否則主線走 stunnel。

### 6.2 退路 ②：靜態 mipsel 執行檔（放 `/tmp`，不佔 flash）

**思路**：把整個 Agent（含 TLS + MQTT）編成**單一靜態執行檔**，放 `/tmp`（RAM），開機時下載。

| 項目 | 評估 |
|---|---|
| flash 成本 | **≈ 0**（只放一個約 1 KiB 的下載腳本） |
| `/tmp` 成本 | 執行檔大小（見下） |
| RAM 成本 | 執行檔常駐大小 + 執行時 RSS |
| 開機時間 | 每次開機都要下載（+5–30 秒，視網路） |
| 依賴 | **必須** `/tmp` 可執行（非 `noexec`）＋ 足夠 RAM ＋ 開機時網路已通 |

**執行檔大小的現實：**

| 實作方式 | 預估大小 | 說明 |
|---|---|---|
| Go 靜態（`GOMIPS=softfloat`） | **5–15 MiB** | Go runtime 很肥。**會吃掉大半 RAM**，且下載慢 |
| C + mbedTLS 靜態 | **300–700 KiB** | 小得多，但要自己寫 MQTT + 橋接 |
| C + OpenSSL 靜態 | 1.5–3 MiB | OpenSSL 靜態連結很肥 |

> **【推測】Go 路線在 64 MB RAM 的裝置上風險很高**（執行檔本身可能就佔 15 MB，加上 runtime）。
> 若是 128 MB RAM 則可行。**取決於 §4.1 的 `free -m` 實測。**

**軟浮點紅線（M1）**：Go 必須用 `GOMIPS=softfloat` 編譯。
**社群真實前例**：Tailscale 的 MIPS build 曾因未用 soft-float 而在 OpenWrt 路由器上完全跑不起來。
**這不是理論風險，是已經發生過的事。**

### 6.3 退路 ③：形態 B（家端獨立主機）— **最穩、但不是「零額外硬體」**

| 項目 | 內容 |
|---|---|
| 做法 | 用戶家端一台常開主機（Raspberry Pi、舊筆電、NAS、或現有 Home Assistant 主機）跑 Agent |
| 優點 | **無 flash 限制、無 MIPS 限制、無 soft-float 限制、無 kernel ABI 限制**；可用現成 mosquitto + stunnel／直接寫 Python |
| 缺點 | 用戶**需要一台額外硬體**（違背形態 A 的賣點） |
| 適用 | flash 不足、`/tmp` noexec、RAM 不足、或**用戶本來就有 Home Assistant**（那就幾乎零成本） |

> **現實提醒**：社群現有方案（`openhomepower-hass` + `openhomepower-broker`）**就是形態 B/C**，
> 已經有一批車主在用。**形態 A 是我們的差異化，但形態 B 是我們的保底。**

### 6.4 退路 ④（**不建議**）：用 WireGuard／Tailscale 做網路層加密

看似便宜，實際上有兩個硬傷：

| 方案 | 套件成本 | 硬傷 |
|---|---|---|
| **WireGuard** | `kmod-wireguard` 56,118 B + `wireguard-tools` 28,431 B ≈ **83 KiB** | **M3：`kmod-wireguard` 依賴精確 kernel build hash**（實測 19.07.7 為 `kernel (=4.14.221-1-d92769dc5268e102503ae83fe968a56c)`）。廠商韌體幾乎不可能相同 → **裝不上**。另需 `kmod-tun` 15,807 B（同樣 ABI 綁定） |
| **Tailscale** | 不在 feed；靜態二進位 **約 20–27 MiB** | ① **大小**：多個來源指出 16 MB flash 的機種**根本裝不下**，需要**自建韌體**（squashfs 壓縮後約 6 MB）；② 需要 `tun` 或 WireGuard kernel 模組 → **M3**；③ 需要 `/tmp` 有 27 MB 空間；④ 需要第三方協調伺服器（或自架 headscale） |

> **【已證實】社群對 Tailscale 在 16 MB 機種上的結論**：
> 「WRC-2533GS2(V) 有 16 MiB flash，只有 11 MiB 可用於 OpenWrt，所以 >20 MiB 的 tailscale 套件裝不上。」
> 另一來源：「Tailscale 及其依賴套件很大（約 8 MB），**需要 flash >16 MB**。」
> 又有來源：「stub 腳本模式把真正的二進位下載到 `/tmp`（RAM），需要 `/tmp` 有 **11+16 ≈ 27 MB** 空間。」

**且更重要的是架構面**：網路層加密**不能取代** mTLS，因為：
1. 我們的授權模型是 **per-device 憑證身分**（`ARCHITECTURE.md` §8.4，topic ACL 綁 CN）。
   網路層只能證明「這個 IP 是這個 tunnel」，沒有應用層身分。
2. WireGuard/Tailscale 需要**hub 端有可達的固定端點**，而 P0/P1 走 tailnet、P2 才開公網。

→ **結論：網路層加密可以當「額外一層」，但不能當 mTLS 的替代品。**

---

## 7. 決策樹

```
P0 階段 2 量測結果
│
├─ ① gateway 已有 libopenssl1.1？
│   ├─ 是 → 情境 A：邊際成本 150–187 KiB
│   │        → 檢查 overlay 剩餘 ≥ 512 KiB？
│   │            ├─ 是 → ✅【主線】裝 stunnel + mosquitto-nossl（§4.2）
│   │            └─ 否 → 走 ③
│   └─ 否 → 情境 B：成本 ≈ 1.12 MiB
│            → 檢查 overlay 剩餘 ≥ 1.5 MiB？
│                ├─ 是 → ✅【主線】裝（§4.2），但先用 --noaction 乾跑
│                └─ 否 → 走 ②
│
├─ ② 空間不足（< 1.5 MiB）
│   ├─ 差 100–300 KiB → 試 §4.3 清理後重評估
│   └─ 差很多（> 300 KiB）
│       ├─ 願意自建小工具？ → ✅【退路①】mbedTLS 路線（§6.1，需 維護 agent 協助 SDK）
│       ├─ /tmp 可執行且 RAM ≥ 64 MB？ → ⚠️【退路②】靜態執行檔放 /tmp（§6.2）
│       └─ 以上皆否 → ✅【退路③】形態 B：家端獨立主機（§6.3）
│
└─ ③ 無論空間如何，這三種情況一律走形態 B：
    ├─ /tmp 是 noexec（退路② 不可用）
    ├─ RAM 明顯不足（free 顯示 available < 16 MB）
    └─ 用戶本來就有 Home Assistant（成本最低）
```

> **⚠️ 無論走哪條路，`we2.mqtt.*` 與 gateway 密碼都只存在家端。**
> **形態 B 不改變零知識紅線，也不改變雲端介面**（見 `ARCHITECTURE.md` §2.2）。

---

## 8. 未實測前的不確定點清單（**誠實版**）

> 這一節是本文件最重要的部分。**以下每一項都尚未驗證，不要當成事實。**

### 8.1 關於目標硬體（全部未實測）

| # | 不確定點 | 為什麼重要 | 怎麼驗證 |
|---|---|---|---|
| **U1** | gateway **實際 flash 總量與 overlay 剩餘空間** | 決定情境 A／B 與整條路線 | `df -h`、`df -k`、`cat /proc/mtd` |
| **U2** | gateway **RAM 大小與可用量** | 決定退路② 是否可行 | `free -m` 或 `/proc/meminfo` |
| **U3** | gateway 是否**已裝 `libopenssl1.1`** | **本方案成敗關鍵**（962 KiB 的差別） | `opkg list-installed \| grep -i openssl` |
| **U4** | gateway 的 **kernel 版本與 build hash** | 決定所有 `kmod-*` 是否可用（M3） | `uname -a`、`opkg list-installed \| grep '^kernel'` |
| **U5** | **`opkg` 是否存在且可用** | 沒有 opkg → 主線與 mbedTLS 路線全部作廢 | `opkg --version` |
| **U6** | **現有 `distfeeds.conf` 指向哪裡、是否還活著** | 指向廠商死伺服器 → 需改 feed（寫 flash） | `cat /etc/opkg/distfeeds.conf` |
| **U7** | **`/tmp` 是否可執行**（非 `noexec`） | 決定退路② 是否可行 | `touch /tmp/x && chmod +x /tmp/x && /tmp/x` |
| **U8** | `/etc` 是否在 **jffs2 overlay**（寫入會持久） | 決定開機自啟是否可行 | `mount \| grep -E 'overlay\|jffs2'` |
| **U9** | **`/etc/firewall.user` 是否被 include** | DNAT 規則能否在開機後生效 | 套用後再 reboot 一次檢查 |
| **U10** | gateway 的**時鐘是否同步、有無可用 NTP** | **TLS 憑證驗證的前提**（M6） | `date`、`ps \| grep ntp`、`uci show system` |
| **U11** | gateway 是否有 **USB 埠** | 若有，可用外部儲存放執行檔（避開 flash 限制） | `ls /dev/sd*`、`lsusb` |
| **U12** | 廠商韌體是否**改過 OpenWrt 的 `/etc/config` 結構** | 影響 UCI 設定與開機腳本 | 逐項 `uci show` |

### 8.2 關於套件與設定（有來源，但未在目標機上驗證）

| # | 不確定點 | 現有依據 | 怎麼驗證 |
|---|---|---|---|
| **U13** | `stunnel` 5.55-2 在**廠商 19.07 韌體**上能否安裝並執行 | 【已證實】19.07.7／19.07.10 的 `mipsel_24kc` feed 有 `stunnel` 5.55-2，且【已證實】feed 現仍可達（HTTP 200） | 在目標機 `opkg install --noaction stunnel` 後實裝 |
| **U14** | `stunnel` 套件是否附帶 `/etc/init.d/stunnel` 與 `/etc/config/stunnel` | 【推測】OpenWrt 套件慣例如此 | `opkg files stunnel` |
| **U15** | **`mosquitto-nossl` 是否支援 bridge 與 topic 重映射** | 【推測，高信心】bridge 是核心功能，非 SSL 分支；依賴僅 `libc, librt` | 裝好後在兩台機器間實測 |
| **U16** | bridge 的 **topic 重映射語法**在 mosquitto 1.6.15 的細節 | 【待驗證】`out`／`in` 方向與 topic 對應順序 | 實測 |
| **U17** | **stunnel 的 `accept` 埠（8883）與 mosquitto bridge 的 `address` 對接**是否正確 | 【推測】設計上正確 | 實測 |
| **U18** | 憑證用 **ECDSA P-256** 在 stunnel 5.55 與 mbedTLS 上是否都支援 | 【推測】stunnel 5.55 應支援；【待驗證】 | 實測握手 |
| **U19** | **`verifyChain` + `checkHost` + `CAfile`** 的組合在本案是否可用 | 【已證實】stunnel 官方文件支援此組合（5.15+） | 實測 |
| **U20** | 廠商韌體是否**已有 stunnel 需要的所有函式庫版本**（musl ABI 相容） | 【待驗證】同為 19.07 應相容，但廠商可能改過 | 實裝後執行 |

### 8.3 關於架構與資料流（**重要**）

| # | 不確定點 | 說明 |
|---|---|---|
| **U21** | **形態 A 的資料流與 `ARCHITECTURE.md` §3.1 不同** | §3.1 假設「Agent 解碼遙測」。但在 gateway 上**沒有 Python/解碼器可跑**（見下），所以形態 A 只能**原樣轉送 raw frame**，由 **hub 解碼**。這是**兩個形態的實質差異**，必須在實作前定案（見 §8.4 與 §10）。 |
| **U22** | gateway 上**能不能跑解碼器** | 【推測】不行。Python3 在 19.07 feed 是 `python3-light` 數 MiB 等級，**16 MB flash 不可能**；編譯版解碼器又要自建。**→ 形態 A 走 raw 轉送** |
| **U23** | **形態 A 下 hub 能否解碼 raw frame** | 可以（hub 是 Linux，跑 Python 沒問題）—— 但這代表**hub 會看到原廠 frame 格式**，且解碼責任從 Agent 移到 hub。架構上可行，**但要在 `ARCHITECTURE.md` 補一條形態 A 的分支** |
| **U24** | **P0/P1「不開公網」在形態 A 下如何成立** | 🔴 **這一條很關鍵**。gateway **不在 tailnet 上**（那正是要解決的問題）。P0/P1 之所以可行，是因為**擁有者家裡的路由器（奧克蘭 GL-MT2500）本身是 Tailscale 子網路由**（`192.168.1.0/24`），所以 gateway 的預設路由可以走到 tailnet。**這是擁有者家特有的條件，無法推廣到其他用戶。** P2 之前必須決定：hub 開公網端點、或形態 A 需要一個家端 tailnet 中繼、或 gateway 自己加入 tailnet（後者撞上 §6.4 的限制） |
| **U25** | **`Enertek/<serial>/#` 的 topic 重映射是否會洩漏 serial** | 【推測】不會——重映射後雲端只看到 `hp/v1/agent/<device_id>/…`。但**必須在實測時抓封包確認**（紅線 P7） |
| **U26** | **原廠 `we2monitor` 程序在 DNAT 後的重連行為** | 【已證實，社群】社群做法是 **reboot**，因為「只重啟電池軟體可能留下舊連線」。**我們沿用 reboot，但這是侵入性的** |

### 8.4 U21 的詳細說明（形態 A 的資料流分歧）

**形態 B（家端主機）** — 完全照 `ARCHITECTURE.md`：

```
電池 → 本地 broker → Agent 解碼 → hp/v1/agent/<id>/up/telemetry（已解碼欄位）
```

**形態 A（gateway 本體）** — 必須改成：

```
電池 → 本地 broker（gateway）→ bridge + topic 重映射
       → hp/v1/agent/<id>/up/raw/#（原始 frame hex）
       → stunnel（mTLS）→ hub → 【hub 解碼】→ DB
```

**影響：**

| 面向 | 形態 B | 形態 A |
|---|---|---|
| 解碼位置 | Agent（家端） | **Hub（雲端）** |
| 上行 payload | 已解碼欄位 + confidence | **原始 frame hex + CRC 統計** |
| 紅線 P7 | ✅ 完全符合 | ✅ 符合（topic 已重映射為 `hp/…`） |
| 隱私 | 家端先解碼，雲端收已解碼值 | 雲端收原始 frame（**內容等價**，因為同一組數值遲早要上雲） |
| register map 更新 | 需更新家端 | **只需更新 hub**（✅ 反而是優點） |
| 控制下行 | Agent 組 frame | **hub 組 frame** → 需把 `down/raw` 的 payload 傳給 broker |

> **【建議】形態 A 就走「raw 轉送、hub 解碼」。**
> 理由：(a) gateway 上不可能跑解碼器；(b) register map 更新只需動雲端，對 16 MB flash 的裝置更友善；
> (c) 隱私上沒有實質損失（同一組數值本來就要上雲）。
> **但這需要修改 `ARCHITECTURE.md` 的 §3.1 與 §5.2.2，新增一個 `up/raw` 訊息型別。**
> 已列入 §10 待辦。

---

## 9. 出處與可查證來源

| 資料 | 來源 | 取得方式／日期 |
|---|---|---|
| 套件大小與依賴（stunnel、libopenssl1.1、mosquitto-nossl、libmbedtls12、kmod-wireguard…） | `downloads.openwrt.org/releases/19.07.7/packages/mipsel_24kc/{base,packages}/Packages`、`.../targets/ramips/mt76x8/packages/Packages` | **2026-10-14 直接抓取索引檔實測**（HTTP 200） |
| feed 可達性 | `downloads.openwrt.org/releases/19.07.7/...`、`archive.openwrt.org/releases/19.07.10/...`（base／packages／target 三條） | 2026-10-14，全部 **HTTP 200** |
| stunnel 官方套件頁（版本 5.62-3、安裝 84kB、依賴） | `openwrt.org/packages/pkgdata/stunnel` | 2026-10-14（**注意：此頁為當前版本，19.07 的實際值為 5.55-2 / 75,102 B**） |
| `libopenssl1.1` 安裝大小 1259 kB（當前版） | `openwrt.org/packages/pkgdata/libopenssl1.1` | 2026-10-14（19.07 實際為 984,849 B） |
| stunnel 客戶端 mTLS 設定（`verifyChain`／`checkHost`／`CAfile`／`sni` 的語意與「只有 sni 不構成認證」） | `stunnel.org/auth.html` | 2026-10-14 |
| `px5g-mbedtls` 說明（「適用於 stunnel、uhttpd 等」） | 19.07.7 `Packages` 索引檔中的套件描述 | 2026-10-14 |
| Tailscale 在 16 MB flash 的限制 | OpenWrt 論壇、`varac.net`、`adyanth/openwrt-tailscale-enabler`、`blog.patshead.com` | 2026-10-14 |
| Tailscale MIPS 曾因**未用 soft-float 編譯**而無法執行 | `blog.patshead.com/2020/10/tailscale-on-my-gl-dot-inet-mango-openwrt-router.html` | 2026-10-14 |
| MT7628 = MIPS 24KEc 580 MHz / `mipsel_24kc` / `ramips/mt76x8` | 多方來源一致（Hak5 Pineapple Pager 建置指南等） | 2026-10-14 |
| 電池 MQTT 明文、位址寫死、DNAT 接管與還原步驟 | `reference/openhomepower-broker-*.md`（MIT） | 專案內既有檔案 |

> **【重要提醒】** `openwrt.org/packages/pkgdata/*` 顯示的是**當前版本**的大小（stunnel 84 kB、
> libopenssl1.1 1259 kB），與 **19.07 的實際版本不同**。本文件一律採用 **19.07.7 feed 索引檔的實測值**，
> 因為那才是目標韌體真正會抓到的套件。

---

## 10. 需要協助與待決策

### 10.1 需要 維護 agent 協助

| # | 事項 | 什麼時候需要 |
|---|---|---|
| T1 | **若走 mbedTLS 自建工具路線**：安裝 OpenWrt SDK（`ramips/mt76x8`）與建置環境（gcc、make、perl 模組） | 只在 §6.1 被啟動時 |
| T2 | **若走靜態執行檔路線**：提供交叉編譯環境（Go 的 `GOMIPS=softfloat` 或 C + mbedTLS） | 只在 §6.2 被啟動時 |
| T3 | **P1 部署**：悉尼 VPS 建 `respark-api` / `respark-hub` 使用者、目錄、systemd unit、Caddy site block | P0 通過後 |
| T4 | **hub 端 mosquitto 的 `use_identity_as_username` 行為驗證**（`ARCHITECTURE.md` §10 U4） | P1 |
| T5 | 若需要在**跑 Agent 的主機**裝 `mosquitto-clients`（除錯用） | P0 階段 5 |

### 10.2 需要擁有者決策

| # | 事項 | 為什麼需要擁有者決定 |
|---|---|---|
| D1 | **是否接受形態 A 的「raw 轉送、hub 解碼」**（§8.4 U21） | 這改變了「家端先解碼」的隱私敘事（雖然實質等價）。是產品對外說法的問題 |
| D2 | **P2 之前如何解決「gateway 不在 tailnet」**（§8.3 U24） | 三條路各有成本：hub 開公網／家端加中繼／gateway 加入 tailnet。**這會影響 P2 的硬體要求** |
| D3 | **是否為了形態 A 而要求用戶更換韌體**（例如刷成標準 OpenWrt） | 若廠商韌體限制太多（opkg 壞、feed 死），「刷機」是終極解，但**風險高、保固全失、可能變磚** → **必須擁有者明確拍板，且我不建議在 P1 前考慮** |
| D4 | **形態 A 若不可行，是否接受「形態 B 為主線」** | 形態 B 需要用戶一台常開主機，市場接受度不同 |

---

## 11. 版本歷史

| 版本 | 日期 | 作者 | 變更 |
|---|---|---|---|
| v0.1 | 2026-10-14 | Lenna | 初版：以**實測 feed 索引檔**為基礎的成本分析、決策樹、退路、26 項不確定點清單 |

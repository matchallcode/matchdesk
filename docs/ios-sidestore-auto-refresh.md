# MatchDesk iOS / iPadOS SideStore 独立安装与每日自动续签指南

本文面向希望脱离电脑完成 7 天自动续签的 iPhone / iPad 用户，覆盖 **SideStore（独立安装 MatchDesk）+ 本地回环 VPN（`LocalDevVPN` 或 `WireGuard + EMProxy`）+ iOS 快捷指令每日自动刷新 + 自建 `apps.json` 软件源** 的完整部署与运维流程。

关于 MatchDesk 远控、Sunshine 串流与内置 Tailnet 的日常使用说明，请配合阅读 [ipad-moonlight-prototype.md](ipad-moonlight-prototype.md) 与 [matchdesk-platforms.md](matchdesk-platforms.md)。

---

## 架构概览与适用性

MatchDesk 的 iOS / iPadOS 安装包由工作流 `.github/workflows/ipad-prototype.yml` 构建，并发布到 `matchallcode/matchdesk` GitHub Releases（文件名 `MatchDesk-iOS-iPadOS-unsigned.ipa`，最低系统要求 iOS / iPadOS 15.0，应用标识 `com.maximora.rustdeskmoonlight.ipad`）。

MatchDesk 非常适合直接通过 **SideStore 独立安装**（无需套壳 LiveContainer），原因如下：

| 项目 | MatchDesk 实际占用 | 免费 Apple 个人账号上限 | 说明 |
| --- | --- | --- | --- |
| 应用扩展（`.appex`） | **0 个** | — | 跨网串流采用应用内 Go `tsnet` Tailnet 与本地回环转发，不含系统 VPN 扩展 |
| App ID 额度 | MatchDesk `1` + SideStore `2` = **3 个** | 每 7 天 `10` 个 | 远低于每周 10 个 App ID 限制 |
| 活跃签名槽位 | MatchDesk `1` + SideStore `1` = **2 个** | 同时 `3` 个 | 独立安装后仍余 1 个空闲槽位，且享有原生沙盒与完整 Keychain 隔离 |

### 角色分工

- **Apple Silicon Mac mini（24/7 在线）**：仅在首次部署时通过 USB 为设备安装 SideStore 并写入配对文件，以及在极端情况（iOS 大版本升级导致配对文件失效或超过 7 天未续签）时兜底修复。
- **iPhone / iPad**：已规划目标设备为 `MatchAll iPhone`（iPhone 17 Pro Max，UDID `00008150-00022D102193C01C`）与 `Matchall iPad Pro`（iPad Pro 11-inch M4，UDID `00008132-0019705A2605801C`）。日常通过本地回环 VPN + 快捷指令个人自动化在 Wi-Fi 下每日自动刷新签名。
- **自建 `apps.json` 源**：由 `scripts/generate-sidestore-source.py` 生成并由 `.github/workflows/sidestore-source.yml` 在发布 Release 时自动更新至 `docs/sidestore/apps.json`，后续新版 MatchDesk 直接在 SideStore 内一键原地覆盖升级。

---

## 双设备 Apple ID 隔离规则（必读）

> **核心原则：`MatchAll iPhone` 与 `Matchall iPad Pro` 必须各自使用一个独立的免费 Apple ID。**

Apple 免费个人开发团队（Personal Team）在同一账号下只允许保留一张有效开发证书。如果两台设备上的 SideStore 登录同一个免费 Apple ID，当其中一台设备刷新或重新签发证书时，Apple 会自动撤销另一台设备的证书，导致两台设备互相掉签、闪退或循环要求重签。

请遵守以下两条规则：

1. **一机一账号**：iPhone 与 iPad 分别准备两个免费 Apple ID（例如一个沿用测试账号，另一个新建普通免费 Apple ID）。用于 SideStore 签名的 Apple ID **不需要**与设备上登录 iCloud / App Store 的主账号一致。
2. **单机账号固定**：同一台设备上，`iloader` 安装 SideStore 时使用的 Apple ID、设备端 SideStore 内登录的 Apple ID，以及后续升级 MatchDesk 的 Apple ID 必须始终保持一致，才能完整保留 Sunshine 配对与内置 Tailnet 状态（见 [第 5 步](#第-5-步数据与配对保留规则)）。

---

## 第 1 步：在 Mac mini 完成一次性 USB 初始化

Mac mini 端所需的引导工具与离线安装包已预置完毕：

| 组件 | 路径 | 版本与校验说明 |
| --- | --- | --- |
| 预检脚本 | `/Users/matchall/Documents/Codex/2026-12-23/matchdesk-sidestore/preflight-check.sh` | 检查 USB 栈、工具签名、本地 IPA 校验与目标设备状态 |
| `iloader` 应用 | `/Applications/iloader.app` | `nab138/iloader` `v2.4.5`（Universal `arm64`/`x86_64`，Apple 公证，内置简体中文界面，原生通过 `/var/run/usbmuxd` 通信，无需 iTunes 或 `libimobiledevice`） |
| `iloader` 离线镜像 | `/Users/matchall/Documents/Codex/2026-12-23/matchdesk-sidestore/downloads/iloader-v2.4.5-darwin-universal.dmg` | SHA-256 见同目录 `SHA256SUMS` 与 `MANIFEST.json` |
| SideStore 离线包 | `/Users/matchall/Documents/Codex/2026-12-23/matchdesk-sidestore/ipa/SideStore-0.7.0-alpha.ipa` | 官方最新稳定 Release `0.7.0-alpha`（修复了导致 `0.6.4` 及更早版本登录报 `503` 的 Apple 服务端变更，**请勿使用 0.6.4 及更早版本**） |
| MatchDesk 离线包 | `/Users/matchall/Documents/Codex/2026-12-23/matchdesk-sidestore/ipa/MatchDesk-iOS-iPadOS-unsigned.ipa` | 预置 `1.5.6`（build `1064`，39,150,827 字节，0 `.appex`），与 Build 79 产物一致 |

**每次仅插一台设备**，按以下顺序操作，完成后换另一台设备与另一个免费 Apple ID 重复一次：

1. **USB 连接并执行预检**：将 `MatchAll iPhone`（或 `Matchall iPad Pro`）通过数据线直连 Mac mini，解锁屏幕并在弹窗点击 **信任（Trust）**、输入锁屏密码，然后在终端运行：

   ```sh
   /Users/matchall/Documents/Codex/2026-12-23/matchdesk-sidestore/preflight-check.sh
   ```

   确认输出中目标设备已连接且工具与 `SHA256SUMS` 校验全部为 `[OK]`。

2. **确认开发者模式已开启**：在设备上打开 **设置 → 隐私与安全性 → 开发者模式（Developer Mode）**，确保处于开启状态（当前两台设备 `devicectl` 记录均已开启 `enabled`；若首次开启，需按提示重启设备）。

3. **使用 `iloader` 安装 SideStore 并注入配对文件**：

   ```sh
   open -a /Applications/iloader.app
   ```

   - 在 `iloader` 中登录**该设备专属**的免费 Apple ID（注意邮箱区分大小写，按提示完成双重认证）。
   - 在设备列表选中当前已连接的 USB 设备，点击 **安装 SideStore（稳定版）/ Install SideStore (Stable)**。`iloader` 会自动安装官方 `SideStore 0.7.0-alpha`，同时自动生成并写入 `rppairing` 与 `lockdown` 配对文件（`ALTPairingFile.mobiledevicepairing`）。
   - **离线备选**：若 Mac mini 访问 GitHub 较慢，可点击 **导入 IPA（Import IPA）** 选择本地 `/Users/matchall/Documents/Codex/2026-12-23/matchdesk-sidestore/ipa/SideStore-0.7.0-alpha.ipa` 安装，安装后再点击 **管理配对文件（Manage Pairing File）→ 放置（Place）** 写入 SideStore。

4. **在设备上信任开发者证书**：
   - 打开 **设置 → 通用 → VPN 与设备管理（VPN & Device Management）**。
   - 在“开发者 App”下点击对应 Apple ID → 点击 **信任**（iOS 18 及以上首次信任通常会提示 **允许并重新启动 / Allow & Restart**，输入锁屏密码确认并等待重启）。

5. **暂缓刷新，先完成第 2 步配置本地回环 VPN**。回环 VPN 就绪后，回到桌面打开 **SideStore**：
   - 使用与 `iloader` **完全相同的 Apple ID** 登录。
   - 切到 **My Apps**，点击 SideStore 右侧的 **`7 DAYS`** 按钮手动刷新一次自身（若提示撤销或创建新证书，点击 **Yes / Refresh Now**）。成功后，设备即具备完全脱离 Mac 的无线续签能力。

---

## 第 2 步：在 iPhone / iPad 配置本地回环 VPN

SideStore 通过本地回环 VPN 将刷新请求路由回本机 `minimuxer` 服务，全程不经任何外部服务器。

> **2026 年 12 月 App Store 现状提示**：SideStore 官方文档默认使用 `LocalDevVPN`（`id6755608044`，此前为 `StosVPN` `id6744003051`），但 Apple 已于 2026 年 12 月从全球 App Store 下架了 `LocalDevVPN` 与 `StosVPN`。请按你的账号是否留有历史已购记录，选择 **方案 A** 或 **方案 B**。

### 方案 A：已安装或曾下载过 `LocalDevVPN`（或 `StosVPN`）— 优先使用

1. **重新下载（如未安装但曾下载过）**：
   - 用当初下载过该 App 的外区 App Store 账号打开 **App Store → 右上角头像 → App（已购项目）**，搜索 `LocalDevVPN`（或 `StosVPN`）重新下载。**安装后切勿卸载**。
   - 注意：`LocalDevVPN`（官方仓库 `https://github.com/jkcoxson/LocalDevVPN`）依赖系统 `PacketTunnelProvider` 权限，免费个人 Apple ID **不能**自行编译或侧载安装（自行编译需要付费 Apple 开发者账号）。无历史已购记录时请直接使用下方 **方案 B**。
2. **首次连接**：打开 **LocalDevVPN** 点击 **Connect**，在系统弹窗点击 **允许（Allow）** 添加 VPN 配置并验证锁屏密码。IP 配置保持默认（`Device IP = 10.7.0.1`）即可。
3. **关闭按需连接**：打开 iOS **设置 → VPN**，点击 `LocalDevVPN` 右侧 **`ⓘ`**，确保 **按需连接（Connect on Demand）= 关闭**，否则快捷指令结束后可能无法自动断开。

### 方案 B：无 `LocalDevVPN` 已购记录的新设备 — 使用官方 `WireGuard` + SideStore `EMProxy`

SideStore `0.7.0-alpha` 原生内置 **EMProxy (WireGuard) Server**，可配合 App Store 免费官方 **WireGuard** 实现完全等价的本地回环：

1. 使用非国区 App Store 账号（如美区 / 港区 / 日区，国区 App Store 未上架）下载官方 **WireGuard**（开发者 `WireGuard LLC`，App ID `1441195209`）。
2. 打开 **SideStore → Settings → User Customizations → EMPROXY & WIREGUARD**：
   - 开启 **EMProxy (WireGuard) Server**，按提示点击 **Restart Now** 重启 SideStore。
   - 重启后再次进入同一菜单，点击 **Export WireGuard Config**，将生成的 `SideStore.conf` 保存到“文件” App。
3. 打开 **WireGuard** App → 点击右上角 **`+`** → 选择 **从文件或压缩包创建（Create from file or archive）** → 选中 `SideStore.conf` → 在系统弹窗允许添加 VPN 配置（导入后的隧道名通常为 **`SideStore`**）。
4. 核对 **SideStore → Settings → Connection Config**：
   - **Use Local VPN**：开启
   - **Device IP**：`10.7.0.1`
   - **WireGuard Server Parameters**：默认 `127.0.0.1` 与端口 `51820`
   - 点击右上角 **Confirm** 保存。
5. 打开 iOS **设置 → VPN**，点击该 WireGuard 隧道右侧 **`ⓘ`**，确认 **按需连接（Connect on Demand）= 关闭**。

### 系统 VPN 槽位互斥说明

iOS 同一时刻只允许开启**一个**系统 VPN 配置。如果平时开启代理软件（如 Shadowrocket、Surge、Clash、Stash、Loon 或系统级 Tailscale App），刷新 SideStore 前必须先切换到 `LocalDevVPN`（或 WireGuard `SideStore` 隧道），刷新完毕后再切回。MatchDesk 自身的跨网串流采用应用内 Go Tailnet，不占用系统 VPN 槽位，因此日常使用不会产生冲突。

---

## 第 3 步：添加 MatchDesk `apps.json` 软件源并安装 / 升级

### 前置条件（仅首次推送仓库时执行一次）

确保已将本地分支 `prototype/matchdesk-brand` 的提交推送到 GitHub 远端（`git push`），公网 Raw URL 才会开始提供 `docs/sidestore/apps.json`。此后每当 `matchallcode/matchdesk` 发布、编辑或删除 GitHub Release，`.github/workflows/sidestore-source.yml` 会自动重新生成并提交 `docs/sidestore/apps.json`（也可在 GitHub Actions 手动运行 `workflow_dispatch`，或在本地运行 `python3 scripts/generate-sidestore-source.py`）。

### 软件源地址

- **主源地址（推荐）**：
  ```text
  https://raw.githubusercontent.com/matchallcode/matchdesk/prototype/matchdesk-brand/docs/sidestore/apps.json
  ```
- **一键添加链接（在 iPhone / iPad 的 Safari 打开，需已装好 SideStore）**：
  ```text
  sidestore://source?url=https://raw.githubusercontent.com/matchallcode/matchdesk/prototype/matchdesk-brand/docs/sidestore/apps.json
  ```
- **可选镜像地址**（仅在 Raw GitHub 访问受限时选用）：
  - jsDelivr CDN：`https://cdn.jsdelivr.net/gh/matchallcode/matchdesk@prototype/matchdesk-brand/docs/sidestore/apps.json`
  - 若后续为仓库启用 GitHub Pages（`prototype/matchdesk-brand` 分支 `/docs` 目录）：`https://matchallcode.github.io/matchdesk/sidestore/apps.json`（当前仓库 Pages 未开启）。

### 在 SideStore 中添加源并安装 MatchDesk

1. 确认设备已连接 **Wi-Fi**，并手动打开 **LocalDevVPN**（或 WireGuard 中的 `SideStore` 隧道）。
2. 打开 **SideStore** → 切到底部 **Sources（软件源）** 标签 → 点击右上角 **`+`** → 粘贴主源地址 `https://raw.githubusercontent.com/matchallcode/matchdesk/prototype/matchdesk-brand/docs/sidestore/apps.json` → 点击 **Add Source**。
   - 源标识为 `com.maximora.matchdesk.source`，当前收录自 `v1.5.3-preview.1` 至 `v1.5.6-preview.4` 共 8 个历史与预览版本（最新 `1.5.6` build `1064`）。
3. 点击进入 **MatchDesk** 源，点击 MatchDesk 右侧 **FREE / GET** 开始签名并安装。
   - 若设备原先装过由 **Xcode 或不同 Apple ID** 签名的旧版 MatchDesk，需先卸载旧版再安装（属于一次性迁移，详见 [第 5 步](#第-5-步数据与配对保留规则)）。
4. **日后升级新版 MatchDesk**：保持 Wi-Fi + 回环 VPN 开启 → 打开 SideStore → 在 **Sources** 下拉刷新 → 进入 **My Apps** 点击 **UPDATE**，即可**原地覆盖升级**，无需卸载，配置与配对全部保留。

### 离线本地 IPA 安装兜底

如果尚未 `git push` 或临时无法访问 GitHub，可直接离线安装 Mac mini 上已校验好的安装包：

1. 将 `/Users/matchall/Documents/Codex/2026-12-23/matchdesk-sidestore/ipa/MatchDesk-iOS-iPadOS-unsigned.ipa` 通过隔空投送（AirDrop）发送到 iPhone / iPad 并保存到“文件” App。
2. 保持 **Wi-Fi** 与回环 VPN 开启，打开 **SideStore → My Apps → 左上角 `+`**，选择该 `.ipa` 安装即可。
3. 待后续添加 `apps.json` 源后，只要 Bundle ID 与当前 SideStore Apple ID 不变，仍可直接通过源覆盖更新。

---

## 第 4 步：配置 iOS 快捷指令与每日自动刷新

### 自动化前检查清单

在配置快捷指令前，先在每台设备上确认以下 4 项：

1. **手动刷新已通**：在 Wi-Fi + 回环 VPN 下，已在 SideStore 的 **My Apps** 成功手动刷新过 SideStore 与 MatchDesk。
2. **后台 App 刷新已开**：打开 **设置 → 通用 → 后台 App 刷新（Background App Refresh）**，确认总开关与 **SideStore** 均为开启状态。
3. **本地网络权限已开**：打开 **设置 → App → SideStore**，确认 **本地网络（Local Network）** 已开启。
4. **确认已连 Wi-Fi**：SideStore 无线刷新默认强制依赖 Wi-Fi，纯蜂窝网络下回环隧道无法完成本地刷新。

### 4.1 新建快捷指令：`MatchDesk 自动续签`

打开系统自带 **快捷指令（Shortcuts）** App → 右上角 **`+`** 新建快捷指令，命名为 `MatchDesk 自动续签`，严格按以下顺序添加动作（括号内为英文系统动作名）：

```text
1. 获取网络详细信息 (Get Network Details)
     网络：无线局域网 (Wi-Fi)   获取：网络名称 (Network Name)

2. 如果 (If) [网络名称] [有任何值 (has any value)]
   （可选：若只希望在家中指定 Wi-Fi 下执行，改为 [等于] 你的家中 Wi-Fi 名称）

   2a.（可选，仅平时开启其他系统 VPN/代理时添加）
       设定 VPN (Set VPN) -> [断开连接 (Disconnect)] -> [你的常用代理 VPN]

   2b. 开启本地回环 VPN（按第 2 步所选方案二选一）：
       - 方案 A (LocalDevVPN)：
           添加动作 [LocalDevVPN] -> Operation 设为 [Enable]
           （或使用系统动作：设定 VPN (Set VPN) -> [连接 (Connect)] -> [LocalDevVPN]）
       - 方案 B (WireGuard + EMProxy)：
           设定 VPN (Set VPN) -> [连接 (Connect)] -> [SideStore]

   2c. 等待 (Wait) -> [3] 秒
       （建议 2–5 秒，给 10.7.0.x 虚拟回环接口留出握手时间；若偶发未连 VPN 报错可调至 5–10 秒）

   2d. Refresh All Apps（SideStore 应用动作）
       * 注意：SideStore 暂无官方中文 App Intents 翻译，在中文 iOS 快捷指令搜索框中
         直接搜索 "SideStore" 或 "Refresh All Apps" 即可找到！
       * 关键：点击该动作右侧展开箭头 `>`，关闭 [运行时显示 / 显示结果 (Show When Run)]！
         否则完成后弹出 "All apps have been refreshed." 对话框会卡住后续断开 VPN 步骤。

   2e. 等待 (Wait) -> [1] 秒

   2f. 关闭本地回环 VPN（与 2b 对应）：
       - 方案 A (LocalDevVPN)：
           添加动作 [LocalDevVPN] -> Operation 设为 [Disable]
           （或 设定 VPN (Set VPN) -> [断开连接 (Disconnect)] -> [LocalDevVPN]）
       - 方案 B (WireGuard + EMProxy)：
           设定 VPN (Set VPN) -> [断开连接 (Disconnect)] -> [SideStore]

   2g.（可选，对应 2a）
       设定 VPN (Set VPN) -> [连接 (Connect)] -> [你的常用代理 VPN]

3. 否则 (Otherwise)
   （留空，未连 Wi-Fi 时静默跳过）

4. 结束如果 (End If)
```

**立即试跑验证**：确保设备连着 Wi-Fi，点击快捷指令右下角 **`▶`** 手动运行一次。观察状态栏是否依次出现 VPN 图标 → 完成后台刷新 → VPN 自动断开；再打开 SideStore 检查 **SideStore** 与 **MatchDesk** 的剩余天数是否均已重置为 **`7 DAYS`**。

### 4.2 创建每日个人自动化（Personal Automation）

1. 在 **快捷指令** App 切到底部 **自动化（Automation）** 标签 → 点击右上角 **`+`**（或 **新建个人自动化**）。
2. 触发条件选择 **特定时间（Time of Day）**：
   - **时间**：建议选每天设备大概率连着家中 Wi-Fi 且在充电的时段（例如 iPhone 设 **`04:00`**，iPad 设 **`04:15`**，两台设备错开 10–15 分钟）。
   - **重复**：选择 **每天（Daily）**。虽然证书有效期为 7 天，但每日运行可提供 6 次以上容错重试，即使某天外出断网或锁屏超时也不会掉签。
3. 触发方式设置：
   - 勾选 **立即运行（Run Immediately）**（切勿选择“运行前确认”）。
   - 关闭 **运行时通知（Notify When Run = 关闭）**（前 2–3 天可暂开以观察成功率，确认稳定后再关闭实现彻底无感）。
4. 点击 **下一步** → 选择刚才创建好的 **`MatchDesk 自动续签`** → 点击 **完成**。

### 4.3 iOS 18–27 后台执行双保险建议

SideStore 的 `RefreshAllAppsIntent` 在后台运行时存在约 **27 秒** 的超时保护阈值：超过约 27 秒仍未完成签名交互时，SideStore 会请求切换至前台继续（`requestToContinueInForeground()`）。如果此时设备处于深度锁屏状态，iOS 会拒绝唤醒前台并中止任务（常见报错 `SwiftCancellationError` 或超时）。

以下两项措施可显著提高全自动成功率：

- **建议关闭 `On-Device Anisette`**：若发现后台自动刷新经常卡住或超过 27 秒失败，打开 **SideStore → Settings → User Customizations → ANISETTE**，关闭 **On-Device Anisette**（按提示重启并重新登录同一 Apple ID，现有证书会保留），改用响应较快的远端 Anisette v3 服务器。
- **叠加“充电时”或“连上家中 Wi-Fi 时”辅助触发（可选）**：除每天固定时间外，可在自动化中额外增加一条 **充电器（Charger）→ 已连接（Is Connected）** 触发（同样设为 `立即运行`、`运行时通知 = 关闭`），当设备解锁后插电时顺带完成一次快速刷新，彻底规避锁屏限制。

---

## 第 5 步：数据与配对保留规则

MatchDesk 在 iOS / iPadOS 上保存三类持久化状态：

| 数据类别 | 实际存储位置 / 标识 | 绑定维度 |
| --- | --- | --- |
| RustDesk 连接与设备卡片 | App 沙盒容器（ID / Relay 服务器、公钥、已保存设备） | 当前 App 沙盒（不卸载即保留） |
| 内置 Go Tailnet 登录态 | App 沙盒 `Application Support/RustDeskTailnet`（排除云备份） | 当前 App 沙盒（不卸载即保留） |
| Sunshine / Moonlight 配对身份 | iOS Keychain：`kSecAttrService = RustDesk.Moonlight.Pairing`，`kSecAttrAccount = client-identity`，属性 `kSecAttrAccessibleWhenUnlockedThisDeviceOnly` | 绑定到 `<TeamID>.<BundleID>` Keychain 访问组 |

不同操作对上述数据的影响如下：

| 操作场景 | RustDesk 配置 | 内置 Tailnet | Sunshine 配对 | 注意事项 |
| --- | --- | --- | --- | --- |
| SideStore 自动 / 手动 7 天续签 | 保留 | 保留 | 保留 | 保持同一 Apple ID 即可 |
| 通过 `apps.json` 源原地覆盖升级新版 MatchDesk | 保留 | 保留 | 保留 | 不要先卸载旧版 |
| 超过 7 天过期导致 App 闪退 / 不可用 | 保留 | 保留 | 保留 | **切勿删除 MatchDesk！** 用原 Apple ID 通过 `iloader` 恢复 SideStore 后再刷新即可原地复活 |
| 卸载 MatchDesk 重装 | 丢失 | 丢失 | 视 TeamID 而定 | 沙盒会被系统清空，需重新导入 RustDesk 配置与重登内置 Tailscale |
| 更换 Apple ID / 切换签名工具（含首次从 Xcode 切到不同账号的 SideStore） | 需重配 | 需重登 | **需重新配对** | `<TeamID>` 改变（或 SideStore 附加不同 Team 后缀导致 Bundle ID 改变），原有 Keychain 项不可读；请在 Windows Sunshine 端撤销旧配对后再用新 PIN 配对一次（参见 [ipad-moonlight-prototype.md](ipad-moonlight-prototype.md)） |

---

## 常见问题排查（Troubleshooting）

| 现象 / 报错 | 常见原因 | 解决方案 |
| --- | --- | --- |
| 登录报 `503` / `-22441` / `-45063`，或后台刷新卡死 | 使用了旧版 SideStore（`0.6.4` 及更早版本已被 Apple 服务端变更破坏），或 `On-Device Anisette` / `adi.pb` 状态异常 | 1. 确认 SideStore 为 **`0.7.0-alpha`** 及以上（见 `/Users/matchall/Documents/Codex/2026-12-23/matchdesk-sidestore/ipa/SideStore-0.7.0-alpha.ipa`）。<br>2. 进入 **SideStore → Settings → User Customizations → ANISETTE**，关闭 **On-Device Anisette** 并改用远端 Anisette v3 服务器。<br>3. 如仍报错，在同一页面点 **Reset adi.pb** 并退出重登同一 Apple ID。 |
| 快捷指令报 `SwiftCancellationError` / `Unknown Action` / 超时取消 | iOS 或 SideStore 更新后 App Intent 缓存失效；或锁屏状态下后台刷新超过 27 秒被系统终止 | 1. 在快捷指令中删除 `Refresh All Apps` 动作块，重新搜索并添加。<br>2. 确认关闭该动作的 **运行时显示（Show When Run）**。<br>3. 将 VPN 后的 **等待（Wait）** 调至 `3–5` 秒，并关闭 **On-Device Anisette**。<br>4. 必要时叠加“充电器已连接”个人自动化作为双保险。 |
| `AFC Connection Failure` / `No Wi-Fi or VPN Connection` / `OperationError 1006` / `The pairing file format is ambiguous` | 未连 Wi-Fi、其他代理/广告拦截 DNS 干扰回环，或 iOS 升级/重启后配对文件失效 | 1. 确认已连接 **Wi-Fi**、已开启回环 VPN、关闭广告拦截 DNS 及冲突代理。<br>2. 若使用 WireGuard 方案，确认已在 SideStore 开启 **EMProxy (WireGuard) Server** 并核对 `Connection Config` 中 `Device IP = 10.7.0.1`。<br>3. 若仍失败，用 USB 连回 Mac mini → 打开 `/Applications/iloader.app` → 点击 **Delete Stored Pairing（删除已存配对）** → 选设备并信任 → **Manage Pairing File → Place（放置到 SideStore）**。<br>4. 若报格式歧义，先在 **SideStore → Settings → Reset Pairing File** 重置并重启 SideStore 后再重新放置。 |
| iPhone 与 iPad 其中一台突然闪退或提示证书被撤销 | 两台设备误用了同一个免费个人 Apple ID | 按 [双设备 Apple ID 隔离规则](#双设备-apple-id-隔离规则必读) 为其中一台更换独立免费 Apple ID，卸载该设备旧 SideStore 与 MatchDesk 后用 `iloader` 重新部署。 |
| 超过 7 天未刷新，SideStore 和 MatchDesk 均提示“不再可用” | 免费个人证书过期 | **不要卸载 MatchDesk！** 将设备通过 USB 连接 Mac mini → 运行 `preflight-check.sh` 确认识别 → 打开 `/Applications/iloader.app` → 用**原来的同一个 Apple ID** 重新安装 SideStore（覆盖）并按需放置配对文件 → 开启回环 VPN 后在 SideStore 内刷新 MatchDesk 即可恢复全部数据。 |
| 快捷指令跑完后 `LocalDevVPN` 或 `WireGuard` 没有自动断开 | 系统 VPN 开启了按需连接，或前一步刷新弹窗阻断了流程 | 打开 iOS **设置 → VPN** → 点对应配置右侧 `ⓘ` → 关闭 **按需连接（Connect on Demand）**；同时确认快捷指令中 `Refresh All Apps` 已关闭 **运行时显示（Show When Run）**。 |
| 后续若改用 Xcode 本地编译真机签名报错（`Runner.entitlements` 说明） | 仓库内 `flutter/ios/Runner/Runner.entitlements` 包含 `aps-environment`（Push Notifications）与 `com.apple.developer.networking.wifi-info`（Access Wi-Fi Information），免费个人 Team 不支持这两项能力 | SideStore 安装 CI 构建的无签名 IPA（`--no-codesign`，且 `docs/sidestore/apps.json` 中 `appPermissions.entitlements` 为 `[]`）时会自动跳过不支持的权限，不受影响。若自行用 Xcode + 免费个人 Team 编译真机，请在 Xcode 的 **Signing & Capabilities** 移除这两项能力（或本地临时清空 `CODE_SIGN_ENTITLEMENTS`，勿提交该临时改动）。 |

---

## 首次上手操作清单

完成代码与工具准备后，仅需按以下 4 步实机操作即可上线：

1. **推送软件源到 GitHub**：在仓库 `/Users/matchall/Developer/MatchAll-Agent/repos/matchdesk` 核对变更后，将分支 `prototype/matchdesk-brand` 推送到远端（`git push`），使 `apps.json` 公网 URL 生效。
2. **Mac mini 逐台初始化**：依次将 `MatchAll iPhone` 与 `Matchall iPad Pro` 通过 USB 接上 Mac mini，运行 `/Users/matchall/Documents/Codex/2026-12-23/matchdesk-sidestore/preflight-check.sh` 后，使用 `/Applications/iloader.app` 并配合**两个独立免费 Apple ID** 分别为两台设备安装 SideStore 及配对文件。
3. **设备端装回环 VPN 与 MatchDesk**：在两台设备上分别就绪 `LocalDevVPN`（或 `WireGuard + EMProxy`），刷新一次 SideStore 自身，随后添加 MatchDesk `apps.json` 源并安装 MatchDesk。
4. **启用每日自动续签**：在两台设备上分别创建 `MatchDesk 自动续签` 快捷指令与错峰每日个人自动化（`立即运行`），手动试跑确认 `7 DAYS` 正常重置。

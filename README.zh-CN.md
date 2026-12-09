# Tailscale × Clash Meta for Android（安卓上 Tailscale 与 Clash Meta 共存）

**一部 Android 手机，同时跑 Tailscale 和 Clash Meta——不需要 root。**

[![CI](https://github.com/QianJinGuo/tailscale-clash-android/actions/workflows/ci.yml/badge.svg)](https://github.com/QianJinGuo/tailscale-clash-android/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Android%20%7C%20any%20Clash%20Meta-blue)](#适用条件)
[![Tested on](https://img.shields.io/badge/tested-CMFA%202.11.33%20%2F%20Android%2016-green)](#实测过什么)
[![English](https://img.shields.io/badge/docs-English-red)](README.md)

## 为什么

Android 同一时刻只允许一个 VPN。打开 Tailscale 官方 App——哪怕只是点开图标——系统就会收回 Clash Meta 的 VPN，代理随即断掉。

但你其实不需要那个 App。mihomo（Clash Meta 的内核）原生自带一种 **`type: tailscale` 出站**：一个内嵌在代理核心里的用户态 Tailscale 节点（tsnet）。Clash Meta 仍然是手机上唯一的 VPN；你现有的规则、分组、选点一个字不动；手机同时能访问自己的 tailnet。

```
手机 (系统里只有一个 VPN: Clash Meta)
│
▼  所有流量先进入 mihomo 内核
┌──────────────── 规则匹配 ────────────────┐
│  *.ts.net                → Tailscale     │ ← 新增, 必须置顶
│  每台 tailnet 设备 /32   → Tailscale     │ ← 新增, 必须置顶
│  其余流量                → 原样不变      │
└──────┬───────────────────┬───────────┬───┘
       ▼                   ▼           ▼
  Tailscale 出站       原有分组       DIRECT
  (用户态 tsnet)       (你的节点)     (不变)
       │                   │           │
       ▼                   ▼           ▼
  tailnet 设备         互联网        局域网/国内
```

![Architecture ｜ 架构](docs/images/architecture.svg)

- **不需要 root、不需要内核模块、不是第二个 VPN。** WireGuard 加密、NAT 穿透、中继、MagicDNS 全部是 mihomo 核心里的用户态实现。它用到的唯一系统接口，就是 Clash Meta 本来就在用的那条 VPN 通道。
- **惰性启动。** 第一条指向它的流量会把它唤醒，之后一直在后台，直到 Clash 重新加载配置。
- **两分钟回滚。** 原始配置从头到尾没有被修改。

## 快速开始

需要：一部装着 [Clash Meta for Android](https://github.com/MetaCubeX/ClashMetaForAndroid) 的手机（实测 2.11.33 / 内核 `alpha-ac017cd`）、一个 [Tailscale](https://login.tailscale.com) 账号、一台装了 Python 的电脑；走自动化的路还需要 adb。

```bash
# 1) 在现有配置上生成合并配置（"只增不改"，其余一切不动）
python3 scripts/peer_rules.py --ips peers.txt        # 在任何一台已加入 tailnet 的电脑上运行
python3 scripts/make_config.py --in original.yaml --out merged.yaml \
    --hostname my-phone --auth-key-file key.txt --peers peers.txt --pin tcp-concurrent,sniffer

# 2) 把它导入 Clash Meta 并激活
#    （自动化：docs/AGENT-GUIDE.zh-CN.md 一步步指挥你的 Agent 完成每个 adb 动作）

# 3) 唤醒 Tailscale 节点并验收
CLASH_SERIAL=<serial> CLASH_SECRET=<secret> python3 scripts/ts_check.py my-laptop.example.ts.net
```

验收通过长这样：

```text
[通过] Clash 内核在运行 — alpha-ac017cd-cmfa-2.11.33.meta
[通过] 配置里有 Tailscale 出站 — type=Tailscale, udp=True
[通过] Tailscale 规则排在最前 — 共 31 条; 第 1 条 DomainSuffix ts.net -> Tailscale; 地址规则: 按设备, 8 条 /32
[通过] 远程规则集已下载 — 7 个都非空
[通过] Tailscale 节点已启动并登录 — my-laptop.example.ts.net 解析得到 100.x.y.z: 应答来自 MagicDNS
[通过] 代理可用 — https://www.gstatic.com/generate_204 -> HTTP 204
[通过] 目标 my-laptop.example.ts.net:22 可达 — 内核日志: [TCP] … match DomainSuffix(ts.net) using Tailscale
汇总: 7 项通过, 0 项失败, 0 项跳过
```

第一次用 Tailscale？到 `login.tailscale.com/admin/settings/keys` 生成 auth key（**不要**勾选 ephemeral）。设备上线后，到 `login.tailscale.com/admin/machines` **关掉它的密钥过期**——否则密钥到期节点就掉线。然后不要再打开 Tailscale 官方 App：它会抢走 VPN。

## 你能得到什么

| 脚本 | 用途 |
|---|---|
| `make_config.py` | 一条命令把 Tailscale 合并进现有配置（"只增不改"），生成后自动自检 |
| `verify_merged.py` | 静态证明合并配置**只增不改**——原有节点、规则、分组、规则集、顶层字段逐项比对，32 个测试用例 |
| `peer_rules.py` | 从 `tailscale status --json` 生成按设备的地址规则 |
| `ts_check.py` | 验收：内核在跑、规则置顶、节点在线（强证据）、代理可用、目标可达——只认手机的真实状态，输出通过/失败表 |
| `route_probe.py` | 分流回归：改动前后各探测约 60 个真实站点，逐域名对比「规则 + 分组」 |
| `clash_api.sh` / `ui_find.py` | 诊断接口与 uiautomator 的薄封装，手册里用 |

```bash
python3 -m unittest discover -s tests        # 66 个测试, 约 9 秒, 不需要手机
```

测试套件用一个**假 adb**（内置一台"虚拟手机"：MagicDNS 应答、按设备路由、被拒绝的端口、一台不应答的设备）驱动所有脚本。生成脚本还拿一份真实机场的 8 KiB 配置验证过：输出与作者手机上实际在跑的配置解析后逐项相同。

## 为什么按设备写规则，而不是整段 /10

常见写法 `IP-CIDR,100.64.0.0/10,Tailscale,no-resolve` 有个坑：**运营商的 CGNAT 也用这个网段**。移动网络下发往 CGNAT 地址的流量会被吸进 Tailscale 而无法送达。逐台列设备的 `/32` 没有副作用；新加入的设备仍然可以用设备名访问，tailnet 变化后重新生成清单即可。两种写法都支持（`--peers` / `--whole-range`），推荐按设备。见 [mihomo#3487](https://github.com/MetaCubeX/mihomo/issues/3487)（内置 tailnet 规则集已在 [#3489](https://github.com/MetaCubeX/mihomo/pull/3489) 提案；合并后手工清单就不需要了）。

## 已知行为（不是故障）

- 从手机 `ping` tailnet 设备**永远不通**——ICMP 不进任何出站，包括 Tailscale（内核日志 `[ICMP] … using DIRECT`）。请用 TCP/UDP 测试。讽刺的是 `ping 设备名` 反而"通"——那个回应是 Clash 伪造的。
- 管理后台里手机多数时候显示**离线**。节点是惰性的：每次重新加载配置都会关掉它，直到下一条发往 tailnet 的流量把它唤醒（一次 DNS 查询就够）。
- 其他设备**连不进手机**（只有出站），Taildrop 不在范围内。
- 覆写里的 DNS 策略在 Clash Meta for Android 里是**全局**的：要设成「不修改」，否则 App 会悄悄替换掉你整个 `dns:` 段——包括 MagicDNS 策略。

给 Agent 执行的完整手册：[docs/REPORT.zh-CN.md](docs/REPORT.zh-CN.md) · [常见问题](docs/FAQ.md) · 英文指南: [docs/AGENT-GUIDE.md](docs/AGENT-GUIDE.md) · English: [README.md](README.md)

## 实测过什么

以下全部在一台真机上验证（一加 PKR110，Android 16，CMFA 2.11.33，未 root，2026-12-07 → 12-09），每条都有命令输出作证——不是抄文档：

- 文件型导入全流程（深链 → 内置文件管理器 → 系统选择器 → 保存），以及改名；URL 型导入也实测过
- 按设备名和按地址访问真实设备：内核日志 `match DomainSuffix(ts.net) using Tailscale` / `match IPCIDR(<ip>/32) using Tailscale`，从手机取到笔记本的真实 SSH banner；对方关闭的端口返回 `connection refused`（= 包已到达）
- 分流回归：**61/61 个域名**与迁移前基线命中完全相同的规则+分组，改成按设备路由之后复测仍然一致
- auth key 静默登录；重新加载后约 3 秒唤醒；清单外的 `100.64/10` 地址走回原规则
- 蜂窝网络：**未测**（测试手机的移动数据是关着的）——这是诚实的空白

## 适用条件

- Clash Meta for Android 2.11.33+，且内核带 `tailscale` 出站（判断方法：导入配置后 `/proxies/Tailscale` 不存在 = 内核不支持）
- Tailscale 账号（自建 Headscale 走 `--control-url` 应该也可以，未测）
- 脚本需要 Python 3.10+（只有 `make_config.py` / `verify_merged.py` 需要 PyYAML）；只有自动化才需要 adb

## 参与贡献 & 安全

欢迎 PR——见 [CONTRIBUTING.md](CONTRIBUTING.md)。发现安全问题？[SECURITY.md](SECURITY.md)。合并后的配置含真实凭据：不要提交、不要粘贴、不要截图。

## 致谢与既有工作

核心做法**不是我们的原创**——它是 mihomo 官方的 [`tailscale` 出站](https://wiki.metacubex.one/config/proxies/tailscale/)，[seewhy 的 FlClash 文章](https://seewhy.me/posts/flclash-android-tailscale)也早已发表了相同的置顶规则。更早的路线：[kxxt 的 root + SOCKS5 方案](https://www.kxxt.dev/blog/clash-for-android-and-tailscale)、[sing-box 的 Tailscale endpoint](https://sing-box.sagernet.org/configuration/endpoint/tailscale)。本仓库增加的是：按设备路由、安卓端的实测经验、以及全套工具。完整对比表见 [docs/REPORT.zh-CN.md · 附录 F](docs/REPORT.zh-CN.md)。

## Star 历史

[![Star History Chart](https://api.star-history.com/svg?repos=QianJinGuo/tailscale-clash-android&type=Date)](https://star-history.com/#QianJinGuo/tailscale-clash-android&Date)

## 许可证

[MIT](LICENSE)

> **给 Agent 的中文指令**：把本文件整份连同你的输入交给 Agent，并在指令里写明「请严格按 `docs/REPORT.zh-CN.md` 执行」。
> 本文件是完整中文手册（原样收录自作者的实施报告），第一部分是方案与实测结果，第二部分是逐步操作，附录 A–F 是配置模板、脚本全文、源码事实、接口速查、验证清单与既有工作对比。
>
> English guide: [AGENT-GUIDE.md](AGENT-GUIDE.md) · 项目主页: [README.zh-CN.md](../README.zh-CN.md)

---
# 手机上 Tailscale 与 Clash Meta（VPN）共存：可复现方案报告

> **一句话**：Android 同一时间只允许一个 VPN。与其让 Tailscale 和 Clash Meta 抢这个位置，不如把 Tailscale 直接「装进」Clash Meta——mihomo 内核原生自带一个 `type: tailscale` 出站。Clash Meta 仍然是手机上唯一的 VPN，科学上网和分流一切照旧，同时还能访问自己的 Tailscale 设备。
>
> **实测环境**：一加 PKR110（Android 16，未 root）· Clash Meta for Android 2.11.33.Meta（内核 mihomo `alpha-ac017cd`）· 2026-12-07 ～ 12-09
>
> **怎么读**：第一部分给所有人看（原理、结果、注意事项）。第二部分是实施手册，可以直接整份交给 Agent 去执行；文中的 6 个脚本在 `scripts/` 目录里，内容也完整收录在附录 B。

---

## 目录

- 第一部分 · 方案报告
  - 1. 结论
  - 2. 为什么以前不行
  - 3. 原理
  - 4. 具体改了什么
  - 5. 实测结果
  - 6. 能做到什么、做不到什么
  - 7. 使用前要知道的 9 件事
  - 8. 这件事是怎么做出来的
- 第二部分 · 实施手册（给 Agent）
  - 0. 给 Agent 的指令（直接复制）
  - 1. 适用条件与需要准备的东西
  - 2. 流程总览
  - 3. 逐步操作（第 0 ～ 7 步）
  - 4. 回滚
  - 5. 排错速查
- 附录 A 配置模板
- 附录 B 脚本全文
- 附录 C Clash Meta for Android 的内部机制（源码 v2.11.33）
- 附录 D 诊断接口速查
- 附录 E 验证状态清单
- 附录 F 参考与前人工作

---

# 第一部分 · 方案报告

## 1. 结论

**可行，已在一台真机上完整实施并通过验收（自动化验收 22 项全过，另做了两轮现场验收）。**

初版上线后，又根据和公开资料的对比做了两处改进：地址规则从「整段」改成「按设备」，配置从订阅型（URL）改成文件型导入。下文描述的都是改进后的做法。

- **改动量很小，而且是「只增不改」**：在现有的 Clash 配置里加 1 个出站节点、1 条置顶的域名规则、每台 tailnet 设备 1 条置顶的地址规则、1 行 DNS 策略；再把 Clash Meta 里的一个开关（覆写里的 DNS 策略）改成「不修改」。原有节点、分组、规则一个字没动。
- **原有体验零变化**：63 个常见站点在改动前后各探测一遍，能对比的 61 个命中的规则和分组逐项相同（整段和按设备两种写法各测了一遍）；DNS 行为不变；代理可用性不变。
- **Tailscale 可用**：手机能通过 MagicDNS 设备名或 `100.x.x.x` 地址访问 tailnet 里的设备。实测从手机取到了另一台电脑上 SSH 服务的真实应答。
- **可回滚**：原配置原样保留，回滚只需点两下。

## 2. 为什么以前不行

Android 的 VPN 服务（VpnService）是独占的：同一时刻只有一个应用能持有 VPN。打开 Tailscale 官方 App——哪怕只是点开图标、界面还显示「未连接」——系统就会收回 Clash Meta 的 VPN，Clash 随即停止。实测 2 次，次次如此。

所以「共存」只有一条路：**只留一个 VPN 应用，把另一种能力做进它里面。**

## 3. 原理

mihomo（Clash Meta 的内核）原生支持一种 `type: tailscale` 的出站节点。它在内核里内嵌了一个用户态的 Tailscale（tsnet），对 Clash 来说它就是一个普通节点，和机场节点并列存在。

```
手机 (系统里只有一个 VPN: Clash Meta)
│
│  所有流量先进入 Clash Meta 的内核 (mihomo)
▼
┌─────────────── 规则匹配 ───────────────┐
│  *.ts.net            → Tailscale 节点  │ ← 新增, 置顶
│  各台设备的地址      → Tailscale 节点  │ ← 新增, 置顶
│  其余规则            → 原样不变        │
└──────┬──────────────┬──────────────┬───┘
       ▼              ▼              ▼
   Tailscale 出站   原有分组/节点    DIRECT
   (内核内嵌 tsnet)  (机场, 不变)    (不变)
       │              │              │
       ▼              ▼              ▼
  tailnet 里的设备   互联网         国内/局域网
```

五个要点：

1. **它是出站节点，不是第二个 VPN。** 没有 TUN 网卡之争，系统眼里始终只有 Clash Meta 一个 VPN。
2. **不需要 root，也不需要手机内核的任何额外支持。** WireGuard 加密、NAT 穿透、中继、MagicDNS 全部是 mihomo 核心库里的用户态实现（tsnet）。它用到的唯一系统接口，就是 Clash Meta 本来就在用的那条 VPN 通道。实测机未 root，系统里也只有 Clash Meta 自己的一张 TUN 网卡。
3. **惰性启动。** 内核不会在加载配置时就启动 Tailscale，而是等第一条指向它的流量到来时才启动并登录。所以第一次访问会慢一点；之后它一直在后台，直到 Clash 重新加载配置（见第 7 节第 9 条）。
4. **这几条规则必须排在所有规则之前。** Tailscale 的地址段 `100.64.0.0/10` 在大多数规则集里被归为「局域网/保留地址」，不置顶的话会先被原来的规则送去直连，永远到不了 Tailscale。
5. **地址规则按设备写，不写整段。** 常见的写法是把整个 `100.64.0.0/10` 都送给 Tailscale。但运营商的 CGNAT 也用这个网段，移动网络下发往这类地址的流量会被送进 Tailscale 而无法送达。逐台列出设备的地址就没有这个问题；新加入的设备仍然可以用设备名访问，需要按地址访问时再补一条。两种写法的对比见手册第 2 步。

## 4. 具体改了什么

```yaml
proxies:
  # ……原有节点一个不动……
  - name: Tailscale
    type: tailscale
    hostname: my-phone-clash       # 在 Tailscale 管理后台显示的设备名
    auth-key: tskey-auth-xxxxxxxx  # 在 Tailscale 后台生成; 也可以不写, 改用日志里的登录链接
    udp: true
    accept-routes: false           # 不接收子网路由; 要访问远程局域网时改成 true

rules:
  - DOMAIN-SUFFIX,ts.net,Tailscale                    # 新增: Tailscale 的设备域名
  - IP-CIDR,100.101.102.103/32,Tailscale,no-resolve   # 新增: tailnet 里每台设备一条
  # ……每台设备一条 /32, 用 peer_rules.py 生成……
  # ……原有规则原样保留, 顺序不变……

dns:
  nameserver-policy:
    '+.ts.net': 'tailscale://Tailscale'          # 新增: 让 Clash 自己的 DNS 也能解析 tailnet 里的设备名
```

逐项解释：

| 写法 | 为什么 |
|---|---|
| `type: tailscale` + `hostname` | mihomo 官方出站类型（[文档](https://wiki.metacubex.one/config/proxies/tailscale/)）。`hostname` 就是在 Tailscale 后台看到的机器名，会变成 `my-phone-clash.<你的 tailnet>.ts.net`。 |
| `auth-key` | 用密钥登录是**静默**的，日志里不会出现任何登录横幅。不写的话，首次启动时内核日志里会打印一个登录链接。 |
| `udp: true` | 默认是 `false`；不开的话走 Tailscale 的 UDP 业务不可用。 |
| `no-resolve` | 加在 IP 规则上，避免每个域名连接走到这条规则时都多触发一次 DNS 解析。 |
| 每台设备一条 `/32` | 不写整段 `100.64.0.0/10`，是为了不把运营商 CGNAT 的流量也送进 Tailscale。设备清单变化后，用 `peer_rules.py` 重新生成这几行。 |
| `nameserver-policy` | 按域名访问时，其实是「域名规则 + Tailscale 出站自己解析」在工作；这一行是让 Clash 的 DNS 模块也认识 `*.ts.net`，验收探测和某些不经过 fake-ip 的场景要靠它。 |

**只加这些就够了吗？** 对这台手机来说还差一步。Clash Meta for Android（下面简称 CMFA）有一个「覆写」机制，会在加载配置时改写它。实测机的覆写里 DNS 策略是「使用内置」，意思是**配置里自己的 `dns` 段会被整个换成 App 的内置 DNS**——那么上面那一行 `nameserver-policy` 就被丢掉了。所以还需要把覆写里的 DNS 策略改成「不修改」。这一步因人而异，手册第 4 步有判断方法。

## 5. 实测结果

| 检查项 | 结果 |
|---|---|
| Tailscale 节点登录 | 静默登录成功，设备出现在 Tailscale 管理后台 |
| 按设备名访问（MagicDNS） | 内核日志 `match DomainSuffix(ts.net) using Tailscale`，取到目标电脑 SSH 服务的真实版本应答 |
| 按 `100.x.x.x` 地址访问 | 内核日志 `match IPCIDR(<设备地址>/32) using Tailscale`，同样取到应答 |
| 目标设备上关闭的端口 | 返回 connection refused——说明数据包已经穿过 tailnet 到达对方 |
| 代理可用 | `generate_204` 返回 204；国内直连出口与改动前一致 |
| 分流回归 | 63 个站点，61 个改动前后可比，命中的规则 + 分组 **61/61 相同**；改成按设备路由之后又测了一遍，结果一样 |
| DNS | 仍是 fake-ip 模式、网段不变 |
| 连接耗时 | X 的新连接中位数 0.69 秒（改动前 0.70 秒），无变化 |
| 改进后的两轮现场验收 | 以上各项重新跑了一遍，全部通过 |
| 不在设备清单里的 `100.64/10` 地址 | 走回原来的规则（`lancidr → DIRECT`），不再被送进 Tailscale |
| 配置类型 | 文件型，通过 App 的「导入」写入，不是订阅型 |

自动化验收共 22 项检查，全部由命令读取手机的真实状态来判定，22 项全过。改进之后又用 `ts_check.py` 做了两轮验收（按设备名、按设备地址），都是 7 项全过。

## 6. 能做到什么、做不到什么

| 能做到 | 做不到 |
|---|---|
| 手机主动访问 tailnet 里其他设备的任意端口（SSH、网页、数据库……） | **其他设备反向访问手机**（它是出站节点，没有入站） |
| 用设备名访问所有设备，或用 `100.x.x.x` 访问清单里的设备 | Taildrop（没有验证过，也不在本方案的范围内）；新加入的设备要按地址访问，得先补一条规则 |
| 科学上网和访问内网设备同时进行，互不影响 | 子网路由（`accept-routes: true`）和出口节点（`exit-node`）：功能上有，本文没有测试 |
| 保留原有的全部分流规则、分组、节点选择 | 在这一步就假定换一台手机、换一个版本也成立 |

## 7. 使用前要知道的 9 件事

1. **登录后去后台关掉这台设备的密钥过期。** 用 auth key 登录的设备，密钥默认会按 tailnet 的策略过期，到期后节点会掉线。在 `login.tailscale.com/admin/machines` 里找到它，选「Disable key expiry」。这是一次性操作。
2. **不要再打开 Tailscale 官方 App。** 它一启动就会把 Clash 的 VPN 挤掉。不卸载也可以，但别点开。
3. **覆写里的 DNS 策略是全局的。** 改成「不修改」后，手机上**其他**配置也会开始使用它们自己 `dns` 段里的设置。只影响 DNS 来源，不影响节点和规则；介意的话回滚时改回去即可。
4. **移动网络下没有测试数据。** 实测手机的移动数据是关着的，所以没能在蜂窝网络下验证；长时间运行的稳定性和耗电也没有数据。本文用「按设备」的地址规则，已经避开了整段写法的 CGNAT 副作用（见第 3 节第 5 条），但蜂窝网络下的实际表现仍然未知。另外，实测时手机完全断网过约两分钟：没有网络时 Clash Meta 会停下内核；网络回来后内核没有马上恢复，重新打开一次 App 之后随即恢复。
5. **合并后的配置是敏感文件。** 它包含机场节点的密码和你的 Tailscale 密钥，不要发给别人，不要上传到任何地方。
6. **Clash Meta 升级不影响这套设置。** 配置、覆写、Tailscale 的登录身份都是用户数据，只要不卸载、不清除数据就在。只有 mihomo 未来移除这个出站类型时才需要重新评估，目前没有任何这种迹象。
7. **只在一台手机、一个 CMFA 版本上验证过。** 换设备、换版本时请按手册的验收步骤重新确认，不要直接假定成立。
8. **在手机上 `ping` tailnet 里的设备永远不通，这是正常的。** ping 用的是 ICMP，而 Clash 的规则和出站（包括 Tailscale 出站）只承载 TCP/UDP 连接。内核对 ICMP 是自己处理的：一律从真实网络直接发出去（日志里是 `[ICMP] … using DIRECT`），遇到 fake-ip 地址就自己伪造一个回应。所以 `ping 100.x.x.x` 实际发到了手机所在的 Wi-Fi 里，不会有回音。测连通性请用 TCP/UDP：SSH、网页，或者手册里的 `ts_check.py`。反过来，从别的设备 `ping` 手机是可以的。
9. **Tailscale 管理后台里，这台手机多数时候显示离线，这也是正常的。** 节点是惰性启动的，而且每次 Clash 重新加载配置（切换配置、修改覆写、停止再启动 Clash、手机重启）之后都会被关闭，直到手机上出现第一条发往 tailnet 的流量才重新启动。所以灰点和「Last seen」不代表出了问题。节点一旦启动就会自己保持在线，直到下一次重新加载。重新加载后的第一次访问会多花两三秒，个别情况下第一次请求会失败，重试即可。

## 8. 这件事是怎么做出来的

整套方案由 Agent 工作流自动实施，人只负责提供密钥和两次解锁手机。流程是：

1. **先读源码再动手。** 逐文件核对了 CMFA v2.11.33 的加载流程，弄清了覆写是全局的、DNS 三种策略各自做了什么、深链导入到底发生了什么。后面所有判断都建立在这些事实上，而不是猜测。
2. **只增不改，并用脚本证明。** 配置由工程师角色生成，再用一个静态检查脚本逐项对比原始配置：原有节点逐个相等、原有规则逐条相等、分组和规则集相等、除了允许的字段外一个顶层字段都没变。
3. **两位独立评审。** 一位看运行时正确性，一位看回归风险和安全。
4. **手机上的状态只认命令。** 每一步之后都通过诊断接口读取真实状态，不靠截图猜测，也不靠口头声称。
5. **先备好回滚，再动手机。** 原配置原样保留，任何一步不对都可以退回。

过程中踩过的坑都写进了手册的排错速查表，比如：规则类型在接口里是全大写的 `IPCIDR`，一次大小写误判让脚本把加载成功的配置错误回滚了；又比如 53 端口会被 CMFA 的 DNS 劫持截走，用它做的自检永远无效。这些都是别人重复这条路时会遇到的。

初版完成后又做过一轮「和公开实现逐项对比」，由此改了两处：地址规则改成按设备，避开整段写法的副作用；配置改成文件型导入。两处都重新做了验收。

---

# 第二部分 · 实施手册（给 Agent）

## 0. 给 Agent 的指令（直接复制）

把下面这段话和整份文件一起交给 Agent：

```text
我要在 Android 手机上让 Tailscale 和 Clash Meta for Android（CMFA）共存。
请严格按我给你的《手机上 Tailscale 与 Clash Meta 共存：可复现方案报告》第二部分执行。

规则：
1. 先通读报告全文再开始。凡是标了「未验证」「源码推导」的路径，使用前先告诉我并征得我的同意。
2. 我会提供：原始 Clash 配置（YAML 文件或订阅地址）、Tailscale 的 auth key（或选择登录链接方式）、
   新设备名、一台用于验收的 tailnet 设备。缺哪样你就问我，不要自己编。
3. 动手改手机之前，先把你要做的每一步和回滚办法列出来给我确认。过程中遇到报告没有覆盖的情况、
   报错、锁屏、看不懂的界面，停下来问我。不要猜，也不要假装成功。
4. 每一步之后都用报告里的脚本和命令读取手机的真实状态来确认。不要根据截图猜，也不要用口头结论代替。
5. 红线：
   - 不要打开 Tailscale 官方 App（它会挤掉 Clash 的 VPN）。
   - 不要删除或修改我原有的配置；不要清除 CMFA 的数据或卸载它；不要重启手机。
   - 不要点覆写页右上角的重置图标。
   - 不要执行 adb kill-server。
   - 不要在 CMFA 里选择任何分享目标（会把含密码的配置发出去）。
   - 不要把配置内容、节点信息、密钥写进你的回复，或写进任何会留下的文件。
6. 交付给我：验收脚本的完整输出（打码后）、你改了哪些东西、回滚步骤，以及我没让你做但你认为我应该知道的事。
```

## 1. 适用条件与需要准备的东西

**适用条件**

| 条件 | 说明 |
|---|---|
| Android 手机 + Clash Meta for Android | 实测版本 2.11.33.Meta，内核 `alpha-ac017cd`。更早的版本没有测过；导入后如果 `/proxies/Tailscale` 不存在，说明内核不支持这个出站类型。不需要 root，也不需要手机内核支持 WireGuard：Tailscale 是 mihomo 核心里自带的用户态实现。 |
| Tailscale 账号和一个 tailnet | 在 [login.tailscale.com](https://login.tailscale.com) 注册。自建 Headscale 也可以（要加 `control-url`，未测试）。 |
| tailnet 里至少一台在线设备 | 用来验收。没有也能做，只是验证不到「真的连上了」。 |
| 一台电脑 + USB 数据线 + adb | Agent 自动操作的途径。需要打开手机的 USB 调试并在手机上授权。人工照做可以不用 adb，见第 3 步的方式 C。 |
| CMFA 的「外部控制」已配置 | Agent 靠它读取手机的真实状态。在 CMFA 的「设置 → 覆写」里把 External Controller 设为 `127.0.0.1:9090`，并设一个 Secret。 |

**电脑上需要的工具**：adb（Android 平台工具）；python3（用标准库就够了，4 个脚本都只用标准库）；`verify_merged.py` 另外需要 PyYAML（用 `uv run --with pyyaml` 运行最省事）。

**需要向用户收集的输入**

| 输入 | 说明 |
|---|---|
| 原始 Clash 配置（YAML） | 手机上**正在用的那一份**。文件或订阅地址都可以。 |
| auth key | 在 `login.tailscale.com/admin/settings/keys` 生成。不要勾选 ephemeral（临时节点）。 |
| 新设备名 | 小写字母、数字、连字符，例如 `my-phone-clash`。 |
| 验收设备 | tailnet 里一台在线设备的 MagicDNS 名（如 `my-laptop.example.ts.net`）或 `100.x.x.x` 地址。 |
| tailnet 域名（可选） | 如 `example.ts.net`。提供后「节点已上线」能得到强证据。 |
| 外部控制的 Secret | 就是上面设在覆写里的那个。 |

**关于 auth key 的重要提示**：auth key 只在**第一次**登录时被使用。设备上线后，它自己的密钥会按 tailnet 的策略过期。实施完成后要提醒用户到 `login.tailscale.com/admin/machines` 关掉这台设备的密钥过期。

**关于 adb 的两条经验**（都是踩出来的）：

- **不要执行 `adb kill-server`。** 重启后的 adb 服务会生成新密钥，手机必须重新授权，否则会卡在 unauthorized。手机断开时先用 `adb devices` 确认状态，再如实告诉用户。
- **在一条 `adb shell` 命令里启动后台进程时，必须把它的输出重定向到文件**，否则这条命令永远不会返回。

## 2. 流程总览

| 步骤 | 做什么 | 怎么确认做对了 |
|---|---|---|
| 0 | 连接手机，记录改动前的基线 | `/version` 有应答；基线文件已保存 |
| 1 | 拿到并核对原始配置 | 规则条数、分组名能和手机上对上 |
| 2 | 生成合并配置（只增不改） | `verify_merged.py` 输出 OK |
| 3 | 导入手机并激活 | `/proxies/Tailscale` 存在；`/rules` 第 1 条是域名规则，后面跟着设备地址规则 |
| 4 | 让配置里的 DNS 生效（覆写里的 DNS 策略） | 用户界面里是「不修改」 |
| 5 | 恢复各分组的节点选择 | `/proxies/<分组名>` 的 `now` 和基线一致 |
| 6 | 让 Tailscale 节点启动并登录 | `*.ts.net` 查询得到 MagicDNS 的应答；管理后台出现新设备 |
| 7 | 验收 | `ts_check.py` 全部通过；`route_probe.py compare` 没有差异 |

先说明一个贯穿全程的事实：**CMFA 的覆写是全局的**（所有配置共用一份），其中 DNS 策略决定了配置里自己的 `dns` 段会不会被替换。详见附录 C。

## 3. 逐步操作

下面命令里的 `<serial>` 是 adb 序列号（`adb devices` 里看），`<密钥>` 是外部控制的 Secret。`scripts/` 里的脚本都用环境变量 `CLASH_SERIAL`、`CLASH_SECRET` 读取它们，不会把密钥打印出来。

```bash
export CLASH_SERIAL=<serial>
export CLASH_SECRET=<密钥>
adb devices                      # 设备状态应为 device; unauthorized 就请用户在手机上点允许
./scripts/clash_api.sh /version  # 应输出 {"meta":true,"version":"..."}
```

### 第 0 步 · 连接手机，记录基线（只读）

任何改动之前，先把「现在的样子」记下来，后面用来对比。

```bash
./scripts/clash_api.sh /configs          # 记下 mode、mixed-port、ipv6、tcp-concurrent、unified-delay、sniffing
./scripts/clash_api.sh /proxies          # 记下每个分组的当前选择 (now) 和成员数
./scripts/clash_api.sh /rules            # 记下规则条数
./scripts/route_probe.py run --out before.txt
```

`before.txt` 是 60 多个常见站点当前的分流结果。顺带看一眼覆写里的 DNS 策略现在是什么（CMFA → 设置 → 覆写 → DNS 下面的「策略」），记下来，第 4 步要用。

### 第 1 步 · 拿到并核对原始配置

**怎么拿**，按优先级：

1. 用户直接给 YAML 文件。
2. 用户给订阅地址：`curl -sL -A "clash.meta" "<订阅地址>" -o original.yaml`，然后确认文件里有 `proxies:` 或 `proxy-providers:`（是 Clash 配置，而不是一串节点链接）。
3. 从 CMFA 里拿（按源码推导，没有实测）：文件型配置 → 卡片菜单 → 编辑 → 「浏览文件」→ 文件菜单里的「导出」；URL 型配置 → 卡片菜单 → 编辑，属性页里能看到订阅地址。

**核对它是不是手机上正在用的那份**：

```bash
./scripts/clash_api.sh /rules
```

规则的条数、第一条和最后一条的内容，应该和 YAML 文件里的 `rules` 对得上；`/proxies` 里各分组的成员数也应和文件一致。对不上就说明拿到的不是现用配置，先问用户，不要继续。

这份文件含有机场节点的密码。不要打印它的内容，不要把它发到任何地方。

### 第 2 步 · 生成合并配置（只增不改）

以原始配置为基础，只做下面四类改动。完整模板见附录 A。

1. **追加一个出站节点**（放在 `proxies` 末尾）：

   ```yaml
     - name: Tailscale
       type: tailscale
       hostname: <新设备名>
       auth-key: <auth key>
       udp: true
       accept-routes: false
   ```

2. **在最前面插入规则**：一条域名规则，后面跟地址规则。

   ```yaml
     - DOMAIN-SUFFIX,ts.net,Tailscale                     # 所有设备都靠它按设备名访问
     - IP-CIDR,100.101.102.103/32,Tailscale,no-resolve   # 之后每台设备一条
   ```

   地址规则有两种写法，**推荐按设备**：

   | 写法 | 规则长什么样 | 好处 | 代价 |
   |---|---|---|---|
   | **按设备**（推荐，实测采用） | tailnet 里每台设备一条 `/32` | 不影响运营商 CGNAT 的地址 | 设备清单变化后要重新生成；新设备在补规则之前只能按设备名访问 |
   | 整段 | 一条 `IP-CIDR,100.64.0.0/10,Tailscale,no-resolve` | 一劳永逸 | 移动网络下发往运营商 CGNAT 地址的流量会被送进 Tailscale，无法送达 |

   按设备的地址清单，在一台已经加入 tailnet 的电脑上生成：

   ```bash
   python3 scripts/peer_rules.py --ips peers.txt     # 地址清单, 下一步校验要用
   python3 scripts/peer_rules.py --local-api         # 打印规则片段, 贴到配置里
   ```

   最后可以再加一条 `IP-CIDR,100.100.100.100/32,Tailscale,no-resolve`（Tailscale 的本地接口地址，没有副作用）。

3. **处理 `dns` 段**。按实际情况三选一：

   | 原始配置的 `dns` 段 | 怎么做 |
   |---|---|
   | 有，而且 `enable: true`（它本来就生效） | 保持不动，只在 `nameserver-policy` 里加一行 `'+.ts.net': 'tailscale://Tailscale'`。 |
   | 有，但 `enable: false` 或没写 | 在 CMFA 上它其实一直没生效（被内置 DNS 整段替换）。把 `dns` 段改写成附录 A.2 的「内置 DNS 等价写法 + Tailscale 策略」。这是实测采用的做法，分流回归证明行为没有变化。 |
   | 没有 `dns` 段 | 同上一行。因为 `enable` 不为 true 时，CMFA 会用内置 DNS 整段替换，那一行策略会丢。 |

   「Tailscale 出站」这个节点名如果和用户现有的节点或分组重名，换一个名字，把这些规则和策略里的 `Tailscale` 一起改掉（下文都用 `Tailscale` 举例）。

4. **其余一切不动。** 节点、分组、规则、规则集、其他顶层字段，保持原样。不要往配置里写 `external-controller`（会被 CMFA 清空，写了也没有用）。

建议用程序读写 YAML，而不是手工编辑，改完立刻跑静态检查：

```bash
uv run --with pyyaml scripts/verify_merged.py original.yaml merged.yaml \
     --expect-key key.txt --allow-dns-replace --peers peers.txt
```

- `--expect-key key.txt`：`key.txt` 里只放 auth key 一行。它会检查节点里写的确实是这把密钥。选择登录链接方式（不写 auth-key）时改用 `--expect-no-key`。
- `--allow-dns-replace`：按上表第二、三行改写了 `dns` 段时需要。
- `--peers peers.txt`：地址规则按设备写时要给，文件是上一步生成的地址清单。用整段写法则不要给这个参数。
- 如果你还把别的字段写进了配置（例如把当前靠覆写生效的 `tcp-concurrent`、`sniffer.enable` 固化进去），加 `--allow-top tcp-concurrent,sniffer`。没有额外需要就不要加，保持最小改动。

**输出第一行是 `OK` 才算通过**，否则按列出的「问题」逐条修正。这个脚本永远不会输出任何密钥。它检查的内容：有且只有一个 Tailscale 节点；域名规则在最前，地址规则是清单里每台设备一条（或整段一条），原有规则逐条相同；原有节点逐个相等、只多出一个；分组和规则集相等；`dns` 段有 `+.ts.net` 策略且 `enable: true`；其余顶层字段一个都没变。

**改动前先向用户确认**：要改的内容、回滚办法（见第 4 节）、以及你对 `dns` 段的判断依据。

### 第 3 步 · 导入手机并激活

方式 A 和方式 B 都实测走通过。**推荐方式 A**，它得到的是一份普通的文件型配置；方式 B 步骤最少，但得到的是订阅型（URL 型）配置。方式 C 不用电脑。

#### 方式 A · 文件型导入（实测通过，推荐）

先用深链新建一份文件型的草稿，再把配置内容「导入」进去。

```bash
# 1) 把配置放到手机的下载目录, 并让媒体库登记它 (否则系统选择器里可能看不到)
adb -s <serial> push merged.yaml /sdcard/Download/merged.yaml
adb -s <serial> shell "content call --uri content://media/external/file --method scan_file --arg /storage/emulated/0/Download/merged.yaml"

# 2) 用深链打开新配置的属性页 (type=file; url 是必填参数, 但文件型配置不会用到它)
adb -s <serial> shell "am start -a android.intent.action.VIEW -d 'clash://install-config?url=http%3A%2F%2F127.0.0.1%3A8765%2Fmerged.yaml&type=file&name=TS-Clash'"
```

然后在手机上依次操作（实测的点击顺序，v2.11.33 中文界面）：

1. 在属性页上点**「浏览文件」**。
2. 点 `配置文件.yaml`（显示 0 Bytes）右侧的 **⋮**，再点**「导入」**。
3. 在系统文件选择器里找到并点选刚才放入的文件。实测机的选择器里，「下载」入口只显示媒体库登记过的文件，而且刷新不及时；更可靠的办法是点左上角的「显示根目录」，选手机自己（内部存储），再进 `Download` 目录。
4. 回到文件列表，`配置文件.yaml` 的大小应该变成配置文件的大小。点左上角返回属性页。
5. 点右上角的**「保存」**。会有一小段「正在下载外部资源」的进度，结束后回到主界面，正在运行的配置不会被打断。
6. 进入「配置」页，**点这张新卡片**，激活它。

每一步之后都用 `ui_find.py` 或截图核对画面。导入完成后，把手机下载目录里的那份配置删掉——它含有节点密码和 Tailscale 密钥：

```bash
adb -s <serial> shell rm /sdcard/Download/merged.yaml
```

想改配置的名称：卡片右侧 **⋮** →「编辑」→ 点「名称」右边的铅笔图标 → 修改 →「确认」→ 属性页右上角「保存」。这一步也是实测的。

#### 方式 B · URL 型导入（实测通过，步骤最少）

原理：电脑上起一个只监听本机的网页服务，用 adb 把手机的端口反向映射到电脑，再用深链让 App 直接下载。全程走 USB，文件不会离开电脑。

```bash
mkdir -p /tmp/ts-share && cp merged.yaml /tmp/ts-share/profile.yaml
(cd /tmp/ts-share && python3 -m http.server 8765 --bind 127.0.0.1)   # 让它一直运行
adb -s <serial> reverse tcp:8765 tcp:8765
adb -s <serial> shell "curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8765/profile.yaml"   # 应输出 200
adb -s <serial> shell "am start -a android.intent.action.VIEW -d 'clash://install-config?url=http%3A%2F%2F127.0.0.1%3A8765%2Fprofile.yaml&type=url&name=TS-Clash'"
```

手机上会直接打开新配置的属性页，名称已经填好。点右上角**「保存」**，再到「配置」页点新卡片激活。

这样导入的是 **URL 型（订阅型）配置**，有两个后果：地址在导入完成后就失效了，以后不要点它的「更新」（会失败，但不会损坏现有配置）；属性页里改不了配置的类型。实测机最初就是这样导入的，后来改成了方式 A。不要带 `update-interval` 参数，否则手机会定时去重新下载。导入完成后停掉网页服务，并执行 `adb -s <serial> reverse --remove tcp:8765`。

#### 方式 C · 完全在 App 里操作（不用电脑）

把合并后的配置存到手机上，然后：配置页右上角「＋」→ 文件 → 输入名称 → 在属性页点「浏览文件」→ 按方式 A 的第 2～5 步导入。「＋ → 文件」这个入口是按源码推导的，没有单独验证；后面的导入步骤和方式 A 相同。

**两条安全提醒**：

- 新建的文件型草稿里只有一个 **0 字节的占位文件**。不先导入内容就直接点「保存」，会报「profile does not contain proxies or proxy-providers」。
- 在这个版本里，删除配置**没有二次确认**，点了菜单里的「删除」就立刻删除。Agent 操作配置列表时，每点一下之前都要先用 `ui_find.py` 确认点的到底是哪张卡片。有一个可靠的旁证：只有 URL 型配置的菜单里才有「更新」这一项。

**激活后立即用命令确认**：

```bash
./scripts/clash_api.sh /proxies/Tailscale   # type 应为 Tailscale
./scripts/clash_api.sh /rules                # 第 1 条 DomainSuffix ts.net; 后面是设备地址规则 (每台一条 /32), 或者一条 100.64.0.0/10
./scripts/clash_api.sh /providers/rules      # 远程规则集 (vehicleType 为 HTTP) 的 ruleCount 都应大于 0
```

新配置第一次加载时，所有远程规则集都要重新下载，可能要半分钟以上。某个规则集的 `ruleCount` 还是 0，就重新下载它：`CLASH_METHOD=PUT ./scripts/clash_api.sh '/providers/rules/<名字>'`。

### 第 4 步 · 让配置里的 DNS 生效

位置：CMFA → 设置 → 覆写 → DNS 下面的「策略」（英文界面里对应 Settings → Override → DNS → Strategy）。三个选项的含义（源码 v2.11.33）：

| 选项 | 实际效果 |
|---|---|
| 不修改（默认值） | 不动配置里的 `dns` 段。 |
| 强制启用 | 只把 `dns.enable` 设为 true，其余不动。 |
| 使用内置 | 把 `dns.enable` 设为 false，随后**整个 `dns` 段被替换成 App 的内置 DNS**。 |

判断方法：

- 如果原来是「不修改」或「强制启用」：什么都不用改。你在第 2 步里已经保证了 `dns.enable: true` 和那一行策略。
- 如果原来是「使用内置」（实测机的情况）：改成「不修改」。改完离开这个页面，当前配置会自动重新加载。

**改之前一定告诉用户这是全局设置**：改了以后，其他配置也会开始使用它们自己 `dns` 段里的设置。

**不要点覆写页右上角的重置图标**，它会清空所有覆写，外部控制也会跟着失效。

### 第 5 步 · 恢复各分组的节点选择

新导入的配置没有任何已保存的选择，每个分组都会落在第一个成员上。CMFA 的分组选择是**按配置分别保存**的，而且只能通过在界面上点一次来保存——用接口改的只是运行期的临时值，重新加载就丢。

做法：CMFA → 代理 → 点分组标签 → 点用户原来选的那个节点。逐个分组做一遍。然后确认：

```bash
./scripts/clash_api.sh '/proxies/<分组名>'   # now 应和第 0 步记下的一致
```

代理页的节点列表是自绘控件，不在界面树里，要用截图找高亮行。每次点击之后截图核实，不要连续盲点。

### 第 6 步 · 让 Tailscale 节点启动并登录

Tailscale 出站是惰性启动的，需要一条流量去触发它。最方便的触发方式是一次 `*.ts.net` 的 DNS 查询：

```bash
./scripts/clash_api.sh '/dns/query?name=probe-check.<tailnet域名>&type=A'
```

第一次可能要等十几秒，也可能超时。隔几秒重试，最多三次。拿到下面两种应答之一，就说明节点已经启动并登录：

- 真实的设备名解析出了 `100.x.x.x`；
- 一个 tailnet 里不存在的名字（如 `probe-check.<tailnet域名>`）返回 NXDOMAIN，并且应答里的 SOA 记录属于你自己的 tailnet 域名。

不要用 `probe-check.ts.net` 这种不带 tailnet 域名的名字做强证据：它得到的 NXDOMAIN 也可能来自公共 DNS。

**节点什么时候会停**（实测）：Clash 每次重新加载配置，这个出站都会被关闭，节点随即从 tailnet 离线（管理后台显示灰点，别的设备 `tailscale ping` 它也没有回应），直到手机上再出现一条发往 tailnet 的流量。用上面的查询唤醒即可，大约两三秒进入运行状态。唤醒用的那一次查询本身可能失败（节点还没拿到 DNS 配置时返回 SERVFAIL），不代表有问题。

如果希望节点在每次重新加载后自动恢复在线，有一个没有测试过的思路：把它放进一个 `lazy: false`、带 `interval` 的测速分组，让内核定期探测它；探测地址可以用 `http://100.100.100.100/`（节点自己的本地接口，不产生 tailnet 流量）。这会改动分组，也会带来周期性的唤醒，采用前先和用户确认。

**登录是静默的**。用 auth-key 时，日志里没有「To authenticate」横幅，也没有设备名。确认设备上线有两个办法：

1. 请用户打开 `login.tailscale.com/admin/machines`，看新设备名是否出现。
2. 如果用户给了验收设备名，它解析出 `100.x.x.x` 就是强证据。

没有写 auth-key 时，内嵌的 Tailscale 会在日志里打印一个登录链接，需要用户在浏览器里打开授权。按文档和源码，可以用下面的命令把它找出来（**这一种登录方式没有实测**，命令也未经实际验证）：

```bash
adb -s <serial> shell "curl -s -N -m 60 -H 'Authorization: Bearer <密钥>' '127.0.0.1:9090/logs?level=debug'" | grep -o 'https://login[^"\\]*'
```

### 第 7 步 · 验收

```bash
python3 scripts/ts_check.py <验收设备的名字或地址>
./scripts/route_probe.py run --out after.txt
python3 scripts/route_probe.py compare before.txt after.txt
./scripts/clash_api.sh /configs
```

三个脚本都是只读的。验收通过的标志：

1. `ts_check.py` 输出的每一项都是 `[通过]`，最后一行是 `0 项失败`。它检查：内核在运行、Tailscale 出站存在、域名规则和地址规则在最前、远程规则集已下载、节点已启动并登录、代理可用、验收设备可达。
2. `route_probe.py compare` 输出 `0 个不一致`。只出现在一边的域名（当时没连上）可以忽略，但两边都有的必须一致。
3. `/configs` 里的 `mode`、`mixed-port`、`ipv6`、`tcp-concurrent`、`unified-delay`、`sniffing` 和第 0 步记下的一致。

`ts_check.py` 正常通过时的输出长这样（设备和地址已打码）：

```text
[通过] Clash 内核在运行 — alpha-ac017cd-cmfa-2.11.33.meta
[通过] 配置里有 Tailscale 出站 — type=Tailscale, udp=True
[通过] Tailscale 规则排在最前 — 共 31 条; 第 1 条 DomainSuffix ts.net -> Tailscale; 地址规则: 按设备, 8 条 /32
[通过] 远程规则集已下载 — 7 个都非空
[通过] Tailscale 节点已启动并登录 — my-laptop.example.ts.net 解析得到 100.x.y.z: 应答来自 Tailscale 的 MagicDNS
[通过] 代理可用 — https://www.gstatic.com/generate_204 -> HTTP 204
[通过] 目标 my-laptop.example.ts.net:22 可达 — 内核日志: [TCP] 172.19.0.1:49540 --> my-laptop.example.ts.net:22 match DomainSuffix(ts.net) using Tailscale
[信息] mode=rule sniffing=True tcp-concurrent=True
[信息] www.google.com 在手机上解析到 28.0.0.12 (28.x 开头 = 仍是 fake-ip)
汇总: 7 项通过, 0 项失败, 0 项跳过
```

目标设备上没有开 22 端口也没有关系。只要内核日志里出现 `dial Tailscale ... connection refused`，就说明数据包已经到达对方，脚本同样判为可达。如果地址规则是按设备写的，而验收目标是一个不在清单里的地址，脚本会提醒你改用设备名访问。

最后提醒用户两件事：到 Tailscale 后台关掉新设备的密钥过期；不要再打开 Tailscale 官方 App。

## 4. 回滚

原配置从头到尾没有动过，回滚只有两步：

1. 在 CMFA 的配置页点原来的配置卡片，激活它。
2. 如果第 4 步改过覆写里的 DNS 策略，把它改回原来的值（实测机是「使用内置」）。

确认回滚成功：

```bash
./scripts/clash_api.sh /rules            # 条数回到原来的数字
./scripts/clash_api.sh /proxies/Tailscale # 应返回 not found
./scripts/ts_check.py                     # 「Tailscale 出站」一项失败是正常的, 其余应通过
```

新导入的那份配置可以留着备查，也可以删掉。删的时候注意：**没有二次确认**。Tailscale 的登录身份保存在内核目录里，不随配置删除，以后重新导入同一份配置不需要重新登录。

回滚之后代理恢复正常，但 Tailscale 访问没有了。

## 5. 排错速查

| 现象 | 多半是 | 怎么办 |
|---|---|---|
| `/version` 没有应答 | Clash 没在运行，或外部控制没配好 | 在主界面启动 Clash；检查覆写里的 External Controller 和 Secret |
| `/proxies/Tailscale` 不存在 | 配置没激活；或内核不支持这个出站类型 | 确认新卡片已激活；查看内核日志里有没有不认识的节点类型 |
| 点「保存」时报 profile does not contain proxies | 文件型草稿里只有 0 字节的占位文件 | 先在「浏览文件」里导入内容（方式 A 的第 2～4 步），或改用方式 B |
| 访问某台设备的 `100.x` 地址走了 DIRECT | 规则没有排在最前；或者这台设备不在按设备的地址规则里 | 用 `/rules` 看最前面的规则；不在清单里就补一条，或改用设备名访问 |
| 系统文件选择器里找不到刚放进去的配置文件 | 「下载」入口只显示媒体库登记过的文件 | 按方式 A 第 1 步让媒体库登记；或者在选择器里从手机的内部存储进入 `Download` 目录 |
| 手机完全没有网络之后，`/version` 没有应答 | 没有网络时 Clash Meta 会停下内核 | 网络恢复后打开一次 Clash Meta，再用 `/version` 确认。**关 Wi-Fi 之前，先确认手机的移动数据是开着的** |
| `*.ts.net` 查询始终没有应答 | 节点还没起来；或 DNS 策略仍是「使用内置」；或手机到 Tailscale 控制服务器不通 | 隔几秒重试；改成「不修改」；试试在节点上加 `dialer-proxy: <机场分组名>`（未测试） |
| 目标端口连接超时 | 对方离线、端口被防火墙过滤、或 tailnet 的访问规则限制 | 在目标设备上运行 `tailscale status`；检查访问控制列表 |
| 在手机上 `ping` 设备的 `100.x` 地址，全部丢包 | **正常现象**。ICMP 不走任何出站，被内核直接从真实网络发出去了 | 改用 TCP/UDP 测试（SSH、网页、`ts_check.py`）。`ping 设备名` 显示「通」是 Clash 对 fake-ip 伪造的应答（日志 `using fake ping echo`），不要当真 |
| Tailscale 管理后台里手机显示离线（灰点） | **正常现象**。节点惰性启动，Clash 每次重新加载配置后它都会被关闭 | 在手机上访问一次 tailnet 设备，或查一次 `*.ts.net`，即被唤醒。见第 6 步 |
| 访问 `100.x` 时内核日志里什么都没有 | 连接根本没进入内核 | 检查 CMFA 设置里「绕过局域网」一类的选项 |
| 某个规则集是空的 | 新配置第一次加载时没下载完 | `CLASH_METHOD=PUT ./scripts/clash_api.sh '/providers/rules/<名字>'` |
| 分组的选择变了 | 重新加载配置后选择被重置 | 回到第 5 步，在界面上重新点一次 |
| 打开过 Tailscale 官方 App，Clash 停了 | VPN 被它抢走了 | 关闭官方 App，在主界面重新启动 Clash |
| 手机锁屏，自动化卡住 | 安全锁屏无法用 adb 解开 | 请用户解锁。征得同意后可以临时设置充电时屏幕常亮：`adb shell settings put global stay_on_while_plugged_in 7`，用完改回 `0` |
| adb 变成 unauthorized | adb 服务重启过或换了数据线 | 不要 `kill-server`；请用户在手机上重新允许 USB 调试 |
| 让 Clash「停止再启动」之后一直没恢复 | 停止和启动分成了两条命令 | 写在**同一条**远程命令里执行，之后用 `/version` 确认恢复 |

抓取内核日志时的三个坑：

- 日志是一个流。`curl` 必须加 `-N`（不缓冲），否则进程被超时结束时缓冲区里的内容会丢，文件可能是 0 字节。
- 每行是一个 JSON，里面的 `>` 被转义成 `\u003e`。要先按 JSON 解析再匹配，不要直接搜 `-->`。
- **不要用 53 端口做自检。** CMFA 会把所有发往 53 端口的 TCP 连接劫持给内置 DNS，连接根本到不了 Tailscale 出站，结果永远是「不通」。

## 附录 A · 配置模板

### A.1 需要新增的内容

以你的原始配置为基础，只加下面这些。`Tailscale` 是节点名，可以换成别的，但要和这些规则、DNS 策略里的写法保持一致。

```yaml
proxies:
  # ……原有节点保持原样……
  - name: Tailscale
    type: tailscale
    hostname: my-phone-clash          # 在 Tailscale 管理后台显示的设备名
    auth-key: tskey-auth-xxxxxxxx    # 改用登录链接方式时, 删掉这一行
    state-dir: tailscale             # 可以省略, 这就是默认值
    udp: true
    accept-routes: false

rules:
  - DOMAIN-SUFFIX,ts.net,Tailscale                    # 必须是第 1 条
  - IP-CIDR,100.101.102.103/32,Tailscale,no-resolve   # 之后每台设备一条 /32
  - IP-CIDR,100.100.100.100/32,Tailscale,no-resolve   # 可选: Tailscale 的本地接口
  # ……原有规则保持原样, 顺序不变……

dns:
  # ……其余字段按第 2 步的三种情况处理……
  enable: true                       # 必须是 true, 否则整个 dns 段会被内置 DNS 替换
  nameserver-policy:
    '+.ts.net': 'tailscale://Tailscale'
```

地址规则按设备写（每台一条 `/32`），是用 `peer_rules.py` 生成的。如果不在意整段写法的副作用，也可以把所有的 `/32` 换成一条 `IP-CIDR,100.64.0.0/10,Tailscale,no-resolve`。两种写法的取舍见手册第 2 步。

可选字段（本次都没有测试）：

| 字段 | 什么时候用 |
|---|---|
| `dialer-proxy: <机场分组名>` | 手机连不上 Tailscale 的控制服务器时，让 Tailscale 的控制连接和 DERP/STUN 流量经由机场节点出去。 |
| `control-url: https://…` | 使用自建的 Headscale 服务器。 |
| `accept-routes: true` | 需要访问 tailnet 里其他设备通告的子网网段。 |
| `exit-node: <100.x.x.x>` | 把 tailnet 里的某台设备当出口节点。注意：目标不在 Tailscale 路由内时连接会直接报错，不会回退成直连。 |

**不要**把 `ephemeral` 设为 `true`：那是临时节点，每次重启都会变成一台新设备。

**不要**把 Tailscale 节点加进现有的分组：保持分组不变，才能保证原有的选择和分流不受影响。

### A.2 CMFA 内置 DNS 的等价写法

当原始配置的 `dns` 段本来就没有生效（`enable` 不是 true，或者没有 `dns` 段）时，CMFA 实际使用的是下面这套内置 DNS（来源：v2.11.33 的 `defaults.go` 和加载流程）。把它原样写进配置，再加上 Tailscale 策略，DNS 就从「被替换」变成了「显式声明」，行为不变。

```yaml
dns:
  enable: true
  ipv6: false
  use-hosts: true
  use-system-hosts: true
  enhanced-mode: fake-ip
  fake-ip-range: 28.0.0.0/8
  fake-ip-filter:
    - '+.stun.*.*'
    - '+.stun.*.*.*'
    - '+.stun.*.*.*.*'
    - '+.stun.*.*.*.*.*'
    - lens.l.google.com
    - '*.n.n.srv.nintendo.net'
    - '+.stun.playstation.net'
    - xbox.*.*.microsoft.com
    - '*.*.xboxlive.com'
    - '*.msftncsi.com'
    - '*.msftconnecttest.com'
    - '*.mcdn.bilivideo.cn'
    - WORKGROUP
  default-nameserver: [114.114.114.114, 223.5.5.5, 8.8.8.8, 1.0.0.1]
  nameserver: [223.5.5.5, 119.29.29.29, 8.8.4.4, 1.0.0.1, system://]
  nameserver-policy:
    '+.ts.net': 'tailscale://Tailscale'
```

这一段只对 CMFA 2.11.33 核对过。换版本时，请对照该版本的 `core/src/main/golang/native/config/defaults.go` 重新核对。

## 附录 B · 脚本全文

以下 6 个脚本和 `scripts/` 目录里的文件内容完全相同。`peer_rules.py` 在一台已经加入 tailnet 的电脑上运行，读取设备清单；其余 5 个只从环境变量读取密钥，输出里不会出现任何密钥。除了 `ts_check.py` 和 `route_probe.py` 会在手机上短暂写一个临时日志文件（用完即删）之外，都是只读的。

### B.1 `clash_api.sh`

```bash
#!/usr/bin/env bash
# clash_api.sh — 经 adb 调用手机上 Clash Meta 的诊断接口 (外部控制 API), 原样打印返回内容。
#
# 用法:
#     CLASH_SERIAL=<adb 序列号> CLASH_SECRET=<外部控制密钥> ./clash_api.sh '/rules'
# 可选环境变量:
#     CLASH_ADDR=127.0.0.1:9090                 接口地址 (默认值)
#     CLASH_TIMEOUT=10                          超时秒数 (默认 10)
#     CLASH_METHOD=PUT CLASH_BODY='{"name":"x"}'  需要 PUT / POST 时使用
# 例:
#     CLASH_METHOD=PUT CLASH_BODY='{"name":"节点名"}' ./clash_api.sh '/proxies/分组名'
#     ./clash_api.sh '/dns/query?name=probe-check.ts.net&type=A'
#
# 密钥只从环境变量读取, 不会出现在本脚本的输出里 (但会短暂出现在两台机器的进程列表中, 用完即止)。
set -euo pipefail

ep="${1:?用法: CLASH_SERIAL=<adb 序列号> CLASH_SECRET=<密钥> clash_api.sh <endpoint, 例如 /rules>}"
ep="${ep#/}"  # 地址里只留一个斜杠: 多一个斜杠接口会返回 404
serial="${CLASH_SERIAL:?请设置 CLASH_SERIAL}"
secret="${CLASH_SECRET:?请设置 CLASH_SECRET}"
addr="${CLASH_ADDR:-127.0.0.1:9090}"
timeout="${CLASH_TIMEOUT:-10}"
method="${CLASH_METHOD:-GET}"

# endpoint 用单引号包住交给手机上的 shell, 否则地址里的 & 会被它当成后台运行符
if [ -n "${CLASH_BODY:-}" ]; then
    remote="curl -s -m $timeout -X $method -H 'Authorization: Bearer $secret' -H 'Content-Type: application/json' -d '$CLASH_BODY' '$addr/$ep'"
else
    remote="curl -s -m $timeout -X $method -H 'Authorization: Bearer $secret' '$addr/$ep'"
fi
adb -s "$serial" shell "$remote"
```

### B.2 `ts_check.py`

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ts_check.py — 「Tailscale × Clash Meta 共存」的验收脚本。
只读: 只调用诊断接口、发起测试连接, 不修改手机上的任何设置。

用法:
    CLASH_SERIAL=<adb 序列号> CLASH_SECRET=<外部控制密钥> python3 ts_check.py [目标设备]

    目标设备 (可选): tailnet 里一台在线设备的 MagicDNS 名 (如 my-laptop.example.ts.net) 或 100.x 地址,
                     可以带端口 (默认 22)。不给就跳过「目标可达」这一项。
可选环境变量:
    CLASH_ADDR=127.0.0.1:9090     诊断接口地址 (默认值)
    TS_NAME=Tailscale              配置里 Tailscale 出站的名字
    TS_TAILNET=example.ts.net      你的 tailnet 域名 (登录 login.tailscale.com 后地址栏或机器详情里能看到)。
                                   给出后「节点已启动并登录」可以得到强证据; 目标设备写的是 MagicDNS 名时不需要。
    TEST_URL=https://www.gstatic.com/generate_204   测试代理是否可用的网址
    TS_CHECK_PAUSE=1                  等待时间的倍率。真机上保持 1; 自动化测试时调小

退出码: 0 全部通过; 1 有失败项; 2 环境或用法错误
输出里会包含目标设备的名字和地址, 对外分享前请自行打码。
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

SERIAL = os.environ.get('CLASH_SERIAL')
SECRET = os.environ.get('CLASH_SECRET')
ADDR = os.environ.get('CLASH_ADDR', '127.0.0.1:9090')
PAUSE = float(os.environ.get('TS_CHECK_PAUSE', '1'))  # 等待时间的倍率
TS_NAME = os.environ.get('TS_NAME', 'Tailscale')
TEST_URL = os.environ.get('TEST_URL', 'https://www.gstatic.com/generate_204')
if not SERIAL or not SECRET:
    sys.stderr.write(__doc__)
    sys.exit(2)


def adb(remote, timeout=20):
    """在手机上执行一条 shell 命令, 返回 (标准输出, 退出码)。"""
    try:
        p = subprocess.run(['adb', '-s', SERIAL, 'shell', remote], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        print('环境错误: 找不到 adb')
        sys.exit(2)
    except subprocess.TimeoutExpired:
        return '', -1
    return p.stdout.decode('utf-8', 'replace').strip(), p.returncode


def api(endpoint, timeout=10):
    """调用诊断接口, 返回解析后的 JSON; 不通或不是 JSON 时返回 None。"""
    out, _ = adb("curl -s -m %d -H 'Authorization: Bearer %s' '%s/%s'" % (timeout, SECRET, ADDR, endpoint.lstrip('/')), timeout + 8)
    try:
        return json.loads(out)
    except ValueError:
        return None


results = []  # (状态, 名称, 证据)


def check(ok, name, evidence, skipped=False):
    results.append(('跳过' if skipped else ('通过' if ok else '失败'), name, evidence))
    print('[%s] %s — %s' % (results[-1][0], name, evidence))


def tailnet_of(name):
    """machine.example.ts.net -> example.ts.net (MagicDNS 名去掉第一段)。"""
    labels = name.lower().strip('.').split('.')
    return '.'.join(labels[1:]) if len(labels) >= 3 else None


target = sys.argv[1] if len(sys.argv) > 1 else ''
thost, _, tport = target.rpartition(':')
tport = tport if thost else '22'
thost = thost or target

# 1. 内核在运行
v = api('/version')
check(isinstance(v, dict) and v.get('meta') is True, 'Clash 内核在运行',
      v.get('version', '') if isinstance(v, dict) else '诊断接口没有应答: Clash 没在运行, 或者覆写里的外部控制没配好')
if not isinstance(v, dict):
    print('汇总: 内核不在运行, 后面的检查无法进行')
    sys.exit(1)

# 2. Tailscale 出站存在
p = api('/proxies/' + urllib.parse.quote(TS_NAME))
if isinstance(p, dict) and p.get('type') == 'Tailscale':
    check(True, '配置里有 Tailscale 出站', 'type=Tailscale, udp=%s' % p.get('udp'))
else:
    what = p.get('type') if isinstance(p, dict) and p.get('type') else '不存在'
    check(False, '配置里有 Tailscale 出站', '/proxies/%s %s (配置没导入或没激活, 或 TS_NAME 设得不对)' % (TS_NAME, what))

# 3. 域名规则和地址规则排在最前 (地址规则: 整段一条, 或每台设备一条 /32)
rules = (api('/rules') or {}).get('rules') or []


def norm(r):
    return (str(r.get('type', '')).lower().replace('-', ''), str(r.get('payload', '')), str(r.get('proxy', '')))


r0 = norm(rules[0]) if len(rules) > 0 else None
addr, i = [], 1  # 紧跟在第 1 条后面、指向 Tailscale 出站的 IP-CIDR 规则
while i < len(rules) and norm(rules[i])[0] == 'ipcidr' and norm(rules[i])[2] == TS_NAME:
    addr.append(norm(rules[i])[1])
    i += 1
if addr in (['100.64.0.0/10'], ['100.64.0.0/10', '100.100.100.100/32']):  # 整段写法, 后面可以跟一条本地接口地址
    how = '整段 100.64.0.0/10'
elif addr and all(a.endswith('/32') for a in addr):
    how = '按设备, %d 条 /32' % len(addr)
else:
    how = None
check(r0 == ('domainsuffix', 'ts.net', TS_NAME) and how is not None, 'Tailscale 规则排在最前',
      '共 %d 条; 第 1 条 %s %s -> %s; 地址规则: %s' % (
          len(rules), rules[0].get('type'), rules[0].get('payload'), rules[0].get('proxy'),
          how or '不是预期的写法 (应为整段一条 100.64.0.0/10, 或每台设备一条 /32)')
      if len(rules) > 1 else '规则不足 2 条')

# 4. 远程规则集已下载
providers = (api('/providers/rules') or {}).get('providers') or {}
remote = {k: v for k, v in providers.items() if isinstance(v, dict) and v.get('vehicleType') == 'HTTP'}
empty = sorted(k for k, v in remote.items() if not v.get('ruleCount'))
check(not empty, '远程规则集已下载',
      '%d 个都非空' % len(remote) if not empty else '还是空的: %s (重新下载: PUT /providers/rules/<名字>)' % ', '.join(empty),
      skipped=not remote)

# 5. 节点已启动并登录。出站是惰性启动的, 第一次查询会把它拉起来, 所以最多试 3 轮。
#    强证据: 真实名字解析出 100.x, 或 tailnet 里不存在的名字得到 MagicDNS 自己的 NXDOMAIN (SOA 的主域名就是 tailnet 域名)。
#    弱证据: probe-check.ts.net 得到 NXDOMAIN — 公共 DNS 也能给出同样的结果, 只说明「有东西应答」。
tailnet = os.environ.get('TS_TAILNET', '').lstrip('@').strip().strip('.')
if not tailnet and thost.lower().endswith('.ts.net'):
    tailnet = tailnet_of(thost) or ''
candidates = []
for name in [thost, os.environ.get('TS_NODE_FQDN', '')]:
    if name and name.lower().endswith('.ts.net') and name.lower() not in candidates:
        candidates.append(name.lower())
if tailnet:
    candidates.append('probe-check.' + tailnet)
candidates.append('probe-check.ts.net')

strong, weak, evidence = False, False, '查询始终没有应答 (出站可能没起来, 或覆写里的 DNS 策略不是「不修改」)'
for i in range(3):
    for name in candidates:
        q = api('/dns/query?name=%s&type=A' % urllib.parse.quote(name), timeout=15)
        if not isinstance(q, dict):
            continue
        answers = [str(a.get('data')) for a in (q.get('Answer') or [])]
        soa = [str(a.get('data', '')).split(' ')[0].strip('.') for a in (q.get('Authority') or [])]
        if any(a.startswith('100.') for a in answers):
            strong, evidence = True, '%s 解析得到 %s: 应答来自 Tailscale 的 MagicDNS' % (name, ', '.join(a for a in answers if a.startswith('100.')))
        elif q.get('Status') == 3 and tailnet and any(s.lower() == tailnet.lower() for s in soa):
            strong, evidence = True, '%s 得到 MagicDNS 自己的 NXDOMAIN (SOA 主域名 = tailnet 域名)' % name
        elif q.get('Status') == 3 and not weak:
            weak, evidence = True, '只有弱证据: %s 返回 NXDOMAIN (公共 DNS 也可能这样回答)。设置 TS_TAILNET 或给出目标设备名可以得到强证据' % name
        if strong:
            break
    if strong or i == 2:
        break
    time.sleep(5 * PAUSE)
node_up = strong
check(strong or weak, 'Tailscale 节点已启动并登录', evidence)

# 6. 代理可用
out, _ = adb("curl -s -m 12 -o /dev/null -w '%%{http_code}' %s" % TEST_URL, 25)
check(out[:3] == '204', '代理可用', '%s -> HTTP %s' % (TEST_URL, out[:3] or '无应答'))

# 7. 目标可达 (可选): 抓 14 秒内核日志, 期间向目标发起连接, 看日志里的路由结果
if not target:
    check(False, '目标可达', '没有给目标设备, 跳过 (用法: ts_check.py <设备名或 100.x 地址[:端口]>)', skipped=True)
else:
    if re.fullmatch(r'\d{1,3}(?:\.\d{1,3}){3}', thost) and addr and all(x.endswith('/32') for x in addr) and thost + '/32' not in addr:
        print('[提醒] 目标地址 %s 不在「按设备」的规则里: 按地址访问它不会走 Tailscale。请改用设备名访问, 或在配置里补一条 %s/32' % (thost, thost))
    tag = '/data/local/tmp/ts_check_%d.log' % os.getpid()
    try:
        adb("(curl -s -N -m 14 -H 'Authorization: Bearer %s' '%s/logs?level=info' > %s 2>&1 < /dev/null &)" % (SECRET, ADDR, tag))
        time.sleep(2 * PAUSE)
        out, rc = adb("curl -s -m 8 -o /dev/null -w '%%{http_code}' http://%s:%s/ ; echo \" rc=$?\"" % (thost, tport), 20)
        time.sleep(6 * PAUSE)
        raw, _ = adb('cat %s' % tag)
    finally:
        adb('rm -f %s' % tag)
    lines = []
    for line in raw.splitlines():
        try:
            lines.append(json.loads(line).get('payload', ''))
        except ValueError:
            continue
    mine = [l for l in lines if ('-->' in l) and (thost in l or ('100.' in l and ':%s' % tport in l))]
    routed = [l for l in mine if 'using %s' % TS_NAME in l]
    dialed = [l for l in mine if 'dial %s' % TS_NAME in l]
    refused = [l for l in dialed if 'connection refused' in l]
    if routed:
        reach_ok, why = True, '内核日志: %s' % routed[0]
    elif refused:
        reach_ok, why = True, '内核日志: %s (对方回了拒绝 = 数据包已经到达目标设备)' % refused[0]
    elif dialed:
        reach_ok, why = False, '走了 Tailscale 出站但没连通: %s (目标设备离线? 端口被防火墙过滤? tailnet 访问规则限制?)' % dialed[0]
    else:
        elsewhere = [l for l in mine if 'dial ' not in l]
        if elsewhere:
            reach_ok, why = False, '连到了目标但没有经过 Tailscale: %s (这台设备不在「按设备」的规则里, 或者规则没有排在最前)' % elsewhere[0]
        else:
            reach_ok, why = None, '日志里没有看到指向 %s 的连接 (curl 结果: %s)' % (target, (out or '').replace('rc=', '') or rc)
    if reach_ok is None:
        check(False, '目标可达', why, skipped=True)
    else:
        node_up = node_up or reach_ok
        check(reach_ok, '目标 %s:%s 可达' % (thost, tport), why)

# 8. 补充信息 (不计入通过与否)
c = api('/configs') or {}
print('[信息] mode=%s sniffing=%s tcp-concurrent=%s' % (c.get('mode'), c.get('sniffing'), c.get('tcp-concurrent')))
out, _ = adb("curl -s -m 10 -o /dev/null -w '%{remote_ip}' https://www.google.com", 20)
print('[信息] www.google.com 在手机上解析到 %s (28.x 开头 = 仍是 fake-ip)' % (out or '无应答'))
if not strong and node_up:
    print('[提醒] 没有拿到 MagicDNS 的强证据但目标可达: 节点在线。请确认覆写里的 DNS 策略是「不修改」, 且 tailnet 开着 MagicDNS')

failed = [r for r in results if r[0] == '失败']
print('汇总: %d 项通过, %d 项失败, %d 项跳过' % (
    len([r for r in results if r[0] == '通过']), len(failed), len([r for r in results if r[0] == '跳过'])))
sys.exit(1 if failed else 0)
```

### B.3 `route_probe.py`

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
route_probe.py — 记录「一批网站在手机上各走了哪条规则、哪个分组」, 用来证明改动前后分流没有变化。
只读: 只调用诊断接口、发起普通的网页连接, 不修改手机上的任何设置。

用法 (都需要 CLASH_SERIAL=<adb 序列号> 和 CLASH_SECRET=<外部控制密钥>):
    python3 route_probe.py run [--hosts 域名列表文件] [--out 结果文件]
                               现场探测, 打印 (或保存) 每个域名的分流结果。改动前跑一次, 改动后跑一次。
    python3 route_probe.py compare 改动前.txt 改动后.txt
                               对比两份结果; 有不一致时退出码 1
    python3 route_probe.py parse 原始日志文件 ...
                               把抓到的 /logs 原始日志转成结果表 (调试用)
可选环境变量: CLASH_ADDR=127.0.0.1:9090     诊断接口地址 (默认值)
            ROUTE_PROBE_PAUSE=1            等待时间的倍率。真机上保持 1; 自动化测试时调小

原理: 先开始抓内核的 info 日志, 再让手机逐个访问这些域名 (https://域名/), 然后停止抓取。
内核每处理一条连接都会打一行:  [TCP] 172.19.0.1:端口 --> 域名:443 match 规则 using 分组[节点]
结果表每个域名一行: 域名、命中的规则、分组。方括号里的具体节点不参与对比 (自动测速分组切换节点是正常的)。
对比时「规则 + 分组」完全相同才算一致; 只出现在一边的域名会单独列出 (多半是当时没连上)。
输出里带有你自己的分组名和节点名, 对外分享前请自行打码。
"""

import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

SERIAL = os.environ.get('CLASH_SERIAL')
SECRET = os.environ.get('CLASH_SECRET')
ADDR = os.environ.get('CLASH_ADDR', '127.0.0.1:9090')
PAUSE = float(os.environ.get('ROUTE_PROBE_PAUSE', '1'))  # 等待时间的倍率

# 常见站点: 国外主流服务、国内主流站点、几个 IP 地址。可以用自己的列表替换 (--hosts)。
HOSTS = """api.x.com pbs.twimg.com x.com www.youtube.com youtu.be github.com raw.githubusercontent.com
web.telegram.org t.me www.wikipedia.org www.reddit.com discord.com www.netflix.com www.instagram.com
www.facebook.com store.steampowered.com www.spotify.com www.google.com www.gstatic.com www.googleapis.com
play.googleapis.com accounts.google.com mail.google.com drive.google.com translate.google.com gemini.google.com
aistudio.google.com generativelanguage.googleapis.com notebooklm.google.com alkalimakersuite-pa.clients6.google.com
chatgpt.com chat.openai.com openai.com api.openai.com cdn.oaistatic.com claude.ai anthropic.com
api.anthropic.com cursor.com api2.cursor.sh cursor-cdn.com api.x.ai openrouter.ai www.perplexity.ai
api.deepseek.com www.baidu.com www.taobao.com www.qq.com www.bilibili.com www.zhihu.com www.jd.com
www.aliyun.com www.apple.com weixin.qq.com www.163.com www.douyin.com www.xiaohongshu.com www.meituan.com
www.cloud.tencent.com mirrors.aliyun.com 192.168.0.1 223.5.5.5 8.8.8.8""".split()

LINE = re.compile(r'-->\s(\S+?):\d+\s(match .*)$')


def adb(remote, timeout=20):
    try:
        p = subprocess.run(['adb', '-s', SERIAL, 'shell', remote], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        sys.exit('环境错误: 找不到 adb')
    except subprocess.TimeoutExpired:
        return '', -1
    return p.stdout.decode('utf-8', 'replace'), p.returncode


def parse_logs(texts):
    """从 /logs 的原始内容 (每行一个 JSON) 里取出 域名 -> 'match 规则 using 分组[节点]'。"""
    table = {}
    for text in texts:
        for line in text.splitlines():
            try:
                payload = json.loads(line).get('payload', '')
            except ValueError:
                continue
            m = LINE.search(payload)
            if m:
                table.setdefault(m.group(1), m.group(2))
    return table


def load_table(path):
    table = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            parts = line.rstrip('\n').split('\t')
            if len(parts) == 2:
                table[parts[0]] = parts[1]
    return table


def strip_node(route):
    """去掉方括号里的具体节点, 只留「规则 + 分组」。"""
    return re.sub(r'\[.*\]$', '', route)


def run(args):
    if not SERIAL or not SECRET:
        sys.exit('run 需要 CLASH_SERIAL=<adb 序列号> 和 CLASH_SECRET=<外部控制密钥> 两个环境变量')
    hosts = HOSTS
    out_path = None
    i = 0
    while i < len(args):
        if args[i] == '--hosts':
            with open(args[i + 1], encoding='utf-8') as f:
                hosts = [l.strip() for l in f if l.strip() and not l.startswith('#')]
            i += 2
        elif args[i] == '--out':
            out_path = args[i + 1]
            i += 2
        else:
            sys.exit('不认识的参数: %s' % args[i])
    tag = '/data/local/tmp/route_probe_%d.log' % os.getpid()
    pidf = tag + '.pid'
    try:
        adb("curl -s -N -m 300 -H 'Authorization: Bearer %s' '%s/logs?level=info' > %s 2>&1 < /dev/null & echo $! > %s" % (SECRET, ADDR, tag, pidf))
        time.sleep(2 * PAUSE)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda h: adb("curl -s -m 8 -o /dev/null https://%s/" % h, 14), hosts))
        time.sleep(2 * PAUSE)
        raw, _ = adb('kill "$(cat %s)" 2>/dev/null; sleep 1; cat %s; rm -f %s %s' % (pidf, tag, tag, pidf), 30)
    finally:
        adb('rm -f %s %s' % (tag, pidf))
    table = parse_logs([raw])
    lines = ['%s\t%s' % (h, table[h]) for h in hosts if h in table]
    print('\n'.join(lines))
    if out_path:
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
    missing = [h for h in hosts if h not in table]
    print('# 共 %d 个域名, %d 个拿到分流结果%s%s' % (
        len(hosts), len(lines), (', 没连上的: %s' % ' '.join(missing)) if missing else '',
        (', 已保存到 %s' % out_path) if out_path else ''), file=sys.stderr)
    return 0 if lines else 1


def compare(args):
    if len(args) != 2:
        sys.exit('用法: route_probe.py compare <改动前.txt> <改动后.txt>')
    before, after = load_table(args[0]), load_table(args[1])
    if not before or not after:
        sys.exit('有一份结果是空的 (改动前 %d 行, 改动后 %d 行), 没法对比。多半是当时没抓到日志' % (len(before), len(after)))
    common = sorted(set(before) & set(after))
    differ = [h for h in common if strip_node(before[h]) != strip_node(after[h])]
    only_before = sorted(set(before) - set(after))
    only_after = sorted(set(after) - set(before))
    node_changed = [h for h in common if h not in differ and before[h] != after[h]]
    print('两边都有的域名 %d 个: %d 个「规则 + 分组」一致, %d 个不一致' % (len(common), len(common) - len(differ), len(differ)))
    for h in differ:
        print('  不一致  %s\n          改动前: %s\n          改动后: %s' % (h, before[h], after[h]))
    if node_changed:
        print('另有 %d 个只是具体节点不同 (自动测速分组切换, 不算分流变化): %s' % (len(node_changed), ' '.join(node_changed)))
    if only_before:
        print('只在改动前的结果里: %s' % ' '.join(only_before))
    if only_after:
        print('只在改动后的结果里: %s' % ' '.join(only_after))
    return 1 if differ else 0


def main():
    cmd, args = (sys.argv[1] if len(sys.argv) > 1 else ''), sys.argv[2:]
    if cmd == 'run':
        return run(args)
    if cmd == 'compare':
        return compare(args)
    if cmd == 'parse':
        texts = [open(p, encoding='utf-8', errors='replace').read() for p in args]
        table = parse_logs(texts)
        print('\n'.join('%s\t%s' % kv for kv in sorted(table.items())))
        return 0
    sys.stderr.write(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())
```

### B.4 `ui_find.py`

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ui_find.py — 在 uiautomator 导出的界面树里按文字找控件, 输出它的中心坐标。配合 adb 用:

    adb -s <序列号> shell uiautomator dump /sdcard/ui.xml
    adb -s <序列号> exec-out cat /sdcard/ui.xml | python3 ui_find.py 保存
    adb -s <序列号> shell input tap <x> <y>       # 用上一行给出的中心坐标

用法:
    python3 ui_find.py <文字> [文件]        精确匹配 text 或 content-desc (默认从标准输入读 XML)
    python3 ui_find.py -c <片段> [文件]     包含即可, 不区分大小写
    python3 ui_find.py --all [文件]         列出所有带文字的控件

每行输出: 中心坐标 | text | content-desc | 是否可点击 | bounds
同名的控件可能有多个 (例如列表里的多行), 看清 bounds 再点, 不要盲点第一个。
"""

import re
import sys
import xml.etree.ElementTree as ET


def main():
    args = sys.argv[1:]
    contains = False
    listing = False
    if args and args[0] == '-c':
        contains = True
        args = args[1:]
    if args and args[0] == '--all':
        listing = True
        args = args[1:]
    query = args[0] if args else None
    if not listing and query is None:
        sys.stderr.write(__doc__)
        sys.exit(2)
    if len(args) > (0 if listing else 1):
        with open(args[-1], 'rb') as f:
            data = f.read()
    else:
        data = sys.stdin.buffer.read()

    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        print('界面树解析失败 (%s): 锁屏、界面正在切换或系统不允许导出时会出现, 稍后重试' % e)
        sys.exit(1)

    found = 0
    for node in root.iter('node'):
        text = node.get('text') or ''
        desc = node.get('content-desc') or ''
        hit = listing or ((query.lower() in text.lower() or query.lower() in desc.lower()) if contains
                          else (query == text or query == desc))
        if not hit or (listing and not text and not desc):
            continue
        m = re.match(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds') or '')
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        print('%d %d | text=%r | desc=%r | clickable=%s | bounds=[%d,%d][%d,%d]' % (
            (x1 + x2) // 2, (y1 + y2) // 2, text, desc, node.get('clickable'), x1, y1, x2, y2))
        found += 1
    if not found:
        print('没有找到%s: %r' % ('包含' if contains else '', query))
        sys.exit(1)


if __name__ == '__main__':
    main()
```

### B.5 `verify_merged.py`

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify_merged.py — 检查「合并后的 Clash 配置」是不是在原始配置上【只增不改】地加了 Tailscale。

用法:
    python verify_merged.py <原始配置.yaml> <合并配置.yaml> [选项]

选项:
    --expect-key <文件或密钥>  Tailscale 节点里必须写着这把 auth key (参数是存在的文件就读取文件)
    --expect-no-key            Tailscale 节点里不应有 auth-key (改用日志里的登录链接)
    --allow-dns-replace        允许 dns 段和原始配置不同 (原来的 dns 段本来就没生效、
                               合并配置里改写成「等价写法 + Tailscale 策略」时使用)
    --allow-top a,b,c          额外允许不同的顶层字段 (例如 tcp-concurrent,sniffer)
    --peers <地址清单文件>     按「每台设备一条 /32」的写法检查地址规则。清单每行一个 IPv4 地址,
                               可以用 peer_rules.py --ips 生成。不给这个参数时, 检查整段
                               100.64.0.0/10 的写法

退出码:
    0 通过   stdout 第一行 OK, 第二行一行 JSON 摘要 (不含任何密钥)
    1 不通过 stdout 每行一个问题 (前面带「问题:」) 或提醒 (前面带「提醒:」)
    2 用法或环境错误

输出里不会出现 auth key、节点密码、uuid 等任何密钥。
依赖 PyYAML:  uv run --with pyyaml verify_merged.py ...   或   pip install pyyaml
"""

import argparse
import json
import os
import re
import sys

try:
    import yaml
except ImportError:
    print('问题: 缺少 PyYAML。用 uv run --with pyyaml verify_merged.py ... 运行, 或先 pip install pyyaml')
    sys.exit(2)

RESERVED = {'DIRECT', 'REJECT', 'REJECT-DROP', 'PASS', 'COMPATIBLE', 'GLOBAL'}
TS_FIELDS = {
    'name', 'type', 'hostname', 'auth-key', 'control-url', 'state-dir', 'ephemeral', 'udp',
    'accept-routes', 'exit-node', 'exit-node-allow-lan-access', 'dialer-proxy', 'interface-name',
    'routing-mark', 'ip-version',
}


def load(path):
    """读入 YAML。根节点必须是映射 (字典)。出错时返回 None, 并记一个问题。"""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f)
    except Exception as e:  # 文件不存在 / 编码错误 / YAML 语法错误
        problems.append('问题: %s 读不了: %s: %s' % (os.path.basename(path), type(e).__name__, str(e)[:160]))
        return None
    if not isinstance(data, dict):
        problems.append('问题: %s 的顶层不是 key: value 的映射' % os.path.basename(path))
        return None
    return data


def rule_key(rule):
    """规则的规范形式 (类型, 匹配内容, 策略, 参数集合)。字符串写法和等价的映射写法得到同一个键。"""
    if isinstance(rule, str):
        parts = [p.strip() for p in rule.split(',')]
        if parts[0].upper() in ('AND', 'OR', 'NOT'):  # 逻辑规则不去空格, 整体比较
            return ('logic', re.sub(r'\s+', '', rule))
        params = frozenset(p.lower() for p in parts[3:])
        typ = parts[0].upper()
        if typ == 'MATCH' and len(parts) == 2:  # MATCH,策略 只有两个字段
            return (typ, '', parts[1], params)
        return (typ, parts[1] if len(parts) > 1 else '', parts[2] if len(parts) > 2 else '', params)
    if isinstance(rule, dict):
        params = set()
        if rule.get('no-resolve') is True:
            params.add('no-resolve')
        for k, v in rule.items():
            if k not in ('type', 'payload', 'proxy', 'no-resolve'):
                params.add('%s=%s' % (k, json.dumps(v, sort_keys=True, ensure_ascii=False, default=str)))
        payload = rule.get('payload', rule.get('domain', rule.get('ip-subnet', rule.get('ip-cidr'))))
        return (str(rule.get('type', '')).strip().upper(), '' if payload is None else str(payload),
                str(rule.get('proxy', '')), frozenset(params))
    return ('raw', json.dumps(rule, sort_keys=True, ensure_ascii=False, default=str))


def dns_without_policy(dns):
    rest = dict(dns)
    rest.pop('nameserver-policy', None)
    return rest


def without_enable(dns):
    """dns.enable 从 false 改成 true 是本方案需要的修正, 比较 dns 段其余内容时把它排除在外。"""
    rest = dict(dns)
    rest.pop('enable', None)
    return rest


problems = []
notes = []


def problem(msg):
    problems.append('问题: ' + msg)


def note(msg):
    notes.append('提醒: ' + msg)


def main():
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument('original')
    ap.add_argument('merged')
    ap.add_argument('--expect-key')
    ap.add_argument('--expect-no-key', action='store_true')
    ap.add_argument('--allow-dns-replace', action='store_true')
    ap.add_argument('--allow-top', default='')
    ap.add_argument('--peers')
    try:
        args, extra = ap.parse_known_args()
    except SystemExit:
        sys.stderr.write(__doc__)
        sys.exit(2)
    if extra:
        print('问题: 不认识的参数: %s' % ' '.join(extra))
        sys.exit(2)
    if args.expect_key and args.expect_no_key:
        print('问题: --expect-key 和 --expect-no-key 不能同时用')
        sys.exit(2)

    peers = []
    if args.peers:
        try:
            with open(args.peers, encoding='utf-8') as f:
                peer_text = f.read()
        except OSError as e:
            print('问题: 读不了地址清单 %s: %s' % (args.peers, e))
            sys.exit(2)
        for line in peer_text.splitlines():
            line = line.split('#')[0].strip()
            if not line:
                continue
            if not re.fullmatch(r'\d{1,3}(?:\.\d{1,3}){3}', line):
                print('问题: 地址清单里有不是 IPv4 地址的行: %s' % line)
                sys.exit(2)
            peers.append(line)
        if not peers:
            print('问题: 地址清单是空的')
            sys.exit(2)

    orig = load(args.original)
    new = load(args.merged)
    if orig is None or new is None:
        print('\n'.join(problems))
        sys.exit(1)

    allow_top = {'proxies', 'rules', 'dns'} | {k.strip() for k in args.allow_top.split(',') if k.strip()}
    orig_proxies = orig.get('proxies') if isinstance(orig.get('proxies'), list) else []
    new_proxies = new.get('proxies') if isinstance(new.get('proxies'), list) else []
    orig_rules = orig.get('rules') if isinstance(orig.get('rules'), list) else []
    new_rules = new.get('rules') if isinstance(new.get('rules'), list) else []
    groups = new.get('proxy-groups') if isinstance(new.get('proxy-groups'), list) else []

    if not new_proxies and 'proxy-providers' not in new:
        problem('合并配置里既没有 proxies 也没有 proxy-providers, Clash Meta for Android 会拒绝导入')

    # ---- 1. Tailscale 出站 ----
    ts_list = [p for p in new_proxies if isinstance(p, dict) and p.get('type') == 'tailscale']
    if len(ts_list) != 1:
        problem('proxies 里应当正好有 1 个 type 为 tailscale 的节点, 现在有 %d 个' % len(ts_list))
        print('\n'.join(problems))
        sys.exit(1)
    ts = ts_list[0]
    ts_name = ts.get('name')
    if not isinstance(ts_name, str) or not ts_name.strip():
        problem('Tailscale 节点的 name 为空')
        print('\n'.join(problems))
        sys.exit(1)
    if ts_name in RESERVED:
        problem('Tailscale 节点名 %s 是 Clash 的保留名' % ts_name)
    if any(isinstance(p, dict) and p.get('name') == ts_name for p in orig_proxies):
        problem('Tailscale 节点名 %s 和原有节点重名' % ts_name)
    if any(isinstance(g, dict) and g.get('name') == ts_name for g in groups):
        problem('Tailscale 节点名 %s 和原有分组重名' % ts_name)

    unknown = sorted(set(ts) - TS_FIELDS)
    if unknown:
        note('Tailscale 节点里有文档没列出的字段: %s (请确认内核支持)' % ', '.join(unknown))
    if not isinstance(ts.get('hostname'), str) or not ts['hostname'].strip():
        note('Tailscale 节点没写 hostname, 设备名会由内核自动生成 (在 Tailscale 后台不易辨认)')
    if ts.get('ephemeral') is True:
        problem('Tailscale 节点不能设 ephemeral: true (临时节点, 每次重启都会变成一台新设备)')
    if ts.get('udp') is not True:
        note('Tailscale 节点的 udp 不是 true (默认 false): 走 Tailscale 的 UDP 业务不可用, 建议写上 udp: true)')
    if ts.get('accept-routes') is True:
        note('accept-routes: true — 会接收 tailnet 里通告的子网路由')
    if ts.get('state-dir') is not None:
        sd = str(ts['state-dir'])
        if os.path.isabs(sd) or '..' in sd.split('/'):
            problem('Tailscale 节点的 state-dir 必须是内核目录下的相对路径, 现在是 %s' % sd)
    if ts.get('control-url'):
        note('设置了 control-url: 这是自建控制服务器 (Headscale) 的写法')

    if args.expect_key:
        arg = args.expect_key
        if os.path.isfile(arg):
            with open(arg, 'r', encoding='utf-8') as f:
                expected = f.read().strip()
        else:
            expected = arg.strip()
        if not expected:
            problem('给出的 auth key 是空的')
        elif ts.get('auth-key') != expected:
            problem('Tailscale 节点的 auth-key 和给出的 auth key 不一致 (或没写)')
    if args.expect_no_key and ts.get('auth-key'):
        problem('指定了登录链接方式, 但 Tailscale 节点里写了 auth-key')

    dialer = ts.get('dialer-proxy')
    if dialer:
        names = {p.get('name') for p in new_proxies if isinstance(p, dict)} | {g.get('name') for g in groups if isinstance(g, dict)}
        names |= set(RESERVED)
        if dialer not in names:
            problem('Tailscale 节点的 dialer-proxy 指向不存在的节点或分组: %s' % dialer)

    # ---- 2. 规则: 域名规则在最前, 然后是地址规则, 原有规则原样跟在后面 ----
    # 地址规则有两种写法: 「整段」= 一条 100.64.0.0/10 (默认); 「按设备」= 每台设备一条 /32 (给了 --peers 时)。
    def show(k):
        r = new_rules[k] if len(new_rules) > k else None
        return ', 现在是 %s' % r[:100] if isinstance(r, str) else ''

    first = rule_key(new_rules[0]) if new_rules else None
    if not (first is not None and first[0] == 'DOMAIN-SUFFIX' and first[1] == 'ts.net' and first[2] == ts_name
            and first[3] <= frozenset(['no-resolve'])):  # 第 1 条允许带 no-resolve 之类的无害参数
        problem('rules 第 1 条必须是 DOMAIN-SUFFIX,ts.net,%s%s' % (ts_name, show(0)))

    addr, i = [], 1  # 紧跟在第 1 条后面、指向 Tailscale 节点的 IP-CIDR 规则: (匹配内容, 是否带 no-resolve)
    while i < len(new_rules):
        k = rule_key(new_rules[i])
        if k[0] == 'IP-CIDR' and k[2] == ts_name:
            addr.append((k[1], 'no-resolve' in k[3]))
            i += 1
        else:
            break
    payloads = [p for p, _ in addr]
    if peers:
        if not addr:
            problem('指定了 --peers (按设备写法), 但 rules 第 2 条起没有 IP-CIDR,<设备地址>/32,%s,no-resolve 这样的地址规则%s' % (
                ts_name, show(1)))
        for p in payloads:
            if p == '100.64.0.0/10':
                problem('指定了 --peers (按设备写法), 但 rules 里仍然是整段 100.64.0.0/10 的写法')
            elif not re.fullmatch(r'\d{1,3}(?:\.\d{1,3}){3}/32', p):
                problem('按设备写法的地址规则必须是一台设备一条 /32, 现在是 %s' % p)
        for ip in peers:
            if ip + '/32' not in payloads:
                problem('rules 里缺少设备 %s/32' % ip)
        stale = sorted(p for p in payloads if p[:-3] not in peers and p != '100.100.100.100/32')
        if stale:
            note('rules 里有不在地址清单里的设备: %s (设备已移出 tailnet? 可以删掉这几条)' % ', '.join(stale))
    elif payloads not in (['100.64.0.0/10'], ['100.64.0.0/10', '100.100.100.100/32']):  # 整段写法, 后面可以跟一条本地接口地址
        if any(p.endswith('/32') for p in payloads):
            problem('rules 第 2 条起是按设备写法 (每台一条 /32): 使用它请加 --peers <地址清单>')
        else:
            problem('rules 第 2 条必须是 IP-CIDR,100.64.0.0/10,%s,no-resolve%s' % (ts_name, show(1)))
    for p, has_no_resolve in addr:
        if not has_no_resolve:
            problem('地址规则 %s 缺少 no-resolve (否则每个域名连接走到这里都会多一次 DNS 解析)' % p)

    rest = [rule_key(r) for r in new_rules[i:]]
    orig_keys = [rule_key(r) for r in orig_rules]
    if rest != orig_keys:
        changed = [k for k, (a, b) in enumerate(zip(rest, orig_keys)) if a != b]
        problem('地址规则之后必须和原始配置的 %d 条规则完全相同, 现在是 %d 条%s' % (
            len(orig_keys), len(rest), (', 第 %s 条不同' % ', '.join(str(k + i + 1) for k in changed[:5])) if changed else ''))
    mode = 'per-device' if peers else 'whole-range'

    # ---- 3. 原有节点一个不许改, 只许多出 Tailscale ----
    for p in orig_proxies:
        same = [q for q in new_proxies if isinstance(q, dict) and q.get('name') == p.get('name')]
        if len(same) != 1:
            problem('原有节点 #%d 在合并配置里不见了 (或重名)' % (orig_proxies.index(p) + 1))
        elif same[0] != p:
            problem('原有节点 #%d 被改动了' % (orig_proxies.index(p) + 1))
    extra = [p for p in new_proxies if not any(isinstance(q, dict) and q.get('name') == p.get('name') for q in orig_proxies)]
    if len(extra) != 1 or extra[0] is not ts:
        problem('proxies 应当正好多出一个 Tailscale 节点, 现在多出 %d 个' % len(extra))

    # ---- 4. 分组和规则集不许动 ----
    if new.get('proxy-groups') != orig.get('proxy-groups'):
        problem('proxy-groups 被改动了')
    if new.get('rule-providers') != orig.get('rule-providers'):
        problem('rule-providers 被改动了')
    if new.get('proxy-providers') != orig.get('proxy-providers'):
        problem('proxy-providers 被改动了')

    # ---- 5. DNS ----
    orig_dns = orig.get('dns') if isinstance(orig.get('dns'), dict) else None
    new_dns = new.get('dns') if isinstance(new.get('dns'), dict) else None
    policy_entry = {'+.ts.net': 'tailscale://' + ts_name}

    def check_policy():
        policy = new_dns.get('nameserver-policy')
        policy = policy if isinstance(policy, dict) else {}
        if policy.get('+.ts.net') != policy_entry['+.ts.net']:
            problem("dns.nameserver-policy 里必须有一条 '+.ts.net': '%s'" % policy_entry['+.ts.net'])
        if new_dns.get('enable') is not True:
            problem('dns.enable 必须是 true (否则 Clash Meta for Android 会用内置 DNS 整段替换掉, 上面的策略会丢)')

    if args.allow_dns_replace:
        if new_dns is None:
            problem('指定了 --allow-dns-replace, 但合并配置里没有 dns 段')
        else:
            check_policy()
            if orig_dns is None or without_enable(dns_without_policy(orig_dns)) != without_enable(dns_without_policy(new_dns)):
                note('dns 段和原始配置不同: 请自己确认它和「切换前实际生效的 DNS」等价 (见报告第 2 步和附录 A.2)')
    elif new_dns is None:
        if orig_dns is not None:
            problem('原始配置有 dns 段, 合并配置里没有了')
        else:
            note('两份配置都没有 dns 段: Clash 的 DNS 模块不会解析 ts.net (域名连接仍然可用), 需要的话见报告第 2 步和附录 A.2')
    else:
        if orig_dns is None:
            problem('原始配置没有 dns 段, 合并配置新增了 dns 段: 这会改变 DNS 行为, 确认等价后加 --allow-dns-replace')
        elif without_enable(dns_without_policy(orig_dns)) != without_enable(dns_without_policy(new_dns)):
            problem('dns 段里除了新增 +.ts.net 策略还有别的改动: 确认等价后加 --allow-dns-replace')
        else:
            op = orig_dns.get('nameserver-policy') if isinstance(orig_dns.get('nameserver-policy'), dict) else {}
            np_ = new_dns.get('nameserver-policy') if isinstance(new_dns.get('nameserver-policy'), dict) else {}
            if dict(np_) != dict(op, **policy_entry):
                problem('dns.nameserver-policy 只允许比原始配置多一条 +.ts.net')
            check_policy()
            if orig_dns.get('enable') is not True and new_dns.get('enable') is True:
                note('原始配置的 dns.enable 不是 true: 它原来在 Clash Meta for Android 上并不生效 (被内置 DNS 替换)')

    # ---- 6. 其余顶层字段一个都不许改 ----
    for k in sorted(set(orig) | set(new)):
        if k in allow_top:
            continue
        if k in orig and k not in new:
            problem('顶层字段 %s 被删掉了' % k)
        elif k not in orig and k in new:
            problem('多出了不该有的顶层字段 %s' % k)
        elif orig[k] != new[k]:
            problem('顶层字段 %s 被改动了' % k)

    if problems:
        print('\n'.join(problems))
        print('\n'.join(notes))
        sys.exit(1)

    summary = {
        'proxies': len(new_proxies),
        'original_proxies': len(orig_proxies),
        'tailscale': {k: v for k, v in ts.items() if k != 'auth-key'},
        'rules': len(new_rules),
        'original_rules': len(orig_rules),
        'groups': len(groups),
        'rule_providers': len(new.get('rule-providers') or {}),
        'dns_mode': ('replaced' if args.allow_dns_replace else ('unchanged+policy' if new_dns else 'none')),
        'extra_top_allowed': sorted(allow_top - {'proxies', 'rules', 'dns'}),
        'ip_rules': {'mode': mode, 'count': len(addr), 'peers': len(peers)},
    }
    print('OK')
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    if notes:
        print('\n'.join(notes))
    sys.exit(0)


if __name__ == '__main__':
    main()
```

### B.6 `peer_rules.py`

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
peer_rules.py — 从 `tailscale status --json` 生成「按设备」的 Tailscale 路由规则。

为什么要按设备写: 把整个 100.64.0.0/10 都送进 Tailscale 的写法有一个副作用——运营商的 CGNAT
也使用这个网段, 移动网络下发往这类地址的流量会被吸进 Tailscale 而无法送达。逐台列出 tailnet 设备
的地址 (每台一条 /32) 就没有这个问题。新加入 tailnet 的设备仍然可以用 MagicDNS 设备名访问
(靠 DOMAIN-SUFFIX,ts.net 这条规则); 需要按地址访问它时, 再补一条规则。

用法 (在一台已经加入这个 tailnet 的电脑上运行):
    python3 peer_rules.py                     打印 YAML 规则片段, 放到 rules 的最前面 (紧跟在域名规则之后)
    python3 peer_rules.py --ips peers.txt     只把地址写进文件, 供 verify_merged.py --peers 使用
可选:
    --name <出站名>      Tailscale 出站的名字 (默认 Tailscale)
    --local-api          额外加一条 100.100.100.100/32 (Tailscale 的本地接口地址)
`tailscale status --json` 的内容也可以从标准输入传入。
"""

import json
import re
import subprocess
import sys


def main():
    args = sys.argv[1:]
    ips_file, name, local_api = None, 'Tailscale', False
    i = 0
    while i < len(args):
        if args[i] == '--ips' and i + 1 < len(args):
            ips_file, i = args[i + 1], i + 2
        elif args[i] == '--name' and i + 1 < len(args):
            name, i = args[i + 1], i + 2
        elif args[i] == '--local-api':
            local_api, i = True, i + 1
        else:
            sys.exit('不认识的参数: %s\n\n%s' % (args[i], __doc__))
    if sys.stdin.isatty():
        try:
            raw = subprocess.run(['tailscale', 'status', '--json'], capture_output=True, timeout=20).stdout
        except (OSError, subprocess.TimeoutExpired):
            sys.exit('运行 tailscale status 失败: 请确认这台电脑已登录 tailnet, 或者把命令输出从标准输入传入')
    else:
        raw = sys.stdin.buffer.read()
    try:
        status = json.loads(raw.decode('utf-8'))
    except ValueError:
        sys.exit('输入不是合法的 JSON (需要 tailscale status --json 的输出)')

    peers = []
    for p in (status.get('Peer') or {}).values():
        for ip in p.get('TailscaleIPs') or []:
            if ':' not in ip:
                host = re.sub(r'[^A-Za-z0-9._-]+', '-', str(p.get('HostName') or '')).strip('-')
                peers.append((host, ip))
    if not peers:
        sys.exit('没有找到任何设备 (Peer)。tailnet 里只有本机时, 不需要地址规则。')
    peers.sort()

    if ips_file:
        with open(ips_file, 'w', encoding='utf-8') as f:
            f.write('\n'.join(ip for _, ip in peers) + '\n')
        print('已把 %d 个设备地址写入 %s' % (len(peers), ips_file), file=sys.stderr)
        return 0

    print('# 按设备列出 tailnet 设备的 Tailscale 地址 (每台一条); 设备清单变化后重新生成本片段')
    for host, ip in peers:
        print('- IP-CIDR,%s/32,%s,no-resolve%s' % (ip, name, '  # %s' % host if host else ''))
    if local_api:
        print('- IP-CIDR,100.100.100.100/32,%s,no-resolve  # Tailscale 本地接口' % name)
    return 0


if __name__ == '__main__':
    sys.exit(main())
```







## 附录 C · Clash Meta for Android 的内部机制（源码 v2.11.33）

以下事实都从 `MetaCubeX/ClashMetaForAndroid` 的源码逐文件核对过，版本与实测手机一致。换版本时请重新核对。

加载一份配置时，CMFA 依次做这些事：

1. **清空**配置里的 `external-controller` 和 `external-controller-tls`。所以诊断接口只能靠覆写里的那一条，写进 YAML 没有用。`secret` 不会被清空。
2. **叠加全局覆写**。覆写是 App 级别的一份设置，对**每一份配置**都生效，不是每份配置各一套。
3. 清空 `interface-name` 和 `routing-mark`。
4. 把 `profile.store-selected` 设为 false，`store-fake-ip` 设为 true。
5. **处理 DNS**。如果叠加覆写之后 `dns.enable` 不是 true，就把整个 `dns` 段替换成内置 DNS：mihomo 的默认值，再加上下面这些：
   - `enhanced-mode: fake-ip`，`fake-ip-range: 28.0.0.0/8`
   - `nameserver: [223.5.5.5, 119.29.29.29, 8.8.4.4, 1.0.0.1]`，然后追加 `system://`
   - `default-nameserver: [114.114.114.114, 223.5.5.5, 8.8.8.8, 1.0.0.1]`
   - 13 条 `fake-ip-filter`（见附录 A.2）
6. 关掉配置里的 `tun`，去掉 tproxy、redir、tun 类型的监听器。VPN 网卡由 App 自己管理。
7. **把每个规则集的文件路径改到这份配置自己的目录下。** 所以新导入的配置第一次加载时要重新下载全部远程规则集。下载失败不会让加载失败，但那个规则集会是空的。
8. 配置里必须有 `proxies` 或 `proxy-providers`，否则报错。

和导入、选择有关的几个事实：

- **分组的选择按「配置 + 分组」分别保存**，每次加载配置后由 App 重新套用。新导入的配置没有任何保存的选择，每个分组默认选第一个成员。用接口 `PUT /proxies/<分组名>` 改的只是运行期的值，不会被保存；在界面上点一次才会。
- **修改覆写并离开覆写页，会触发当前配置重新加载**（VPN 不中断）。在配置页点另一份配置，会加载那一份。每次加载之后选择都可能被重置。
- **深链** `clash://install-config?url=<地址>&type=url|file&name=<名称>&update-interval=<分钟>`：`type` 不写或写错按 URL 型处理；`update-interval` 小于 15 分钟按 0 处理（即永不自动更新）。发出后 App 创建一份草稿并打开它的属性页，必须点「保存」才会落盘。
- **文件型草稿**只建一个 0 字节的 `config.yaml`。点「保存」时，只有这个文件不存在才会去下载（用深链带进来的地址）；文件已经存在就只做校验，所以占位文件必须先换成真正的内容。属性页的「浏览文件」打开的是 App 内置的文件管理器（不是系统分享框）。在它的根目录里，工具栏上的「新建」按钮和文件菜单里的「重命名」「删除」都是隐藏的；`config.yaml` 的菜单里只有「导入」（它用系统文件选择器选一个文件，把内容覆盖进 `config.yaml`）。URL 型配置在这个界面里连「导入」也没有。这一段已经实测确认。
- **URL 型配置**不带更新间隔就永不自动更新。手动点「更新」时，如果下载失败，失败发生在写文件之前，现有配置不受影响。属性页里不能修改配置的类型。
- **删除配置没有二次确认。**
- **内嵌模式下 `PUT`/`PATCH /configs` 返回 405**，不能用接口热加载配置，只能在 App 里导入。
- Tailscale 的状态目录（`state-dir`）在内核的固定目录下，不随配置走。删掉这份配置不会丢掉已经登录的设备身份。

## 附录 D · 诊断接口速查

手机上的 Clash 内核开着一个诊断接口，在手机的 shell 里直接访问（默认地址 `127.0.0.1:9090`）：

```bash
adb -s <serial> shell "curl -s -m 10 -H 'Authorization: Bearer <密钥>' 'http://127.0.0.1:9090/version'"
```

`scripts/clash_api.sh` 是它的封装。地址里带 `&` 时必须用单引号包住整个地址，否则会被手机上的 shell 截断。

| 接口 | 用途 | 备注 |
|---|---|---|
| `GET /version` | 内核是否在运行 | 没有应答 = 内核没在运行 |
| `GET /proxies` | 所有分组和节点 | 分组有 `all`（成员）和 `now`（当前选择） |
| `GET /proxies/<名字>` | 单个节点或分组 | |
| `GET /rules` | 生效中的规则 | **IP-CIDR 规则的 `type` 是全大写的 `IPCIDR`**，不是 `IpCidr` |
| `GET /providers/rules` | 规则集 | 看每个的 `ruleCount` 是否大于 0 |
| `GET /configs` | 生效中的通用设置 | 不含 DNS |
| `GET /dns/query?name=<域名>&type=A` | 用内核的 DNS 查询一次 | 返回真实的上游结果，不是 fake-ip。用它判断 `*.ts.net` 是否交给了 Tailscale |
| `GET /logs?level=info` 或 `debug` | 日志流 | 每行一个 JSON，只出新内容，不回放历史 |
| `PUT /proxies/<分组名>` | 运行期切换分组选择 | 不持久 |
| `PUT /providers/rules/<名字>` | 重新下载某个规则集 | |

内核日志里和 Tailscale 有关的几行（`<节点名>` 是配置里 Tailscale 出站的名字）：

| 日志 | 含义 |
|---|---|
| `[TCP] ... --> 名字:端口 match DomainSuffix(ts.net) using <节点名>` | 一条按设备名的连接已经通过 Tailscale **连上了** |
| `[TCP] ... --> 100.x.x.x:端口 match IPCIDR(...) using <节点名>` | 一条按地址的连接已经连上了（括号里是命中的地址规则：整段写法是 `100.64.0.0/10`，按设备写法是 `<地址>/32`） |
| `dial <节点名> (match ...) ... error: connect tcp ...: connection refused` | 数据包到达了对方，但对方端口是关闭的 |
| `dial <节点名> ... error: ... i/o timeout` | 走了 Tailscale 但对方没有应答 |
| `[Tailscale](<节点名>) ...` | 内嵌 Tailscale 自己的日志（debug 级别更详细） |
| `[ICMP] ... --> 地址:0 using DIRECT` | 内核对 ping 的处理：一律直接从真实网络发出，不走规则，也不进任何出站 |
| `[ICMP] ... --> 地址:0 using fake ping echo` | 目标是 fake-ip 地址，内核自己伪造了 ping 的应答 |

## 附录 E · 验证状态清单

诚实起见，把「验证到什么程度」列清楚。

**在真机上完整验证过（一加 PKR110，CMFA 2.11.33）**

- URL 型深链导入的全流程：反向映射 → 深链 → 点「保存」→ 激活。
- 文件型导入的全流程：深链新建草稿 → 「浏览文件」→「导入」→ 系统文件选择器 → 「保存」→ 激活，以及事后改名称。
- 两种地址规则的写法都验证过：整段写法下，按设备名和按地址都能通过 Tailscale 出站访问真实设备；改成按设备写法之后同样可以，而且不在清单里的 `100.64/10` 地址走回了原来的规则。
- 覆写里的 DNS 策略从「使用内置」改成「不修改」，并把 `dns` 段改写成内置 DNS 的等价写法后，分流回归 61/61 一致。
- 用 auth key 静默登录；节点出现在管理后台；从另一台设备 `tailscale ping` 它有回应。
- 文章里的 6 个脚本：`verify_merged.py` 跑过 32 个测试用例（整段写法 21 个，按设备写法 11 个，其中一例就是真机上实际导入的那份配置）；`peer_rules.py` 在一台已加入 tailnet 的 Mac 上运行过；其余 4 个都在真机上运行过。

**从源码推导，没有在真机上验证**

- 「＋ → 文件」这个入口（后面的导入步骤已经验证）；「复制」现有配置的路径。
- 手机经局域网地址（而不是 adb 反向映射）下载配置。

**没有测试**

- 移动网络下的表现。实测机的移动数据是关着的，没能在蜂窝网络下验证；长时间运行的稳定性和耗电也没有数据。
- 用登录链接（不写 auth-key）登录。
- 子网路由（`accept-routes: true`）、出口节点（`exit-node`）。
- `dialer-proxy`（让 Tailscale 的控制连接经由机场节点）。手机到 Tailscale 控制服务器不通时可以试。
- 自建 Headscale（`control-url`）。
- 其他的手机型号、Android 版本、CMFA 版本。
- Tailscale 的 MagicDNS 名字解析在没开 MagicDNS 的 tailnet 上的表现。

**没有验证，也不在本方案的范围内**

- 其他设备反向访问手机（实测连接会被拒绝）。
- Taildrop。

## 附录 F · 参考与前人工作

本方案的**核心做法不是本文首创**：使用 mihomo 原生的 Tailscale 出站，并加上 `ts.net` 域名规则和 Tailscale 地址规则，这些在下面的公开资料里都已经有了。本文新增的是：按设备的地址规则（用来避开整段写法的副作用）、安卓端的实测经验、排错知识和验收工具。开源或转发时，请一并保留这些出处。

| 资料 | 内容 | 和本文的关系 |
|---|---|---|
| [mihomo 文档：Tailscale 出站](https://wiki.metacubex.one/config/proxies/tailscale/) | 出站的全部字段和惰性连接的说明 | 本方案的基础。 |
| [mihomo Tailscale 教程](https://core-tutorial.everywhere-proxy.com/mihomo/tailscale) | 出站字段的讲解，出口节点和 Headscale 的示例 | 只讲出站，不涉及规则、DNS 和安卓端。 |
| [seewhy：在 FlClash Android 中使用 Tailscale](https://seewhy.me/posts/flclash-android-tailscale) | 同样使用原生出站；规则是 `IP-CIDR,100.64.0.0/10` 和 `DOMAIN-SUFFIX,ts.net`，都带 `no-resolve`，要求尽量靠前 | **域名规则、「放在最前」和 `no-resolve` 与本文一致，以这篇为先。** 它的地址规则是整段写法；没有涉及 DNS、惰性启动、ping 和验证。 |
| [kxxt：在 Android 上同时使用 Clash for Android 和 Tailscale](https://www.kxxt.dev/blog/clash-for-android-and-tailscale) | 早期的做法：以 root 运行用户态 tailscaled，再把它当 SOCKS5 节点；不支持 MagicDNS | 原生出站出现之前的路线，需要 root。 |
| [mihomo issue #3487](https://github.com/MetaCubeX/mihomo/issues/3487) | 提议内置 tailnet 规则集，自动跟随 tailnet 的变化；指出把整个 `100.64.0.0/10` 送进 Tailscale 会让非 tailnet 的 CGNAT 流量无法送达 | 整段写法的副作用来自这里。本文的「按设备」写法，是在这个提议合并之前的规避办法；它合并之后，手工写规则的步骤可以省掉。 |
| [sing-box 的 Tailscale endpoint](https://sing-box.sagernet.org/configuration/endpoint/tailscale) | 另一个内核里的等价实现，基于 sing-box 的安卓客户端可以使用 | 不想用 Clash Meta 的读者可以走这条路，本文没有测试。 |


---

*本文由 Agent 工作流实施并撰写，所有实测结论都有对应的命令输出作为依据。*

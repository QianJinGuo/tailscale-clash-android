# Questions & Answers ｜ 常见问题

## Does this need root? ｜ 需要 root 吗？
No. The Tailscale node is userspace code (tsnet) inside the mihomo core. 不需要。Tailscale 节点是内核里的用户态实现。

## Do I still need the Tailscale app? ｜ 还需要 Tailscale 官方 App 吗？
No — and don't open it while Clash runs; it steals the VPN slot. Uninstalling it is optional. 不需要；Clash 运行时别打开它（会抢走 VPN），卸不卸载随意。

## Why can't I ping devices from the phone? ｜ 为什么手机 ping 不通设备？
ICMP bypasses every Clash outbound, including Tailscale. Test over TCP/UDP (SSH, web, `ts_check.py`). Ironically `ping <device-name>` "works" — that reply is Clash faking it. ICMP 不走任何出站（包括 Tailscale），请用 TCP/UDP 测试；`ping 设备名` 显示"通"是 Clash 伪造的回应。

## Why does the admin console show my phone offline? ｜ 为什么后台显示手机离线？
The node is lazy: every Clash config reload closes it until the next tailnet-bound packet wakes it (~3 s, one DNS query suffices). It's by design, not a fault. 节点是惰性的：每次重新加载配置后会被关闭，直到下一条发往 tailnet 的流量把它唤醒（一次 DNS 查询即可）。这是设计如此，不是故障。

## Can other devices reach my phone? ｜ 其他设备能访问手机吗？
No — outbound only; inbound connections are refused. Taildrop too, is out of scope. 不能。只有出站；实测入站连接被拒绝，Taildrop 也不在范围内。

## Will a CMFA update break it? ｜ 升级 App 会失效吗？
No. The profile, override and Tailscale login state are user data; only uninstall/clear-data loses them. If a future mihomo removes the outbound type, you'd regenerate — no sign of that. 不会。配置、覆写、登录状态都是用户数据，只有卸载/清数据才会丢；除非 mihomo 移除这个出站类型（目前没有迹象）。

## What happens when my tailnet changes? ｜ tailnet 变化怎么办？
New devices stay reachable **by name** (the `ts.net` rule covers them); to reach them **by address**, regenerate the list (`peer_rules.py --ips`) and re-import. 新设备仍可按设备名访问；要按地址访问，重新生成清单并重新导入。

## Carrier CGNAT — why per-device rules? ｜ 为什么按设备写规则？
`100.64.0.0/10` is also carrier CGNAT space; the blanket rule blackholes that traffic on mobile data. Per-device `/32` has no side effect. See mihomo#3487. `100.64.0.0/10` 也是运营商 CGNAT 网段，整段写法会在移动网络下吞掉这类流量；按设备写 `/32` 没有副作用。见 mihomo#3487。

## Is this original? ｜ 这是原创吗？
No — mihomo's official `tailscale` outbound plus leading rules already exist; seewhy's FlClash guide published the same rules first. This repo adds per-device routing, verified Android-app knowledge, and the tooling. Details in `docs/REPORT.zh-CN.md` 附录 F. 不是。mihomo 官方出站加置顶规则早已存在，seewhy 的文章更早发表；本仓库增加的是按设备路由、安卓端实测经验和工具链，详见 docs/REPORT.zh-CN.md 附录 F。

## Does it work with sing-box? ｜ sing-box 行不行?
sing-box has its own [Tailscale endpoint](https://sing-box.sagernet.org/configuration/endpoint/tailscale) — different config format, same idea. This repo is Clash Meta only. sing-box 有自己的 Tailscale endpoint，思路相同、写法不同；本仓库只覆盖 Clash Meta。

## Tested on cellular? ｜ 移动网络测过吗？
Not on the author's phone (mobile data was off). With per-device rules the CGNAT concern is designed away, but real-world cellular behaviour is an open gap — verification reports welcome. 作者的手机没测过（移动数据没开）。按设备规则已在设计上避开 CGNAT 问题，但蜂窝下的实际表现是空白——欢迎提交实测报告。

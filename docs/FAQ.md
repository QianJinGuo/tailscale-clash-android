# Questions & Answers

## Does this need root?
No. The Tailscale node is userspace code (tsnet) inside the mihomo core.

## Do I still need the Tailscale app?
No — and don't open it while Clash runs; it steals the VPN slot. Uninstalling it is optional.

## Why can't I ping devices from the phone?
ICMP bypasses every Clash outbound, including Tailscale. Test over TCP/UDP (SSH, web, `ts_check.py`). Ironically `ping <device-name>` "works" — that reply is Clash faking it.

## Why does the admin console show my phone offline?
The node is lazy: every Clash config reload closes it until the next tailnet-bound packet wakes it (~3 s, one DNS query suffices). By design, not a fault.

## Can other devices reach my phone?
No — outbound only; inbound connections are refused in practice. Taildrop is out of scope too.

## Will a CMFA update break it?
No. The profile, override and Tailscale login state are user data; only uninstall/clear-data loses them. If a future mihomo removes the outbound type, you'd regenerate — no sign of that.

## What happens when my tailnet changes?
New devices stay reachable **by name** (the `ts.net` rule covers them); to reach them **by address**, regenerate the list (`peer_rules.py --ips`) and re-import.

## Carrier CGNAT — why per-device rules?
`100.64.0.0/10` is also carrier CGNAT space; the blanket rule blackholes that traffic on mobile data. Per-device `/32` has no side effect. See [mihomo#3487](https://github.com/MetaCubeX/mihomo/issues/3487).

## Is this original?
No — mihomo's official `tailscale` outbound plus leading rules already exist; [seewhy's FlClash guide](https://seewhy.me/posts/flclash-android-tailscale) published the same rules first. This repo adds per-device routing, verified Android-app knowledge, and the tooling. Details in the guide's *Credits & prior art* section.

## Does it work with sing-box?
sing-box has its own [Tailscale endpoint](https://sing-box.sagernet.org/configuration/endpoint/tailscale) — different config format, same idea. This repo is Clash Meta only.

## Tested on cellular?
Not on the author's phone (mobile data was off). With per-device rules the CGNAT concern is designed away, but real-world cellular behaviour is an open gap — verification reports welcome.

## Is there a Chinese version of the docs?
No. The repo is English-only by design. Where the guides describe a tap, the on-screen label of the Chinese CMFA UI is quoted in parentheses (e.g. the button labeled 保存 = "Save"), so phones with a Chinese UI are fully covered — those strings are operation data, not documentation language.

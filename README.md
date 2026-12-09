# Tailscale × Clash Meta for Android

**Run Tailscale and Clash Meta at the same time on one Android phone — without root.**

[![CI](https://github.com/QianJinGuo/tailscale-clash-android/actions/workflows/ci.yml/badge.svg)](https://github.com/QianJinGuo/tailscale-clash-android/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Android%20%7C%20any%20Clash%20Meta-blue)](#requirements)
[![Tested on](https://img.shields.io/badge/tested-CMFA%202.11.33%20%2F%20Android%2016-green)](#verified)

## Why

Android allows exactly **one** VPN at a time. Opening the official Tailscale app — even just to look at it — silently revokes Clash Meta's VPN and your proxy goes down.

But you don't need the Tailscale app. mihomo (the Clash Meta core) ships a **native `type: tailscale` outbound**: a userspace Tailscale node (tsnet) living *inside* your proxy core. Clash Meta stays the only VPN; your existing rules, groups and node picks are untouched; and the phone can reach your tailnet.

```
Phone (one VPN: Clash Meta)
│
▼  every packet enters the mihomo core
┌──────────────── rule matching ────────────────┐
│  *.ts.net                    → Tailscale      │ ← added, must be first
│  each tailnet device /32     → Tailscale      │ ← added, must be first
│  everything else             → unchanged      │
└──────┬───────────────────┬───────────────┬────┘
       ▼                   ▼               ▼
  Tailscale outbound   existing groups   DIRECT
  (userspace tsnet)    (your nodes)      (unchanged)
       │                   │               │
       ▼                   ▼               ▼
  tailnet devices       internet         LAN / CN
```

![Architecture](docs/images/architecture.svg)

- **No root, no kernel modules, no second VPN.** WireGuard crypto, NAT traversal, relays and MagicDNS are all userspace code inside the mihomo core. The only system interface it uses is the VPN slot Clash Meta already holds.
- **Lazy start.** The node boots on the first packet routed to it, then stays up until Clash reloads its config.
- **Two-minute rollback.** Your original profile is never modified.

## Quick start

You need: a phone running [Clash Meta for Android](https://github.com/MetaCubeX/ClashMetaForAndroid) (tested 2.11.33 / core `alpha-ac017cd`), a [Tailscale](https://login.tailscale.com) account, a computer with Python, and (for the automated path) adb. The diagnostic API is read through `adb forward`, so the phone needs no `curl` for it; the phone-side network probes do need `curl` on the phone, and the UI automation assumes a Chinese-language system (see [Requirements](#requirements)).

```bash
# 1) Generate the merged config from your current profile ("only additions", nothing else changes)
python3 scripts/peer_rules.py --ips peers.txt        # on any computer already in your tailnet
python3 scripts/make_config.py --in original.yaml --out merged.yaml \
    --hostname my-phone --auth-key-file key.txt --peers peers.txt --pin tcp-concurrent,sniffer

# 2) Import it into Clash Meta and activate it
#    (automated: docs/AGENT-GUIDE.md walks your agent through every adb step)

# 3) Wake the Tailscale node and verify everything
CLASH_SERIAL=<serial> CLASH_SECRET=<secret> python3 scripts/ts_check.py my-laptop.example.ts.net
```

Passing acceptance looks like:

```text
[pass] Clash core is running — alpha-ac017cd-cmfa-2.11.33.meta
[pass] The config has a Tailscale outbound — type=Tailscale, udp=True
[pass] Tailscale rules sit first — 31 rules; #1 DomainSuffix ts.net -> Tailscale; address rules: per-device, 8 × /32
[pass] Remote rule providers downloaded — 7 non-empty
[pass] Tailscale node started and logged in — my-laptop.example.ts.net resolves to 100.x.y.z: answered by MagicDNS
[pass] Proxy works — https://www.gstatic.com/generate_204 -> HTTP 204
[pass] Target my-laptop.example.ts.net:22 reachable — kernel log: [TCP] … match DomainSuffix(ts.net) using Tailscale
Summary: 7 passed, 0 failed, 0 skipped
```

New to Tailscale? Generate an auth key at `login.tailscale.com/admin/settings/keys` (do **not** tick *ephemeral*). After the node appears, open `login.tailscale.com/admin/machines` and **disable key expiry** for it — otherwise it drops off the tailnet when the key expires. Then never open the official Tailscale app again: it steals the VPN slot.

## What you get

| Script | What it does |
|---|---|
| `make_config.py` | One command: merges Tailscale into your existing config ("only additions", nothing else changes), then verifies itself |
| `verify_merged.py` | Static proof that the merged config *only adds* — every original proxy, rule, group, provider and top-level key byte-compared, 32 test cases |
| `peer_rules.py` | Generates per-device address rules from `tailscale status --json` |
| `ts_check.py` | Acceptance: core up, rules first, node logged in (strong evidence), proxy works, target reachable — reads the phone's real state, prints a pass/fail table |
| `route_probe.py` | Routing regression: probes ~60 real sites before and after, diffs "rule + group" per domain |
| `clash_api.sh` / `ui_find.py` | Thin wrappers around the diagnostic API and uiautomator dumps, used by the guide |

```bash
python3 -m unittest discover -s tests        # 88 tests, no phone needed
```

The test-suite drives every script through a **fake `adb`** with a canned phone: MagicDNS answers, per-device routing, a refused port, a device that never answers. The generator was also validated against a real-world 8 KiB airport profile: its output is byte-equivalent (parsed) to the config running on the author's phone.

## Why per-device rules, not the whole /10

The common one-liner `IP-CIDR,100.64.0.0/10,Tailscale,no-resolve` has a catch: **carrier CGNAT uses the same range**. On mobile data, traffic to CGNAT addresses gets sucked into Tailscale and dies. Listing each tailnet device as its own `/32` has no side effect; brand-new devices are still reachable by MagicDNS name, and you regenerate the list when your tailnet changes. Both styles are supported (`--peers` / `--whole-range`) — pick per-device. See [mihomo#3487](https://github.com/MetaCubeX/mihomo/issues/3487) (a built-in tailnet rule-provider is proposed in [#3489](https://github.com/MetaCubeX/mihomo/pull/3489); once it merges, the manual list becomes unnecessary).

## Known behaviour (not bugs)

- `ping` to tailnet devices **never** works from the phone — ICMP bypasses every outbound, including Tailscale (the core logs `[ICMP] … using DIRECT`). Test over TCP/UDP. Ironically, `ping <device-name>` "works" — that reply is Clash faking it.
- The admin console shows the phone **offline** most of the time. The node is lazy: every config reload closes it until the next tailnet-bound packet wakes it (a single DNS query suffices).
- Other devices **cannot reach the phone** (outbound-only), and Taildrop is out of scope.
- The override's DNS strategy is **global** in Clash Meta for Android: set it to *Don't modify* or the app silently replaces your whole `dns:` block — including the MagicDNS policy.

Full agent-runnable walkthrough:
Full agent-runnable walkthrough: [docs/AGENT-GUIDE.md](docs/AGENT-GUIDE.md) · FAQ: [docs/FAQ.md](docs/FAQ.md)

## Verified

Everything below was verified on a real device (OnePlus PKR110, Android 16, CMFA 2.11.33, unrooted, 2026-12-07 → 12-09) with command output as evidence — not from documentation:

- File-type import through the app (deep link → built-in file manager → system picker → save), plus renaming; URL-type import too
- Real-device access **by MagicDNS name and by address**: kernel log `match DomainSuffix(ts.net) using Tailscale` / `match IPCIDR(<ip>/32) using Tailscale`, real SSH banner from a laptop; closed ports return `connection refused` (= packet arrived)
- Routing regression: **61/61 domains** hit identical rules+groups vs. the pre-migration baseline, re-confirmed after switching to per-device rules
- Silent auth-key login; wake-up after reload in ~3 s; `100.64/10` addresses outside the device list now fall through to the original rules
- Cellular: **untested** (the test phone's mobile data is off) — that's the honest gap

## Requirements

- Clash Meta for Android 2.11.33+ with a mihomo core that has the `tailscale` outbound (check: import the config; if `/proxies/Tailscale` is missing, your core lacks it)
- Tailscale account (self-hosted Headscale should work via `--control-url`, untested)
- Python 3.10+ for the scripts (only `make_config.py` / `verify_merged.py` need PyYAML); adb only for automation
- **Phone-side `curl`** for the network probes: `ts_check.py` tests the proxy and dials the target from the phone, and `route_probe.py` makes the phone visit each host. Most stock Android builds do not ship `curl`; install it or skip those probes. The diagnostic API itself goes through `adb forward` and needs no phone-side `curl` — the scripts report an explicit "phone-side curl is missing" message instead of a dead core.
- **System language:** the UI automation in [docs/AGENT-GUIDE.md](docs/AGENT-GUIDE.md) taps labels from a Chinese-language system (e.g. 浏览文件, 导入, 保存). On another language, use the equivalent labels and re-verify each screen with `ui_find.py`; a CMFA UI redesign can invalidate the labels the same way.
- **Android keep-alive:** disable battery optimization for Clash Meta for Android, allow background activity, and lock it in the recents screen (on vendor ROMs, allow auto-start). Without this, Android can kill the core — and with it the VPN and the Tailscale node — while the screen is off.

## Contributing & security

PRs welcome — see [CONTRIBUTING.md](CONTRIBUTING.md). Found a security issue? [SECURITY.md](SECURITY.md). Merged configs contain real credentials: never commit, paste or screenshot them.

## Credits & prior art

The core idea is **not ours** — it is mihomo's official [`tailscale` outbound](https://wiki.metacubex.one/config/proxies/tailscale/), and [seewhy's FlClash guide](https://seewhy.me/posts/flclash-android-tailscale) already published the same leading rules. Earlier routes: [kxxt's root + SOCKS5 setup](https://www.kxxt.dev/blog/clash-for-android-and-tailscale), [sing-box's Tailscale endpoint](https://sing-box.sagernet.org/configuration/endpoint/tailscale). What this repo adds: per-device routing, the verified Android app knowledge, and the tooling. The full comparison table lives in [docs/AGENT-GUIDE.md](docs/AGENT-GUIDE.md) (*Credits & prior art*).

## Star history

[![Star History Chart](https://api.star-history.com/svg?repos=QianJinGuo/tailscale-clash-android&type=Date)](https://star-history.com/#QianJinGuo/tailscale-clash-android&Date)

## License

[MIT](LICENSE)

# Agent Guide — Tailscale × Clash Meta for Android

Give this file to your coding agent together with your inputs. It is self-contained: the agent needs no other context.

---

## Instruction for the agent (copy this)

```text
I want Tailscale and Clash Meta for Android (CMFA) to coexist on my Android phone.
Follow AGENT-GUIDE.md exactly.

Rules:
1. Read the whole guide before doing anything. Wherever it says "source-derived, not verified",
   tell me first and get my consent before using that path.
2. I will provide: my current Clash config (YAML file or subscription URL), a Tailscale auth key
   (or I choose the login-link mode), the new device name, and one online tailnet device for
   acceptance testing. If anything is missing, ask me — do not invent it.
3. Before touching the phone, show me the exact steps and the rollback plan. If you hit something
   the guide does not cover, an error, a lock screen, or an unfamiliar UI, stop and ask me.
   Do not guess. Do not pretend success.
4. After every step, confirm by reading the phone's real state with the scripts and commands from
   this guide — never by interpreting screenshots, never by asserting.
5. Hard lines:
   - Never open the official Tailscale app (it steals Clash's VPN slot).
   - Never delete or modify my existing profile; never clear CMFA's data or uninstall it; never reboot the phone.
   - Never tap the reset icon on the override page.
   - Never run adb kill-server.
   - Never choose any target in a system share sheet (it would leak credentials).
   - Never write config contents, node info or secrets into your replies or into any persisted file.
6. Deliver to me: the acceptance scripts' full output (masked), what you changed, the rollback steps,
   and anything you noticed that I should know even though I did not ask.
```

## Inputs to collect from the user

| Input | Notes |
|---|---|
| Current Clash config (YAML) | The profile **currently active on the phone**. File or subscription URL. |
| Auth key | Generate at `login.tailscale.com/admin/settings/keys`; do **not** tick *ephemeral*. |
| New device name | Lowercase letters, digits, hyphens, e.g. `my-phone-clash`. |
| Acceptance target | One online device's MagicDNS name (`my-laptop.example.ts.net`) or `100.x.x.x` address. |
| Tailnet domain (optional) | e.g. `example.ts.net`; makes "node is up" provable without a target. |
| External-controller secret | The one configured in CMFA's override settings. |

Also tell the user: after the node is up, disable key expiry for it in `login.tailscale.com/admin/machines`, and never open the official Tailscale app again.

## Requirements on the computer

- `adb` (Android platform tools) — only for the automated path
- Python 3.10+; only `make_config.py` / `verify_merged.py` need PyYAML (`uv run --with pyyaml` is the easiest)
- CMFA's external controller configured: *Settings → Override → External Controller* = `127.0.0.1:9090`, plus a secret

Two adb lessons learned the hard way:

- **Never run `adb kill-server`.** The restarted server generates a new key; the phone must re-authorize. If the phone disconnects, check `adb devices` first and report honestly.
- **A background process inside one `adb shell` command must redirect its output to a file**, otherwise the command never returns.

## Requirements on the phone

- **`curl` for the network probes.** `ts_check.py` tests the proxy and dials the target from the phone, and `route_probe.py` makes the phone visit each host. Most stock Android builds do not ship `curl`; install it (e.g. Termux) or skip those probes. The diagnostic API itself is reached through `adb forward` and needs no phone-side `curl`; the scripts print an explicit "phone-side curl is missing" error instead of pretending the core is down.
- **System language.** The UI automation below taps labels from a Chinese-language system (浏览文件, 导入, 保存, …). On another language, match the equivalent labels and re-verify each screen with `ui_find.py`; after a CMFA UI update, dump the screen and locate the control before tapping.
- **Battery and background.** Disable battery optimization for CMFA, allow background activity, and lock CMFA in the recents screen (on vendor ROMs, allow auto-start). Otherwise Android can kill the core while the screen is off, taking the VPN and the Tailscale node with it.

## Environment variables

```bash
export CLASH_SERIAL=<serial>     # from `adb devices`
export CLASH_SECRET=<the external-controller secret>
adb devices                      # must show `device`; if `unauthorized`, ask the user to tap "allow" on the phone
./scripts/clash_api.sh /version  # should print {"meta":true,"version":"..."}
```

`ts_check.py` also understands `TS_TAILNET=example.ts.net` (strong "node is up" evidence without a target name), `TS_NAME=Tailscale` (the outbound's name if you renamed it), and `TEST_URL`.

## Steps

### Step 0 · Connect, record the baseline (read-only)

```bash
./scripts/clash_api.sh /configs   # note mode, mixed-port, ipv6, tcp-concurrent, unified-delay, sniffing
./scripts/clash_api.sh /proxies   # note each group's current selection (now)
./scripts/clash_api.sh /rules     # note the rule count
./scripts/route_probe.py run --out before.txt
```

Also note the override's DNS strategy (*Settings → Override → DNS → Strategy*); step 4 needs it.

### Step 1 · Obtain and cross-check the original config

Get it from the user (file or subscription URL), or from CMFA itself (file-type profile → card menu → edit → *Browse files* → export; URL-type → edit shows the subscription URL — this path is source-derived, not verified).

Cross-check against the phone:

```bash
./scripts/clash_api.sh /rules    # count, first and last rule must match the YAML; group sizes too
```

Mismatch = it is not the active profile; ask the user, do not proceed. The file contains real credentials: never print it, never send it anywhere.

### Step 2 · Generate the merged config

```bash
# on any computer already in the tailnet:
python3 scripts/peer_rules.py --ips peers.txt

python3 scripts/make_config.py --in original.yaml --out merged.yaml \
    --hostname my-phone --auth-key-file key.txt --peers peers.txt --pin tcp-concurrent,sniffer
```

`make_config.py` only ever **adds**: one outbound, the leading rules, the DNS policy — everything else is byte-compared by its built-in self-check (`verify_merged.py`, exit code 0 = OK). Address rules default to **per-device `/32`** (no carrier-CGNAT side effects); `--whole-range` is the simpler but flawed alternative. The computer running `peer_rules.py` is included too (it is `Self`, not `Peer`, in `tailscale status`); pass `--exclude <phone-name>` if you do not want the phone's own node in the list. If the original `dns:` block was never active (`enable: false` / absent), the tool replaces it with the CMFA built-in DNS equivalent plus the MagicDNS policy — that is what the app was really using.

Before touching the phone, confirm with the user: what will change, the rollback (section below), and the DNS reasoning.

### Step 3 · Import and activate (automated path)

**Method A — file-type import (verified end-to-end on v2.11.33, recommended):**

```bash
adb -s <serial> push merged.yaml /sdcard/Download/merged.yaml
# register it with the media library, otherwise the picker may not show it:
adb -s <serial> shell "content call --uri content://media/external/file --method scan_file --arg /storage/emulated/0/Download/merged.yaml"
# the url parameter is mandatory but unused for file-type drafts:
adb -s <serial> shell "am start -a android.intent.action.VIEW -d 'clash://install-config?url=http%3A%2F%2F127.0.0.1%3A8765%2Fmerged.yaml&type=file&name=TS-Clash'"
```

Then on the phone (every tap verified with `ui_find.py` / screenshots):

1. Properties page → **Browse files** (浏览文件)
2. ⋮ next to `配置文件.yaml` (0 Bytes) → **Import** (导入)
3. System picker → find the pushed file. The picker's "Downloads" root only lists media-indexed files and refreshes late; the reliable path is *Show root* → the phone itself → `Download`
4. Back — the file size should now match the config; back to the properties page
5. **Save** (保存) — a short "downloading external resources" runs; the active profile is not interrupted
6. Profiles page → **tap the new card** to activate

These labels come from a Chinese-language system; see *Requirements on the phone* for the language caveat and the `ui_find.py` fallback when the UI changes.

Then **delete the pushed file from the phone** (`adb shell rm /sdcard/Download/merged.yaml`) — it holds credentials.

Renaming (also verified): card ⋮ → Edit → pencil next to *Name* → change → Confirm → Save.

**Method B — URL-type import (verified, fewest steps):** serve the file from the computer over `adb reverse` and let the app download it (`type=url`). Result is a *subscription-type* profile whose URL dies after import; do not tap Update on it later. Method A exists precisely to avoid this.

**Two hard-won warnings:** a fresh file-type draft contains only a **0-byte placeholder** — saving it without importing content fails with "profile does not contain `proxies` or `proxy-providers`". And **deleting a profile has no confirmation** — before every tap in the profiles list, verify which card you are on. A reliable tell: only URL-type profiles have *Update* in their card menu.

**Activate-then-verify:**

```bash
./scripts/clash_api.sh /proxies/Tailscale   # type should be Tailscale
./scripts/clash_api.sh /rules               # #1 DomainSuffix ts.net; then per-device /32 rules
./scripts/clash_api.sh /providers/rules     # every HTTP provider's ruleCount > 0 (else PUT /providers/rules/<name>)
```

### Step 4 · Let the config's own DNS take effect

*Settings → Override → DNS → Strategy*:

| Setting | Effect |
|---|---|
| 不修改 / Don't modify | leaves the config's `dns:` block alone |
| 强制启用 / Force enable | only sets `dns.enable: true` |
| 使用内置 / Use built-in | sets `enable: false`, then **replaces the whole `dns:` block with the app's built-in DNS** — the MagicDNS policy would be dropped |

If it was already *Don't modify* / *Force enable*: nothing to do (the tool guarantees `enable: true`). If it was *Use built-in* (the verified phone's case): switch to *Don't modify*; leaving the page reloads the current profile. **Warn the user this override is global** — other profiles will start using their own `dns:` blocks too. Never tap the reset icon on this page.

### Step 5 · Restore group selections

A fresh profile has no saved selections; every group falls back to its first member. Selections are stored **per profile** and can only be persisted by **tapping the row in the UI** (API `PUT /proxies/<group>` is runtime-only). CMFA → Proxies → group tab → tap the user's original node, for each group. The node list is a custom-drawn widget — not in the UI tree; use screenshots and verify after every tap.

```bash
./scripts/clash_api.sh '/proxies/<group>'   # now must match the baseline
```

### Step 6 · Start the Tailscale node

```bash
./scripts/clash_api.sh '/dns/query?name=probe-check.<tailnet-domain>&type=A'
```

Lazy start: first query may take ~15 s or time out; retry up to 3 times. Strong evidence the node is up and logged in: a real device name resolves to `100.x`, **or** a nonexistent name under your tailnet returns NXDOMAIN whose SOA mname is your tailnet domain. `probe-check.ts.net` (without your domain) is weak evidence — public DNS can answer the same way. With auth-key the login is **silent** (no "To authenticate" banner anywhere); confirm via the admin console or the resolving target. Without auth-key, the core logs a login URL at debug level (`grep -o 'https://login[^"\\]*'`) — that mode is untested.

**When does it go down?** (verified) Every config reload closes the outbound — the console shows a grey dot and `tailscale ping` from other devices times out — until the phone sends tailnet traffic again. One DNS query wakes it in ~3 s; the waking query itself may return SERVFAIL (DNS not ready yet), that is not an error.

### Step 7 · Acceptance

```bash
python3 scripts/ts_check.py my-laptop.example.ts.net   # or an address, or nothing (skips reachability)
./scripts/route_probe.py run --out after.txt
./scripts/route_probe.py compare before.txt after.txt
./scripts/clash_api.sh /configs
```

All read-only. Passing = every `ts_check.py` line `[pass]` with `0 failed` (core running, outbound present, leading rules correct, providers downloaded, node up with strong evidence, proxy 204, target reachable); `route_probe.py compare` reports `0 differences` (one-sided hosts are usually transient network misses; hosts present on both sides must match); `/configs` matches the baseline. A closed port on the target still proves reachability (`dial Tailscale … connection refused` = the packet arrived). If the target address is not in the per-device list, the script says so.

Finally remind the user: disable key expiry in the admin console; never open the official Tailscale app.

## Rollback

The original profile was never touched:

1. Tap the original profile card (activates it).
2. If step 4 changed the override DNS strategy, set it back (the verified phone: *Use built-in*).

```bash
./scripts/clash_api.sh /rules             # count back to the original
./scripts/clash_api.sh /proxies/Tailscale # not found
./scripts/ts_check.py                     # outbound check failing is expected here
```

The imported profile may stay or be deleted (deletion has **no confirmation**). The Tailscale machine identity lives in the core's data dir and survives profile deletion — re-importing later does not need a re-login. After rollback the proxy works but Tailscale access is gone.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `/version` no answer | Clash not running, or external controller unconfigured | start Clash on the main screen; check Override → External Controller / Secret |
| Phone totally offline after a Wi-Fi toggle | CMFA stops the core when there is no network at all | check `settings get global mobile_data` **before** turning Wi-Fi off; after the network returns, reopen the app, then `/version` |
| `/proxies/Tailscale` missing | profile not active, or the core lacks the outbound | activate the card; check the core log for unknown proxy types |
| Save fails with `profile does not contain proxies` | file-type draft with only the 0-byte placeholder | import content first (Method A steps 2–4), or use Method B |
| A `100.x` connection goes DIRECT | leading rules not first, or the device is not in the per-device list | check `/rules`; add the device or use its name |
| New device unreachable by address | not in the generated rule list | regenerate with `peer_rules.py` and re-import; by name it already works |
| File picker can't see the pushed file | "Downloads" root only lists media-indexed files | run the `scan_file` command from step 3, or navigate: *Show root* → phone → `Download` |
| `*.ts.net` queries never answer | node not up; DNS strategy still *Use built-in*; control plane unreachable | retry with pauses; switch to *Don't modify*; try `dialer-proxy: <group>` on the outbound (untested) |
| Target port times out | peer offline, firewalled, or tailnet ACL | run `tailscale status` on the target; check the ACL |
| `ping 100.x` always drops | **normal** — ICMP bypasses every outbound | test over TCP/UDP; `ping <name>` "working" is a fake reply (`using fake ping echo`) |
| Console shows the phone offline (grey) | **normal** — lazy node closed by a config reload | wake with one `*.ts.net` query; see step 6 |
| Nothing in the log for `100.x` connections | traffic never entered the core | check CMFA settings for "bypass LAN"-type options |
| A rule provider is empty | first load didn't finish downloading | `CLASH_METHOD=PUT ./scripts/clash_api.sh '/providers/rules/<name>'` |
| Group selections reset | reload resets them | step 5 again, tap in the UI |
| Official Tailscale app was opened, Clash stopped | it stole the VPN | close it, restart Clash on the main screen |
| Automation stuck on a lock screen | secure keyguard can't be unlocked by adb | ask the user; with consent, `adb shell settings put global stay_on_while_plugged_in 7` (revert to `0` after) |
| adb unauthorized | adb server restarted / new cable | never `kill-server`; ask the user to re-allow USB debugging |
| Clash stuck stopped after a stop/start | stop and start were separate commands | do both in **one** remote command; confirm with `/version` |

Three pitfalls when capturing the kernel log: it is a stream (`curl -N` or buffered output is lost); each line is JSON with `>` escaped as `\u003e` (parse JSON, don't grep for `-->`); and **never self-test via port 53** — CMFA hijacks all TCP:53 into its DNS, so the probe never reaches the outbound.

## CMFA internals (source, v2.11.33)

Verified file-by-file against `MetaCubeX/ClashMetaForAndroid` at the tested version. Re-verify on other versions.

On every profile load, CMFA: clears `external-controller` from the config (the API exists only via the override; `secret` is not cleared) → applies the **global** override (one `override.json` for *all* profiles) → clears `interface-name`/`routing-mark` → sets `profile.store-selected=false`, `store-fakeip=true` → **if `dns.enable` is not true, replaces the whole `dns:` block with the built-in DNS** (fake-ip `28.0.0.0/8`, `nameserver [223.5.5.5, 119.29.29.29, 8.8.4.4, 1.0.0.1, system://]`, `default-nameserver [114.114.114.114, 223.5.5.5, 8.8.8.8, 1.0.0.1]`, 13-entry `fake-ip-filter`) → disables `tun` and tproxy/redir listeners → **redirects every rule-provider's path into the profile's own directory** (fresh profiles re-download all remote providers; failure is non-fatal but leaves the provider empty) → rejects configs without `proxies`/`proxy-providers`.

Also: group selections are stored **per profile** and re-applied on load (API changes are runtime-only; only UI taps persist) · changing an override and leaving the page reloads the current profile (VPN stays up) · deep link `clash://install-config?url=…&type=url|file&name=…&update-interval=…` (interval < 15 min ⇒ never auto-updates; a draft must be *Saved* to persist) · file-type drafts create a **0-byte config.yaml** and only download when the file is missing · the built-in file manager hides *New/Rename/Delete* at the profile root; `config.yaml`'s menu offers only *Import* (URL-type profiles: not even that) · URL-type profiles never auto-update without an interval, and a failed manual update cannot damage the config (download happens before any write) · the profile type cannot be changed in the properties page · **deleting a profile has no confirmation** · `PUT/PATCH /configs` return 405 in embed mode · the Tailscale `state-dir` lives under the core's fixed data dir and survives profile deletion.

## Diagnostic API quick reference

```bash
port=$(adb -s <serial> forward tcp:0 tcp:9090)
curl -s -H 'Authorization: Bearer <secret>' "http://127.0.0.1:$port/version"
adb -s <serial> forward --remove "tcp:$port"
```

(`scripts/clash_api.sh` wraps this and removes the forward itself; quote endpoints containing `&`.) Key endpoints: `/version` (no answer = core down) · `/proxies`, `/proxies/<name>` · `/rules` (**IP-CIDR rules report `type:"IPCIDR"`, all caps**) · `/providers/rules` · `/configs` (no DNS; sniffer shows as `sniffing`) · `/dns/query?name=…&type=A` (real upstream answers, not fake-IPs) · `/logs?level=info|debug` (stream) · `PUT /proxies/<group>`, `PUT /providers/rules/<name>`.

Kernel log lines worth knowing: `[TCP] … match DomainSuffix(ts.net) using <name>` / `match IPCIDR(...) using <name>` = connected through Tailscale · `dial <name> … connection refused` = packet reached the peer, port closed · `dial <name> … i/o timeout` = no answer · `[Tailscale](<name>) …` = the embedded node's own logs · `[ICMP] … using DIRECT` / `using fake ping echo` = how the core handles ping.

## Verification status

**Verified on a real device** (OnePlus PKR110, Android 16, CMFA 2.11.33, unrooted): URL-type deep-link import; **file-type import and renaming**; both address-rule styles end-to-end (by name and by address, real SSH banner, refused-port semantics); DNS-strategy switch with the built-in-DNS rewrite, routing regression 61/61 twice; silent auth-key login; wake-after-reload; `100.64/10` fall-through outside the device list; the scripts (`verify_merged.py` 32 cases, the rest against the fake adb and live).

**Source-derived, not device-verified:** the "＋ → File" entry itself (the import steps after it are verified); duplicating a profile; LAN download without `adb reverse`.

**Not tested:** cellular (the test phone's mobile data is off), long-run stability/battery, login-link login, subnet routes, exit-node, `dialer-proxy`, Headscale, other phones/versions, MagicDNS-less tailnets.

**Out of scope:** inbound access to the phone (refused in practice), Taildrop.

## Credits & prior art

The core approach is not novel — mihomo's official [`tailscale` outbound](https://wiki.metacubex.one/config/proxies/tailscale/) plus leading rules already exist; [seewhy's FlClash guide](https://seewhy.me/posts/flclash-android-tailscale) published the same rules first. Earlier/alternative routes: [kxxt (root + SOCKS5)](https://www.kxxt.dev/blog/clash-for-android-and-tailscale), [sing-box endpoint](https://sing-box.sagernet.org/configuration/endpoint/tailscale), [LxBox](https://github.com/Leadaxe/LxBox). The tailnet-rule-provider proposal is [mihomo#3487](https://github.com/MetaCubeX/mihomo/issues/3487) / [#3489](https://github.com/MetaCubeX/mihomo/pull/3489). This repo adds: per-device routing, verified Android-app knowledge, and the tooling. Never claim "first" or "the only way".

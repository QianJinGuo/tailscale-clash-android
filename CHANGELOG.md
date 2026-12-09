# Changelog

All notable changes to this project will be documented in this file.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed
- **English-only repository.** All script output, comments and tests were translated; `README.zh-CN.md` and `docs/REPORT.zh-CN.md` were removed; the architecture diagram and the GitHub description were rewritten in English. Behaviour is unchanged apart from message wording. Where the guide describes a phone tap, the Chinese CMFA UI label stays quoted in parentheses (operation data, not documentation language).

## [1.0.0] - 2026-12-09

First public release. Everything below was verified on a real device (OnePlus PKR110, Android 16, CMFA 2.11.33, unrooted) unless marked otherwise.

### Added

- `make_config.py` — one-command generator: merges a `tailscale` outbound, leading rules and the DNS policy into an existing config ("only additions"), self-verifies with `verify_merged.py`, `0600` on the output. Per-device or whole-range address rules; auth-key file / env / login-link modes; `--dns auto|keep|cmfa-builtin`; `--pin`; Headscale `--control-url`.
- `verify_merged.py` — static "only additions" checker: original proxies/rules/groups/providers/top-level keys byte-compared; both address-rule styles; never prints secrets. 32 test cases.
- `peer_rules.py` — generates per-device `/32` address rules and the peers list from `tailscale status --json`.
- `ts_check.py` — read-only acceptance: core running, outbound present, leading rules first, providers downloaded, node up (strong MagicDNS evidence), proxy 204, target reachable (a refused port counts as reached).
- `route_probe.py` — routing regression: probes ~60 real sites, diffs "rule + group" per domain before/after.
- `clash_api.sh`, `ui_find.py` — diagnostic-API and uiautomator wrappers used by the guides.
- Test-suite: 66 tests driving every script through a fake `adb` phone (MagicDNS, per-device routing, refused ports); green on Python 3.10–3.14; no phone or credentials needed.
- Docs: English README, agent-runnable guide (with the Chinese CMFA UI labels quoted where a tap is described), architecture diagram, FAQ, example files (all fake data).
- CI: unittest matrix (3.10/3.12/3.13) + bash syntax check + secret scan.

### Known limitations (documented, not bugs)

- ICMP never reaches any outbound — `ping` to tailnet devices always fails from the phone.
- The node goes offline after every Clash config reload until the next tailnet-bound packet (wake with one DNS query).
- Outbound-only: other devices cannot reach the phone; Taildrop unverified.
- Cellular behaviour untested (the test phone's mobile data was off).
- Verified on one device / one CMFA version; the docs say so everywhere.

[Unreleased]: https://github.com/QianJinGuo/tailscale-clash-android/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/QianJinGuo/tailscale-clash-android/releases/tag/v1.0.0

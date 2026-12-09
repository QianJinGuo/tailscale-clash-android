# Contributing ｜ 贡献指南

Thanks for your interest! PRs and issues are welcome, in English or 中文.

## Ground rules ｜ 底线

1. **Never commit real credentials.** Merged configs contain node passwords and Tailscale keys. Test fixtures must stay fake (`a.example.com`, `password-a`, `tskey-auth-fake…`). CI scans for real-looking secrets.
2. **Keep the "only additions" contract.** `make_config.py` must never edit, reorder or delete anything from the original config; `verify_merged.py` is the proof — extend its tests when you add behaviour.
3. **Stay honest about verification status.** The docs separate *verified on device* / *source-derived* / *not tested*. Keep it that way; don't upgrade wording without evidence.
4. **Preserve prior art.** The native-outbound idea and the leading rules are not ours — keep the Credits sections intact and accurate.

## Local development ｜ 本地开发

```bash
git clone https://github.com/QianJinGuo/tailscale-clash-android && cd tailscale-clash-android
uv run --with pyyaml python -m unittest discover -s tests -v   # 66 tests, ~9 s, no phone needed
```

Or without `uv`: `python3 -m pip install pyyaml` then `python3 -m unittest discover -s tests -v`.

The test-suite drives the phone scripts through `tests/bin/adb`, a stateful fake that mimics the diagnostic API, MagicDNS answers and kernel logs. Extend it rather than mocking inside the scripts; keep it deterministic (no real sleeps — use `TS_CHECK_PAUSE` / `ROUTE_PROBE_PAUSE`).

## Before opening a PR ｜ 提 PR 之前

```bash
python3 -m unittest discover -s tests        # green
bash -n scripts/clash_api.sh                 # shell syntax
# if you touched user-facing docs, this must print nothing:
grep -rnE 'tskey-auth-[A-Za-z0-9]{8,}' README.md README.zh-CN.md docs/ scripts/ tests/ | grep -vP 'tskey-auth-(fake|xxxxxxxx|fromenv|wrong)'
grep -rnE 'password-(a|b)' --include='*.yaml' . | grep -v tests/fixtures | grep -v examples   # only fake fixtures
```

Update `CHANGELOG.md` under *Unreleased* for user-visible changes.

## Reporting bugs ｜ 报告 bug

Open an issue with the template. **Mask before pasting**: device names, tailnet domains, `100.x` addresses, node names, and any line of your config. Include the script's exit code and output (masked), CMFA + core versions (`/version`), and whether the phone was on Wi-Fi or mobile data.

## Adding a verified fact ｜ 补充实测事实

If you verified something on your device (new CMFA version, new import path, cellular behaviour), PR an update to the *Verification status* section in both guides, and say which device/app versions you used and what command proved it.

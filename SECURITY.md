# Security Policy ｜ 安全策略

## Reporting a vulnerability ｜ 报告漏洞

Use GitHub's **Private vulnerability reporting** on this repository (Security tab → Report a vulnerability), or open a normal issue if it is not sensitive. Either is fine; private reporting preferred.

## Scope ｜ 范围

This project is a set of local scripts and documentation. Things that would count as vulnerabilities:

- A script leaking secrets to stdout, logs, or process arguments in a way the docs don't warn about
- A path where `make_config.py` modifies (rather than only adds to) the original config, or writes outside the output file
- The test-suite or CI executing anything from outside the repository

## What is explicitly out of scope ｜ 不在范围内

- Vulnerabilities in mihomo, Clash Meta for Android, or Tailscale itself — report them upstream
- Your own leaked credentials: a rotated key can't be un-leaked. Treat any merged config that left your machine as compromised — regenerate the Tailscale key, change node passwords.

## A note on secrets ｜ 关于密钥

Merged configs contain your airport's node passwords and your Tailscale auth key. The scripts read keys from files or environment variables, never print them, and the generated file gets `0600` permissions. Still: don't commit it, don't paste it into issues, don't screenshot it. If a real-looking secret ever lands in the repo, rotate it first, clean history second.

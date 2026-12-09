#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_config.py — 在你现有的 Clash 配置上「只增不改」地加上 Tailscale, 生成一份新的配置文件。

用法:
    python3 make_config.py --in original.yaml --out merged.yaml --hostname my-phone \\
        [--auth-key-file key.txt] [--peers peers.txt | --whole-range] [其他选项]

必填:
    --in <文件>            手机上正在用的那份配置
    --out <文件>           生成的配置。它含有关节点密码和 Tailscale 密钥, 权限设为 600, 不要外传
    --hostname <名字>      在 Tailscale 后台显示的设备名 (小写字母、数字、连字符)
地址规则 (二选一, 默认按设备):
    --peers <文件>         tailnet 设备的地址清单, 每行一个 IPv4 (用 peer_rules.py --ips 生成)。
                           每台设备一条 /32, 不影响运营商 CGNAT 的地址 (推荐)
    --whole-range         改用整段写法: 一条 100.64.0.0/10。省事, 但移动网络下运营商 CGNAT 的
                           流量会被送进 Tailscale 而无法送达
登录方式 (默认不写 auth-key, 届时内核日志里会打印登录链接):
    --auth-key-file <文件>  或环境变量 TS_AUTH_KEY
dns 段:
    --dns auto            (默认) 原配置的 dns.enable 是 true 就保留它, 否则换成内置 DNS 的等价写法
    --dns keep            保留原 dns 段, 只保证 enable: true 并加上 +.ts.net 策略
    --dns cmfa-builtin    整段换成 Clash Meta for Android 内置 DNS 的等价写法 (见 README 的 DNS 一节)
可选:
    --name <出站名>       Tailscale 出站的名字, 默认 Tailscale
    --accept-routes       接收 tailnet 通告的子网路由 (默认不接收)
    --no-local-api        不加 100.100.100.100/32 这一条 (默认加; 它是 Tailscale 的本地接口地址)
    --control-url <地址>  使用自建 Headscale 时填写
    --state-dir <目录>    默认 tailscale
    --pin a,b             把当前靠 App 的覆写生效的设置写进配置, 例如 tcp-concurrent,sniffer
    --no-verify           生成后不调用 verify_merged.py 自检 (不建议)

它只做四件事, 其余一律不动: 在 proxies 末尾追加一个 Tailscale 出站; 在 rules 最前面插入域名规则和
地址规则; 处理 dns 段 (见上); (--pin) 写入指定的顶层设置。生成之后自动用同目录的 verify_merged.py
检查一遍, 通过时最后一行是「自检通过」。

注意: 用脚本重新生成会丢掉原文件里的注释和排版 (内容不变)。如果原配置里极少数字段用了
on / off / yes / no 这类会被 YAML 当成布尔的写法, 请手工编辑, 再用 verify_merged.py 检查。
依赖 PyYAML:  uv run --with pyyaml make_config.py ...   或   pip install pyyaml
退出码: 0 成功且自检通过; 1 自检不通过或输入有误; 2 用法或环境错误
"""

import argparse
import copy
import os
import re
import subprocess
import sys

try:
    import yaml
except ImportError:
    print('缺少 PyYAML。用 uv run --with pyyaml make_config.py ... 运行, 或先 pip install pyyaml')
    sys.exit(2)

# Clash Meta for Android v2.11.33 在「DNS 策略 = 使用内置」时实际使用的 DNS 配置 (来源: 该版本的 defaults.go)
CMFA_BUILTIN_DNS = {
    'enable': True,
    'ipv6': False,
    'use-hosts': True,
    'use-system-hosts': True,
    'enhanced-mode': 'fake-ip',
    'fake-ip-range': '28.0.0.0/8',
    'fake-ip-filter': [
        '+.stun.*.*', '+.stun.*.*.*', '+.stun.*.*.*.*', '+.stun.*.*.*.*.*', 'lens.l.google.com',
        '*.n.n.srv.nintendo.net', '+.stun.playstation.net', 'xbox.*.*.microsoft.com', '*.*.xboxlive.com',
        '*.msftncsi.com', '*.msftconnecttest.com', '*.mcdn.bilivideo.cn', 'WORKGROUP',
    ],
    'default-nameserver': ['114.114.114.114', '223.5.5.5', '8.8.8.8', '1.0.0.1'],
    'nameserver': ['223.5.5.5', '119.29.29.29', '8.8.4.4', '1.0.0.1', 'system://'],
}
PINS = ('tcp-concurrent', 'sniffer')


def fail(msg):
    print('问题: ' + msg)
    sys.exit(1)


def read_key(args):
    if args.auth_key_file:
        with open(args.auth_key_file, encoding='utf-8') as f:
            return f.read().strip()
    return (os.environ.get('TS_AUTH_KEY') or args.auth_key or '').strip()


def read_peers(path):
    ips = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.split('#')[0].strip()
            if not line:
                continue
            if not re.fullmatch(r'\d{1,3}(?:\.\d{1,3}){3}', line):
                fail('地址清单里有不是 IPv4 地址的行: %s' % line)
            ips.append(line)
    if not ips:
        fail('地址清单是空的')
    return ips


def build(orig, args, auth_key, peers):
    """返回 (新配置, 自检时要加的参数列表)。只增不改: 任何原有内容都不动。"""
    new = copy.deepcopy(orig)
    verify_flags = []
    name = args.name

    # ---- 1. 出站节点 ----
    proxies = new.get('proxies')
    if proxies is None:
        proxies = new['proxies'] = []
    if not isinstance(proxies, list):
        fail('原配置的 proxies 不是列表')
    if any(isinstance(p, dict) and p.get('type') == 'tailscale' for p in proxies):
        fail('原配置里已经有 Tailscale 出站了。请用没加过 Tailscale 的那份配置作为输入')
    groups = new.get('proxy-groups') if isinstance(new.get('proxy-groups'), list) else []
    taken = {p.get('name') for p in proxies if isinstance(p, dict)} | {g.get('name') for g in groups if isinstance(g, dict)}
    if name in taken or name in ('DIRECT', 'REJECT', 'REJECT-DROP', 'PASS', 'GLOBAL'):
        fail('出站名 %s 和现有的节点、分组或保留名重名, 请用 --name 换一个' % name)
    ts = {'name': name, 'type': 'tailscale', 'hostname': args.hostname}
    if auth_key:
        ts['auth-key'] = auth_key
        verify_flags += ['--expect-key', args.auth_key_file or auth_key]  # 是文件就传文件, 避免密钥出现在进程列表里
    else:
        verify_flags.append('--expect-no-key')
    if args.control_url:
        ts['control-url'] = args.control_url
    if args.state_dir:
        ts['state-dir'] = args.state_dir
    ts['udp'] = True
    ts['accept-routes'] = bool(args.accept_routes)
    proxies.append(ts)

    # ---- 2. 规则 ----
    rules = new.get('rules')
    if rules is None:
        rules = new['rules'] = []
    if not isinstance(rules, list):
        fail('原配置的 rules 不是列表')
    added = ['DOMAIN-SUFFIX,ts.net,' + name]
    if args.whole_range:
        added.append('IP-CIDR,100.64.0.0/10,%s,no-resolve' % name)
    else:
        added += ['IP-CIDR,%s/32,%s,no-resolve' % (ip, name) for ip in peers]
    if not args.no_local_api and not args.whole_range:  # 整段写法已经覆盖了这个地址
        added.append('IP-CIDR,100.100.100.100/32,%s,no-resolve' % name)
    new['rules'] = added + rules
    if peers:
        verify_flags += ['--peers', args.peers]

    # ---- 3. dns 段 ----
    orig_dns = orig.get('dns') if isinstance(orig.get('dns'), dict) else None
    mode = args.dns
    if mode == 'auto':
        mode = 'keep' if orig_dns is not None and orig_dns.get('enable') is True else 'cmfa-builtin'
    if mode == 'keep':
        if orig_dns is None:
            fail('原配置没有 dns 段, 没法保留。请用 --dns cmfa-builtin')
        dns = copy.deepcopy(orig_dns)
        dns['enable'] = True
        policy = dict(dns.get('nameserver-policy') or {})
    else:
        dns = copy.deepcopy(CMFA_BUILTIN_DNS)
        policy = {}
        verify_flags.append('--allow-dns-replace')
    policy['+.ts.net'] = 'tailscale://' + name
    dns['nameserver-policy'] = policy
    new['dns'] = dns

    # ---- 4. 可选: 固化覆写里的设置 ----
    pins = [p.strip() for p in (args.pin or '').split(',') if p.strip()]
    for p in pins:
        if p == 'tcp-concurrent':
            new['tcp-concurrent'] = True
        elif p == 'sniffer':
            sniffer = dict(new['sniffer']) if isinstance(new.get('sniffer'), dict) else {}
            sniffer['enable'] = True
            new['sniffer'] = sniffer
        else:
            fail('--pin 只支持 %s, 现在是 %s' % (', '.join(PINS), p))
    if pins:
        verify_flags += ['--allow-top', ','.join(pins)]
    return new, verify_flags, mode


def main():
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument('--in', dest='infile')
    ap.add_argument('--out', dest='outfile')
    ap.add_argument('--hostname')
    ap.add_argument('--name', default='Tailscale')
    ap.add_argument('--peers')
    ap.add_argument('--whole-range', action='store_true')
    ap.add_argument('--auth-key')
    ap.add_argument('--auth-key-file')
    ap.add_argument('--dns', choices=['auto', 'keep', 'cmfa-builtin'], default='auto')
    ap.add_argument('--accept-routes', action='store_true')
    ap.add_argument('--no-local-api', action='store_true')
    ap.add_argument('--control-url')
    ap.add_argument('--state-dir')
    ap.add_argument('--pin')
    ap.add_argument('--no-verify', action='store_true')
    try:
        args, extra = ap.parse_known_args()
    except SystemExit:
        sys.stderr.write(__doc__)
        return 2
    if extra:
        print('问题: 不认识的参数: %s' % ' '.join(extra))
        return 2
    if not (args.infile and args.outfile and args.hostname):
        sys.stderr.write(__doc__)
        return 2
    if not re.fullmatch(r'[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?', args.hostname):
        fail('--hostname 只能用小写字母、数字和连字符, 并且以字母或数字开头结尾')
    if bool(args.whole_range) == bool(args.peers):
        fail('地址规则要二选一: --peers <地址清单> (推荐) 或 --whole-range')
    if args.auth_key_file and (args.auth_key or os.environ.get('TS_AUTH_KEY')):
        fail('--auth-key-file 和环境变量 TS_AUTH_KEY / --auth-key 只能用一个')
    if args.infile == args.outfile:
        fail('--out 不能和 --in 是同一个文件: 原配置要留着回滚')

    try:
        with open(args.infile, encoding='utf-8') as f:
            orig = yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as e:
        fail('读不了 %s: %s' % (args.infile, str(e)[:160]))
        return 1
    if not isinstance(orig, dict):
        fail('%s 的顶层不是 key: value 的映射' % args.infile)
    peers = [] if args.whole_range else read_peers(args.peers)
    auth_key = read_key(args)
    new, verify_flags, mode = build(orig, args, auth_key, peers)

    with open(args.outfile, 'w', encoding='utf-8') as f:
        yaml.safe_dump(new, f, allow_unicode=True, sort_keys=False, default_flow_style=False)
    os.chmod(args.outfile, 0o600)
    print('已生成 %s: 出站 %s, 新增规则 %d 条, dns 段: %s' % (
        args.outfile, args.name, len(new['rules']) - len(orig.get('rules') or []),
        '保留原配置' if mode == 'keep' else '内置 DNS 的等价写法'))
    print('这个文件含有密码和密钥, 不要外传。')

    if args.no_verify:
        return 0
    checker = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'verify_merged.py')
    if not os.path.isfile(checker):
        print('提醒: 找不到同目录的 verify_merged.py, 没有做自检')
        return 0
    result = subprocess.run([sys.executable, checker, args.infile, args.outfile] + verify_flags, capture_output=True)
    print(result.stdout.decode('utf-8', 'replace').rstrip())
    if result.returncode != 0:
        print('自检不通过 (退出码 %d): 请按上面列出的问题检查' % result.returncode)
        return 1
    print('自检通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())

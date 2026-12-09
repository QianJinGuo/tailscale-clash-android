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

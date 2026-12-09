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

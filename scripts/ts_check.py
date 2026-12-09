#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ts_check.py — 「Tailscale × Clash Meta 共存」的验收脚本。
只读: 只调用诊断接口、发起测试连接, 不修改手机上的任何设置。

用法:
    CLASH_SERIAL=<adb 序列号> CLASH_SECRET=<外部控制密钥> python3 ts_check.py [目标设备]

    目标设备 (可选): tailnet 里一台在线设备的 MagicDNS 名 (如 my-laptop.example.ts.net) 或 100.x 地址,
                     可以带端口 (默认 22)。不给就跳过「目标可达」这一项。
可选环境变量:
    CLASH_ADDR=127.0.0.1:9090     诊断接口地址 (默认值)
    TS_NAME=Tailscale              配置里 Tailscale 出站的名字
    TS_TAILNET=example.ts.net      你的 tailnet 域名 (登录 login.tailscale.com 后地址栏或机器详情里能看到)。
                                   给出后「节点已启动并登录」可以得到强证据; 目标设备写的是 MagicDNS 名时不需要。
    TEST_URL=https://www.gstatic.com/generate_204   测试代理是否可用的网址
    TS_CHECK_PAUSE=1                  等待时间的倍率。真机上保持 1; 自动化测试时调小

退出码: 0 全部通过; 1 有失败项; 2 环境或用法错误
输出里会包含目标设备的名字和地址, 对外分享前请自行打码。
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

SERIAL = os.environ.get('CLASH_SERIAL')
SECRET = os.environ.get('CLASH_SECRET')
ADDR = os.environ.get('CLASH_ADDR', '127.0.0.1:9090')
PAUSE = float(os.environ.get('TS_CHECK_PAUSE', '1'))  # 等待时间的倍率
TS_NAME = os.environ.get('TS_NAME', 'Tailscale')
TEST_URL = os.environ.get('TEST_URL', 'https://www.gstatic.com/generate_204')
if not SERIAL or not SECRET:
    sys.stderr.write(__doc__)
    sys.exit(2)


def adb(remote, timeout=20):
    """在手机上执行一条 shell 命令, 返回 (标准输出, 退出码)。"""
    try:
        p = subprocess.run(['adb', '-s', SERIAL, 'shell', remote], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        print('环境错误: 找不到 adb')
        sys.exit(2)
    except subprocess.TimeoutExpired:
        return '', -1
    return p.stdout.decode('utf-8', 'replace').strip(), p.returncode


def api(endpoint, timeout=10):
    """调用诊断接口, 返回解析后的 JSON; 不通或不是 JSON 时返回 None。"""
    out, _ = adb("curl -s -m %d -H 'Authorization: Bearer %s' '%s/%s'" % (timeout, SECRET, ADDR, endpoint.lstrip('/')), timeout + 8)
    try:
        return json.loads(out)
    except ValueError:
        return None


results = []  # (状态, 名称, 证据)


def check(ok, name, evidence, skipped=False):
    results.append(('跳过' if skipped else ('通过' if ok else '失败'), name, evidence))
    print('[%s] %s — %s' % (results[-1][0], name, evidence))


def tailnet_of(name):
    """machine.example.ts.net -> example.ts.net (MagicDNS 名去掉第一段)。"""
    labels = name.lower().strip('.').split('.')
    return '.'.join(labels[1:]) if len(labels) >= 3 else None


target = sys.argv[1] if len(sys.argv) > 1 else ''
thost, _, tport = target.rpartition(':')
tport = tport if thost else '22'
thost = thost or target

# 1. 内核在运行
v = api('/version')
check(isinstance(v, dict) and v.get('meta') is True, 'Clash 内核在运行',
      v.get('version', '') if isinstance(v, dict) else '诊断接口没有应答: Clash 没在运行, 或者覆写里的外部控制没配好')
if not isinstance(v, dict):
    print('汇总: 内核不在运行, 后面的检查无法进行')
    sys.exit(1)

# 2. Tailscale 出站存在
p = api('/proxies/' + urllib.parse.quote(TS_NAME))
if isinstance(p, dict) and p.get('type') == 'Tailscale':
    check(True, '配置里有 Tailscale 出站', 'type=Tailscale, udp=%s' % p.get('udp'))
else:
    what = p.get('type') if isinstance(p, dict) and p.get('type') else '不存在'
    check(False, '配置里有 Tailscale 出站', '/proxies/%s %s (配置没导入或没激活, 或 TS_NAME 设得不对)' % (TS_NAME, what))

# 3. 域名规则和地址规则排在最前 (地址规则: 整段一条, 或每台设备一条 /32)
rules = (api('/rules') or {}).get('rules') or []


def norm(r):
    return (str(r.get('type', '')).lower().replace('-', ''), str(r.get('payload', '')), str(r.get('proxy', '')))


r0 = norm(rules[0]) if len(rules) > 0 else None
addr, i = [], 1  # 紧跟在第 1 条后面、指向 Tailscale 出站的 IP-CIDR 规则
while i < len(rules) and norm(rules[i])[0] == 'ipcidr' and norm(rules[i])[2] == TS_NAME:
    addr.append(norm(rules[i])[1])
    i += 1
if addr in (['100.64.0.0/10'], ['100.64.0.0/10', '100.100.100.100/32']):  # 整段写法, 后面可以跟一条本地接口地址
    how = '整段 100.64.0.0/10'
elif addr and all(a.endswith('/32') for a in addr):
    how = '按设备, %d 条 /32' % len(addr)
else:
    how = None
check(r0 == ('domainsuffix', 'ts.net', TS_NAME) and how is not None, 'Tailscale 规则排在最前',
      '共 %d 条; 第 1 条 %s %s -> %s; 地址规则: %s' % (
          len(rules), rules[0].get('type'), rules[0].get('payload'), rules[0].get('proxy'),
          how or '不是预期的写法 (应为整段一条 100.64.0.0/10, 或每台设备一条 /32)')
      if len(rules) > 1 else '规则不足 2 条')

# 4. 远程规则集已下载
providers = (api('/providers/rules') or {}).get('providers') or {}
remote = {k: v for k, v in providers.items() if isinstance(v, dict) and v.get('vehicleType') == 'HTTP'}
empty = sorted(k for k, v in remote.items() if not v.get('ruleCount'))
check(not empty, '远程规则集已下载',
      '%d 个都非空' % len(remote) if not empty else '还是空的: %s (重新下载: PUT /providers/rules/<名字>)' % ', '.join(empty),
      skipped=not remote)

# 5. 节点已启动并登录。出站是惰性启动的, 第一次查询会把它拉起来, 所以最多试 3 轮。
#    强证据: 真实名字解析出 100.x, 或 tailnet 里不存在的名字得到 MagicDNS 自己的 NXDOMAIN (SOA 的主域名就是 tailnet 域名)。
#    弱证据: probe-check.ts.net 得到 NXDOMAIN — 公共 DNS 也能给出同样的结果, 只说明「有东西应答」。
tailnet = os.environ.get('TS_TAILNET', '').lstrip('@').strip().strip('.')
if not tailnet and thost.lower().endswith('.ts.net'):
    tailnet = tailnet_of(thost) or ''
candidates = []
for name in [thost, os.environ.get('TS_NODE_FQDN', '')]:
    if name and name.lower().endswith('.ts.net') and name.lower() not in candidates:
        candidates.append(name.lower())
if tailnet:
    candidates.append('probe-check.' + tailnet)
candidates.append('probe-check.ts.net')

strong, weak, evidence = False, False, '查询始终没有应答 (出站可能没起来, 或覆写里的 DNS 策略不是「不修改」)'
for i in range(3):
    for name in candidates:
        q = api('/dns/query?name=%s&type=A' % urllib.parse.quote(name), timeout=15)
        if not isinstance(q, dict):
            continue
        answers = [str(a.get('data')) for a in (q.get('Answer') or [])]
        soa = [str(a.get('data', '')).split(' ')[0].strip('.') for a in (q.get('Authority') or [])]
        if any(a.startswith('100.') for a in answers):
            strong, evidence = True, '%s 解析得到 %s: 应答来自 Tailscale 的 MagicDNS' % (name, ', '.join(a for a in answers if a.startswith('100.')))
        elif q.get('Status') == 3 and tailnet and any(s.lower() == tailnet.lower() for s in soa):
            strong, evidence = True, '%s 得到 MagicDNS 自己的 NXDOMAIN (SOA 主域名 = tailnet 域名)' % name
        elif q.get('Status') == 3 and not weak:
            weak, evidence = True, '只有弱证据: %s 返回 NXDOMAIN (公共 DNS 也可能这样回答)。设置 TS_TAILNET 或给出目标设备名可以得到强证据' % name
        if strong:
            break
    if strong or i == 2:
        break
    time.sleep(5 * PAUSE)
node_up = strong
check(strong or weak, 'Tailscale 节点已启动并登录', evidence)

# 6. 代理可用
out, _ = adb("curl -s -m 12 -o /dev/null -w '%%{http_code}' %s" % TEST_URL, 25)
check(out[:3] == '204', '代理可用', '%s -> HTTP %s' % (TEST_URL, out[:3] or '无应答'))

# 7. 目标可达 (可选): 抓 14 秒内核日志, 期间向目标发起连接, 看日志里的路由结果
if not target:
    check(False, '目标可达', '没有给目标设备, 跳过 (用法: ts_check.py <设备名或 100.x 地址[:端口]>)', skipped=True)
else:
    if re.fullmatch(r'\d{1,3}(?:\.\d{1,3}){3}', thost) and addr and all(x.endswith('/32') for x in addr) and thost + '/32' not in addr:
        print('[提醒] 目标地址 %s 不在「按设备」的规则里: 按地址访问它不会走 Tailscale。请改用设备名访问, 或在配置里补一条 %s/32' % (thost, thost))
    tag = '/data/local/tmp/ts_check_%d.log' % os.getpid()
    try:
        adb("(curl -s -N -m 14 -H 'Authorization: Bearer %s' '%s/logs?level=info' > %s 2>&1 < /dev/null &)" % (SECRET, ADDR, tag))
        time.sleep(2 * PAUSE)
        out, rc = adb("curl -s -m 8 -o /dev/null -w '%%{http_code}' http://%s:%s/ ; echo \" rc=$?\"" % (thost, tport), 20)
        time.sleep(6 * PAUSE)
        raw, _ = adb('cat %s' % tag)
    finally:
        adb('rm -f %s' % tag)
    lines = []
    for line in raw.splitlines():
        try:
            lines.append(json.loads(line).get('payload', ''))
        except ValueError:
            continue
    mine = [l for l in lines if ('-->' in l) and (thost in l or ('100.' in l and ':%s' % tport in l))]
    routed = [l for l in mine if 'using %s' % TS_NAME in l]
    dialed = [l for l in mine if 'dial %s' % TS_NAME in l]
    refused = [l for l in dialed if 'connection refused' in l]
    if routed:
        reach_ok, why = True, '内核日志: %s' % routed[0]
    elif refused:
        reach_ok, why = True, '内核日志: %s (对方回了拒绝 = 数据包已经到达目标设备)' % refused[0]
    elif dialed:
        reach_ok, why = False, '走了 Tailscale 出站但没连通: %s (目标设备离线? 端口被防火墙过滤? tailnet 访问规则限制?)' % dialed[0]
    else:
        elsewhere = [l for l in mine if 'dial ' not in l]
        if elsewhere:
            reach_ok, why = False, '连到了目标但没有经过 Tailscale: %s (这台设备不在「按设备」的规则里, 或者规则没有排在最前)' % elsewhere[0]
        else:
            reach_ok, why = None, '日志里没有看到指向 %s 的连接 (curl 结果: %s)' % (target, (out or '').replace('rc=', '') or rc)
    if reach_ok is None:
        check(False, '目标可达', why, skipped=True)
    else:
        node_up = node_up or reach_ok
        check(reach_ok, '目标 %s:%s 可达' % (thost, tport), why)

# 8. 补充信息 (不计入通过与否)
c = api('/configs') or {}
print('[信息] mode=%s sniffing=%s tcp-concurrent=%s' % (c.get('mode'), c.get('sniffing'), c.get('tcp-concurrent')))
out, _ = adb("curl -s -m 10 -o /dev/null -w '%{remote_ip}' https://www.google.com", 20)
print('[信息] www.google.com 在手机上解析到 %s (28.x 开头 = 仍是 fake-ip)' % (out or '无应答'))
if not strong and node_up:
    print('[提醒] 没有拿到 MagicDNS 的强证据但目标可达: 节点在线。请确认覆写里的 DNS 策略是「不修改」, 且 tailnet 开着 MagicDNS')

failed = [r for r in results if r[0] == '失败']
print('汇总: %d 项通过, %d 项失败, %d 项跳过' % (
    len([r for r in results if r[0] == '通过']), len(failed), len([r for r in results if r[0] == '跳过'])))
sys.exit(1 if failed else 0)

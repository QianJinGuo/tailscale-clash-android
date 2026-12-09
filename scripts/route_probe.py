#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
route_probe.py — 记录「一批网站在手机上各走了哪条规则、哪个分组」, 用来证明改动前后分流没有变化。
只读: 只调用诊断接口、发起普通的网页连接, 不修改手机上的任何设置。

用法 (都需要 CLASH_SERIAL=<adb 序列号> 和 CLASH_SECRET=<外部控制密钥>):
    python3 route_probe.py run [--hosts 域名列表文件] [--out 结果文件]
                               现场探测, 打印 (或保存) 每个域名的分流结果。改动前跑一次, 改动后跑一次。
    python3 route_probe.py compare 改动前.txt 改动后.txt
                               对比两份结果; 有不一致时退出码 1
    python3 route_probe.py parse 原始日志文件 ...
                               把抓到的 /logs 原始日志转成结果表 (调试用)
可选环境变量: CLASH_ADDR=127.0.0.1:9090     诊断接口地址 (默认值)
            ROUTE_PROBE_PAUSE=1            等待时间的倍率。真机上保持 1; 自动化测试时调小

原理: 先开始抓内核的 info 日志, 再让手机逐个访问这些域名 (https://域名/), 然后停止抓取。
内核每处理一条连接都会打一行:  [TCP] 172.19.0.1:端口 --> 域名:443 match 规则 using 分组[节点]
结果表每个域名一行: 域名、命中的规则、分组。方括号里的具体节点不参与对比 (自动测速分组切换节点是正常的)。
对比时「规则 + 分组」完全相同才算一致; 只出现在一边的域名会单独列出 (多半是当时没连上)。
输出里带有你自己的分组名和节点名, 对外分享前请自行打码。
"""

import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

SERIAL = os.environ.get('CLASH_SERIAL')
SECRET = os.environ.get('CLASH_SECRET')
ADDR = os.environ.get('CLASH_ADDR', '127.0.0.1:9090')
PAUSE = float(os.environ.get('ROUTE_PROBE_PAUSE', '1'))  # 等待时间的倍率

# 常见站点: 国外主流服务、国内主流站点、几个 IP 地址。可以用自己的列表替换 (--hosts)。
HOSTS = """api.x.com pbs.twimg.com x.com www.youtube.com youtu.be github.com raw.githubusercontent.com
web.telegram.org t.me www.wikipedia.org www.reddit.com discord.com www.netflix.com www.instagram.com
www.facebook.com store.steampowered.com www.spotify.com www.google.com www.gstatic.com www.googleapis.com
play.googleapis.com accounts.google.com mail.google.com drive.google.com translate.google.com gemini.google.com
aistudio.google.com generativelanguage.googleapis.com notebooklm.google.com alkalimakersuite-pa.clients6.google.com
chatgpt.com chat.openai.com openai.com api.openai.com cdn.oaistatic.com claude.ai anthropic.com
api.anthropic.com cursor.com api2.cursor.sh cursor-cdn.com api.x.ai openrouter.ai www.perplexity.ai
api.deepseek.com www.baidu.com www.taobao.com www.qq.com www.bilibili.com www.zhihu.com www.jd.com
www.aliyun.com www.apple.com weixin.qq.com www.163.com www.douyin.com www.xiaohongshu.com www.meituan.com
www.cloud.tencent.com mirrors.aliyun.com 192.168.0.1 223.5.5.5 8.8.8.8""".split()

LINE = re.compile(r'-->\s(\S+?):\d+\s(match .*)$')


def adb(remote, timeout=20):
    try:
        p = subprocess.run(['adb', '-s', SERIAL, 'shell', remote], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        sys.exit('环境错误: 找不到 adb')
    except subprocess.TimeoutExpired:
        return '', -1
    return p.stdout.decode('utf-8', 'replace'), p.returncode


def parse_logs(texts):
    """从 /logs 的原始内容 (每行一个 JSON) 里取出 域名 -> 'match 规则 using 分组[节点]'。"""
    table = {}
    for text in texts:
        for line in text.splitlines():
            try:
                payload = json.loads(line).get('payload', '')
            except ValueError:
                continue
            m = LINE.search(payload)
            if m:
                table.setdefault(m.group(1), m.group(2))
    return table


def load_table(path):
    table = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            parts = line.rstrip('\n').split('\t')
            if len(parts) == 2:
                table[parts[0]] = parts[1]
    return table


def strip_node(route):
    """去掉方括号里的具体节点, 只留「规则 + 分组」。"""
    return re.sub(r'\[.*\]$', '', route)


def run(args):
    if not SERIAL or not SECRET:
        sys.exit('run 需要 CLASH_SERIAL=<adb 序列号> 和 CLASH_SECRET=<外部控制密钥> 两个环境变量')
    hosts = HOSTS
    out_path = None
    i = 0
    while i < len(args):
        if args[i] == '--hosts':
            with open(args[i + 1], encoding='utf-8') as f:
                hosts = [l.strip() for l in f if l.strip() and not l.startswith('#')]
            i += 2
        elif args[i] == '--out':
            out_path = args[i + 1]
            i += 2
        else:
            sys.exit('不认识的参数: %s' % args[i])
    tag = '/data/local/tmp/route_probe_%d.log' % os.getpid()
    pidf = tag + '.pid'
    try:
        adb("curl -s -N -m 300 -H 'Authorization: Bearer %s' '%s/logs?level=info' > %s 2>&1 < /dev/null & echo $! > %s" % (SECRET, ADDR, tag, pidf))
        time.sleep(2 * PAUSE)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda h: adb("curl -s -m 8 -o /dev/null https://%s/" % h, 14), hosts))
        time.sleep(2 * PAUSE)
        raw, _ = adb('kill "$(cat %s)" 2>/dev/null; sleep 1; cat %s; rm -f %s %s' % (pidf, tag, tag, pidf), 30)
    finally:
        adb('rm -f %s %s' % (tag, pidf))
    table = parse_logs([raw])
    lines = ['%s\t%s' % (h, table[h]) for h in hosts if h in table]
    print('\n'.join(lines))
    if out_path:
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
    missing = [h for h in hosts if h not in table]
    print('# 共 %d 个域名, %d 个拿到分流结果%s%s' % (
        len(hosts), len(lines), (', 没连上的: %s' % ' '.join(missing)) if missing else '',
        (', 已保存到 %s' % out_path) if out_path else ''), file=sys.stderr)
    return 0 if lines else 1


def compare(args):
    if len(args) != 2:
        sys.exit('用法: route_probe.py compare <改动前.txt> <改动后.txt>')
    before, after = load_table(args[0]), load_table(args[1])
    if not before or not after:
        sys.exit('有一份结果是空的 (改动前 %d 行, 改动后 %d 行), 没法对比。多半是当时没抓到日志' % (len(before), len(after)))
    common = sorted(set(before) & set(after))
    differ = [h for h in common if strip_node(before[h]) != strip_node(after[h])]
    only_before = sorted(set(before) - set(after))
    only_after = sorted(set(after) - set(before))
    node_changed = [h for h in common if h not in differ and before[h] != after[h]]
    print('两边都有的域名 %d 个: %d 个「规则 + 分组」一致, %d 个不一致' % (len(common), len(common) - len(differ), len(differ)))
    for h in differ:
        print('  不一致  %s\n          改动前: %s\n          改动后: %s' % (h, before[h], after[h]))
    if node_changed:
        print('另有 %d 个只是具体节点不同 (自动测速分组切换, 不算分流变化): %s' % (len(node_changed), ' '.join(node_changed)))
    if only_before:
        print('只在改动前的结果里: %s' % ' '.join(only_before))
    if only_after:
        print('只在改动后的结果里: %s' % ' '.join(only_after))
    return 1 if differ else 0


def main():
    cmd, args = (sys.argv[1] if len(sys.argv) > 1 else ''), sys.argv[2:]
    if cmd == 'run':
        return run(args)
    if cmd == 'compare':
        return compare(args)
    if cmd == 'parse':
        texts = [open(p, encoding='utf-8', errors='replace').read() for p in args]
        table = parse_logs(texts)
        print('\n'.join('%s\t%s' % kv for kv in sorted(table.items())))
        return 0
    sys.stderr.write(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())

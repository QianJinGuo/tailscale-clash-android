"""
route_probe.py — record which rule and group a list of sites hits on the phone, to prove that
routing is unchanged across a change. Read-only: calls the diagnostic API and opens ordinary web
connections; changes nothing on the phone.

Usage (needs CLASH_SERIAL=<adb serial> and CLASH_SECRET=<external-controller secret>):
    python3 route_probe.py run [--hosts hostlist.txt] [--out result.txt]
                               probe now; print (or save) the routing result per domain. Run once
                               before the change, once after.
    python3 route_probe.py compare before.txt after.txt
                               diff the two results; exit code 1 on any difference
    python3 route_probe.py parse raw.log ...
                               convert captured /logs raw lines into a result table (debugging)
Environment variables:
    CLASH_ADDR=127.0.0.1:9090     diagnostic API address (default)
    ROUTE_PROBE_PAUSE=1           wait-time multiplier. Keep 1 on a real phone; lower it in automated tests.

How it works: start capturing the core's info log, make the phone visit each host (https://host/),
then stop. The core logs one line per connection:
    [TCP] 172.19.0.1:port --> host:443 match <rule> using <group>[<node>]
The result table has one line per domain: domain, matched rule, group. The concrete node in brackets
is excluded from comparisons (a url-test group switching nodes is normal). Compare requires rule AND
group to be identical; hosts seen on only one side are listed separately (usually a transient miss).
Output contains your group and node names; mask them before sharing.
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
PAUSE = float(os.environ.get('ROUTE_PROBE_PAUSE', '1'))  # wait-time multiplier

# A spread of common sites: international services, CN sites, a few bare IPs. Replace with your own list (--hosts).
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
        sys.exit('environment error: adb not found')
    except subprocess.TimeoutExpired:
        return '', -1
    return p.stdout.decode('utf-8', 'replace'), p.returncode


def parse_logs(texts):
    """From raw /logs content (one JSON per line) extract host -> 'match <rule> using <group>[<node>]'."""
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
    """Strip the concrete node in brackets, keeping "rule + group"."""
    return re.sub(r'\[.*\]$', '', route)


def run(args):
    if not SERIAL or not SECRET:
        sys.exit('run needs both CLASH_SERIAL=<adb serial> and CLASH_SECRET=<external-controller secret> in the environment')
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
            sys.exit('unrecognized argument: %s' % args[i])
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
    print('# %d hosts given, %d produced a routing result%s%s' % (
        len(hosts), len(lines), (', no answer from: %s' % ' '.join(missing)) if missing else '',
        (', saved to %s' % out_path) if out_path else ''), file=sys.stderr)
    return 0 if lines else 1


def compare(args):
    if len(args) != 2:
        sys.exit('usage: route_probe.py compare <before.txt> <after.txt>')
    before, after = load_table(args[0]), load_table(args[1])
    if not before or not after:
        sys.exit('one of the tables is empty (%d rows before, %d after); cannot compare. The log capture probably failed' % (len(before), len(after)))
    common = sorted(set(before) & set(after))
    differ = [h for h in common if strip_node(before[h]) != strip_node(after[h])]
    only_before = sorted(set(before) - set(after))
    only_after = sorted(set(after) - set(before))
    node_changed = [h for h in common if h not in differ and before[h] != after[h]]
    print('%d domains present on both sides: %d identical on "rule + group", %d different' % (len(common), len(common) - len(differ), len(differ)))
    for h in differ:
        print('  DIFFERENT  %s\n             before: %s\n             after:  %s' % (h, before[h], after[h]))
    if node_changed:
        print('%d more differ only in the concrete node (a url-test group switching; not a routing change): %s' % (len(node_changed), ' '.join(node_changed)))
    if only_before:
        print('only in the before table: %s' % ' '.join(only_before))
    if only_after:
        print('only in the after table: %s' % ' '.join(only_after))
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

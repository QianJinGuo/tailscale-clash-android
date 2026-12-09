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
    CLASH_ADDR=127.0.0.1:9090     diagnostic API address on the phone (default). It is reached through
                                   `adb forward`, so the phone needs no curl for the API calls.
    ROUTE_PROBE_PAUSE=1           wait-time multiplier. Keep 1 on a real phone; lower it in automated tests.

How it works: start capturing the core's info log through the diagnostic API, make the phone visit
each host (https://host/), then stop. The core logs one line per connection:
    [TCP] 172.19.0.1:port --> host:443 match <rule> using <group>[<node>]
The result table has one line per domain: domain, matched rule, group. The concrete node in brackets
is excluded from comparisons (a url-test group switching nodes is normal). Compare requires rule AND
group to be identical; hosts seen on only one side are listed separately (usually a transient miss).
The host visits run curl on the phone; if curl is missing the run stops with an explicit message.
Output contains your group and node names; mask them before sharing.
"""
import atexit
import http.client
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import threading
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
HOSTNAME = re.compile(r'(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*'
                      r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?')
IPV4 = re.compile(r'\d{1,3}(?:\.\d{1,3}){3}')
CURL_MISSING = 'phone-side curl is missing: most stock Android builds do not ship curl; install it or probe the hosts manually'


def adb(remote, timeout=20):
    try:
        p = subprocess.run(['adb', '-s', SERIAL, 'shell', remote], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        sys.exit('environment error: adb not found')
    except subprocess.TimeoutExpired:
        return '', -1
    return p.stdout.decode('utf-8', 'replace'), p.returncode


def adb_cmd(args, timeout=20):
    """Run an adb subcommand without a shell; returns (stdout, exit code)."""
    try:
        p = subprocess.run(['adb', '-s', SERIAL] + args, capture_output=True, timeout=timeout)
    except FileNotFoundError:
        sys.exit('environment error: adb not found')
    except subprocess.TimeoutExpired:
        return '', -1
    return p.stdout.decode('utf-8', 'replace').strip(), p.returncode


def api_port():
    """Validate CLASH_ADDR and return the phone-side API port (the API is reached through adb forward)."""
    host, _, port = ADDR.rpartition(':')
    if host not in ('127.0.0.1', 'localhost', '[::1]') or not port.isdigit() or not 1 <= int(port) <= 65535:
        sys.exit('problem: CLASH_ADDR must be a loopback address:port such as 127.0.0.1:9090 '
                 '(the API is reached through adb forward), got %r' % ADDR)
    return int(port)


_forward_port = None


def _remove_forward():
    if _forward_port is None:
        return
    try:
        subprocess.run(['adb', '-s', SERIAL, 'forward', '--remove', 'tcp:%d' % _forward_port],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def forward_port():
    """Forward a free host port to the phone's diagnostic API; returns the host-side port."""
    global _forward_port
    if _forward_port is None:
        out, rc = adb_cmd(['forward', 'tcp:0', 'tcp:%d' % api_port()])
        if rc != 0 or not out.isdigit():
            sys.exit('problem: adb forward failed (%s); is the phone connected and authorized?' % (out or 'no output'))
        _forward_port = int(out)
        atexit.register(_remove_forward)
    return _forward_port


class LogStream:
    """Capture the core's info log through the diagnostic API while the phone visits the hosts."""

    def __init__(self, timeout=10):
        self.lines = []
        self._conn = http.client.HTTPConnection('127.0.0.1', forward_port(), timeout=timeout)
        self._conn.request('GET', '/logs?level=info', headers={'Authorization': 'Bearer ' + SECRET})
        self._resp = self._conn.getresponse()
        # A close-delimited response takes the socket away from HTTPConnection; keep it so stop()
        # can shut it down before closing the buffered reader (closing that first would block on
        # the read in progress in the capture thread).
        self._sock = getattr(getattr(self._resp, 'fp', None), 'raw', None)
        self._sock = getattr(self._sock, '_sock', None) or self._conn.sock
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self):
        try:
            for raw in self._resp:
                self.lines.append(raw.decode('utf-8', 'replace').rstrip('\r\n'))
        except (OSError, http.client.HTTPException):
            pass

    def stop(self):
        """Close the stream and return the raw lines collected so far."""
        if self._sock is not None:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self._thread.join(timeout=5)
        try:
            self._resp.close()
        except OSError:
            pass
        self._conn.close()
        return self.lines


_phone_curl = None


def phone_has_curl():
    """True when the phone has curl; the host visits run on the phone, so this needs phone-side curl."""
    global _phone_curl
    if _phone_curl is None:
        out, rc = adb('command -v curl', 10)
        _phone_curl = rc == 0 and bool(out.strip())
    return _phone_curl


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


def valid_host(host):
    """True for a legal hostname or IPv4 address; the value is interpolated into a phone-side URL."""
    if IPV4.fullmatch(host):
        return all(0 <= int(o) <= 255 for o in host.split('.'))
    return bool(HOSTNAME.fullmatch(host)) and len(host) <= 253


def run(args):
    if not SERIAL or not SECRET:
        sys.exit('run needs both CLASH_SERIAL=<adb serial> and CLASH_SECRET=<external-controller secret> in the environment')
    if '\r' in SECRET or '\n' in SECRET:
        sys.exit('problem: CLASH_SECRET must not contain newlines')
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
    bad = [h for h in hosts if not valid_host(h)]
    if bad:
        sys.exit('problem: the host list contains entries that are not hostnames or IPv4 addresses: %s' % ', '.join(bad[:5]))
    if not phone_has_curl():
        sys.exit('problem: ' + CURL_MISSING)
    stream, raw = None, None
    try:
        try:
            stream = LogStream()
        except (OSError, http.client.HTTPException) as e:
            sys.exit('problem: cannot open the kernel log stream through adb forward: %s' % e)
        time.sleep(2 * PAUSE)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda h: adb("curl -s -m 8 -o /dev/null %s" % shlex.quote('https://%s/' % h), 14), hosts))
        time.sleep(2 * PAUSE)
        raw = stream.stop()
        stream = None
    finally:
        if stream is not None:
            stream.stop()
    table = parse_logs(['\n'.join(raw)])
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

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ts_check.py — acceptance checks for the "Tailscale inside Clash Meta" setup.
Read-only: calls the diagnostic API and fires test connections only; changes nothing on the phone.

Usage:
    CLASH_SERIAL=<adb serial> CLASH_SECRET=<external-controller secret> python3 ts_check.py [target]

    target (optional): the MagicDNS name (e.g. my-laptop.example.ts.net) or 100.x address of one online
                       tailnet device, optionally with a port (default 22). Omitted = the reachability
                       check is skipped.
Environment variables:
    CLASH_ADDR=127.0.0.1:9090     diagnostic API address on the phone (default). It is reached through
                                   `adb forward`, so the phone needs no curl for the API calls.
    TS_NAME=Tailscale              the name of the Tailscale outbound in the config
    TS_TAILNET=example.ts.net      your tailnet domain (visible in the login.tailscale.com URL bar or the
                                   machine details). Makes the "node is up" check conclusive; not needed
                                   when the target is a MagicDNS name.
    TEST_URL=https://www.gstatic.com/generate_204   the URL used to test the proxy
    TS_CHECK_PAUSE=1               wait-time multiplier. Keep 1 on a real phone; lower it in automated tests.

The proxy and target checks run curl on the phone; if curl is missing they fail with an explicit
message (most stock Android builds do not ship curl) instead of looking like a dead core.

Exit codes: 0 all passed; 1 some failed; 2 usage / environment error
Output contains the target's name and address; mask it before sharing.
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
import urllib.parse

SERIAL = os.environ.get('CLASH_SERIAL')
SECRET = os.environ.get('CLASH_SECRET')
ADDR = os.environ.get('CLASH_ADDR', '127.0.0.1:9090')
PAUSE = float(os.environ.get('TS_CHECK_PAUSE', '1'))  # wait-time multiplier
TS_NAME = os.environ.get('TS_NAME', 'Tailscale')
TEST_URL = os.environ.get('TEST_URL', 'https://www.gstatic.com/generate_204')
if not SERIAL or not SECRET:
    sys.stderr.write(__doc__)
    sys.exit(2)
if '\r' in SECRET or '\n' in SECRET:
    sys.stderr.write('environment error: CLASH_SECRET must not contain newlines\n')
    sys.exit(2)

# The diagnostic API is reached through `adb forward`, which connects to the phone's loopback: only a
# loopback address makes sense, and the port must be a real one.
_addr_host, _, _addr_port = ADDR.rpartition(':')
if _addr_host not in ('127.0.0.1', 'localhost', '[::1]') or not _addr_port.isdigit() or not 1 <= int(_addr_port) <= 65535:
    sys.stderr.write('environment error: CLASH_ADDR must be a loopback address:port such as 127.0.0.1:9090 '
                     '(the API is reached through adb forward), got %r\n' % ADDR)
    sys.exit(2)
API_PORT = int(_addr_port)

# Values interpolated into phone-side shell commands are validated against these whitelists and
# quoted with shlex.quote(); nothing else from the environment or the command line reaches the phone.
TEST_URL_RE = re.compile(r"https?://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]+")
HOSTNAME = re.compile(r'(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*'
                      r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?')
IPV4 = re.compile(r'\d{1,3}(?:\.\d{1,3}){3}')
DEST = re.compile(r'-->\s+(\S+):(\d+)')
if not TEST_URL_RE.fullmatch(TEST_URL):
    sys.stderr.write('environment error: TEST_URL must be a plain http(s) URL, got %r\n' % TEST_URL)
    sys.exit(2)


def valid_host(host):
    """True for a legal hostname or IPv4 address; the value is interpolated into a phone-side URL."""
    if IPV4.fullmatch(host):
        return all(0 <= int(o) <= 255 for o in host.split('.'))
    return bool(HOSTNAME.fullmatch(host)) and len(host) <= 253


def adb(remote, timeout=20):
    """Run one shell command on the phone; returns (stdout, exit code)."""
    try:
        p = subprocess.run(['adb', '-s', SERIAL, 'shell', remote], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        print('environment error: adb not found')
        sys.exit(2)
    except subprocess.TimeoutExpired:
        return '', -1
    return p.stdout.decode('utf-8', 'replace').strip(), p.returncode


def adb_cmd(args, timeout=20):
    """Run an adb subcommand without a shell; returns (stdout, exit code)."""
    try:
        p = subprocess.run(['adb', '-s', SERIAL] + args, capture_output=True, timeout=timeout)
    except FileNotFoundError:
        print('environment error: adb not found')
        sys.exit(2)
    except subprocess.TimeoutExpired:
        return '', -1
    return p.stdout.decode('utf-8', 'replace').strip(), p.returncode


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
        out, rc = adb_cmd(['forward', 'tcp:0', 'tcp:%d' % API_PORT])
        if rc != 0 or not out.isdigit():
            print('environment error: adb forward failed (%s); is the phone connected and authorized?' % (out or 'no output'))
            sys.exit(2)
        _forward_port = int(out)
        atexit.register(_remove_forward)
    return _forward_port


def api(endpoint, timeout=10):
    """Call the diagnostic API through adb forward and parse the JSON; None when unreachable or not JSON."""
    conn = None
    try:
        conn = http.client.HTTPConnection('127.0.0.1', forward_port(), timeout=timeout)
        conn.request('GET', '/' + endpoint.lstrip('/'), headers={'Authorization': 'Bearer ' + SECRET})
        body = conn.getresponse().read()
    except (OSError, http.client.HTTPException):
        return None
    finally:
        if conn is not None:
            conn.close()
    try:
        return json.loads(body.decode('utf-8', 'replace'))
    except ValueError:
        return None


class LogStream:
    """Capture the core's info log through the diagnostic API while the phone dials."""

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
CURL_MISSING = 'phone-side curl is missing: most stock Android builds do not ship curl; install it or run this probe manually'


def phone_has_curl():
    """True when the phone has curl; the phone-side probes (proxy, target) need it."""
    global _phone_curl
    if _phone_curl is None:
        out, rc = adb('command -v curl', 10)
        _phone_curl = rc == 0 and bool(out.strip())
    return _phone_curl


results = []  # (status, name, evidence)


def check(ok, name, evidence, skipped=False):
    results.append(('skip' if skipped else ('pass' if ok else 'FAIL'), name, evidence))
    print('[%s] %s — %s' % (results[-1][0], name, evidence))


def tailnet_of(name):
    """machine.example.ts.net -> example.ts.net (drop the first DNS label)."""
    labels = name.lower().strip('.').split('.')
    return '.'.join(labels[1:]) if len(labels) >= 3 else None


target = sys.argv[1] if len(sys.argv) > 1 else ''
thost, _, tport = target.rpartition(':')
tport = tport if thost else '22'
thost = thost or target
if target:
    if not valid_host(thost):
        sys.stderr.write('environment error: the target must be a hostname or IPv4 address, optionally with :port; got %r\n' % target)
        sys.exit(2)
    if not tport.isdigit() or not 1 <= int(tport) <= 65535:
        sys.stderr.write('environment error: the target port must be 1-65535, got %r\n' % tport)
        sys.exit(2)
    tport = str(int(tport))

# 1. the core is running
v = api('/version')
check(isinstance(v, dict) and v.get('meta') is True, 'Clash core is running',
      v.get('version', '') if isinstance(v, dict) else 'no answer from the diagnostic API: Clash is not running, or the external controller is not configured')
if not isinstance(v, dict):
    print('Summary: the core is not running; the remaining checks cannot proceed')
    sys.exit(1)

# 2. the Tailscale outbound exists
p = api('/proxies/' + urllib.parse.quote(TS_NAME))
if isinstance(p, dict) and p.get('type') == 'Tailscale':
    check(True, 'The config has a Tailscale outbound', 'type=Tailscale, udp=%s' % p.get('udp'))
else:
    what = p.get('type') if isinstance(p, dict) and p.get('type') else 'not found'
    check(False, 'The config has a Tailscale outbound', '/proxies/%s %s (profile not imported/active, or TS_NAME is wrong)' % (TS_NAME, what))

# 3. the leading rules (address rules: one whole-range /10, or one /32 per device)
rules = (api('/rules') or {}).get('rules') or []


def norm(r):
    return (str(r.get('type', '')).lower().replace('-', ''), str(r.get('payload', '')), str(r.get('proxy', '')))


r0 = norm(rules[0]) if len(rules) > 0 else None
addr, i = [], 1  # IP-CIDR rules right after the first one, targeting the Tailscale outbound
while i < len(rules) and norm(rules[i])[0] == 'ipcidr' and norm(rules[i])[2] == TS_NAME:
    addr.append(norm(rules[i])[1])
    i += 1
if addr in (['100.64.0.0/10'], ['100.64.0.0/10', '100.100.100.100/32']):  # whole-range style: may be followed by one local-API address rule
    how = 'whole-range 100.64.0.0/10'
elif addr and all(a.endswith('/32') for a in addr):
    how = 'per-device, %d × /32' % len(addr)
else:
    how = None
check(r0 == ('domainsuffix', 'ts.net', TS_NAME) and how is not None, 'The Tailscale rules sit first',
      '%d rules; #1 %s %s -> %s; address rules: %s' % (
          len(rules), rules[0].get('type'), rules[0].get('payload'), rules[0].get('proxy'),
          how or 'unexpected style (expected one whole-range 100.64.0.0/10, or one /32 per device)')
      if len(rules) > 1 else 'fewer than 2 rules')

# 4. remote rule providers downloaded
providers = (api('/providers/rules') or {}).get('providers') or {}
remote = {k: v for k, v in providers.items() if isinstance(v, dict) and v.get('vehicleType') == 'HTTP'}
empty = sorted(k for k, v in remote.items() if not v.get('ruleCount'))
check(not empty, 'Remote rule providers downloaded',
      'all %d non-empty' % len(remote) if not empty else 'still empty: %s (re-download: PUT /providers/rules/<name>)' % ', '.join(empty),
      skipped=not remote)

# 5. The node started and logged in. The outbound boots lazily; the first query wakes it, hence at most 3 rounds.
#    Strong evidence: a real name resolves to 100.x, or a nonexistent tailnet name gets MagicDNS's own NXDOMAIN (SOA mname = tailnet domain).
#    Weak evidence: probe-check.ts.net NXDOMAIN — public DNS can answer identically; only proves something answered.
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

strong, weak, evidence = False, False, 'queries never answered (the outbound may be down, or the override DNS strategy is not \"Don\'t modify\")'
target_ip = None  # the 100.x address the target name resolved to, if any (the kernel may log the dial by IP)
for i in range(3):
    for name in candidates:
        q = api('/dns/query?name=%s&type=A' % urllib.parse.quote(name), timeout=15)
        if not isinstance(q, dict):
            continue
        answers = [str(a.get('data')) for a in (q.get('Answer') or [])]
        soa = [str(a.get('data', '')).split(' ')[0].strip('.') for a in (q.get('Authority') or [])]
        if any(a.startswith('100.') for a in answers):
            strong, evidence = True, '%s resolved to %s: answered by Tailscale MagicDNS' % (name, ', '.join(a for a in answers if a.startswith('100.')))
            if thost and name.lower() == thost.lower() and not IPV4.fullmatch(thost):
                target_ip = next(a for a in answers if a.startswith('100.'))
        elif q.get('Status') == 3 and tailnet and any(s.lower() == tailnet.lower() for s in soa):
            strong, evidence = True, '%s got MagicDNS\'s own NXDOMAIN (SOA mname = tailnet domain)' % name
        elif q.get('Status') == 3 and not weak:
            weak, evidence = True, 'weak evidence only: %s returned NXDOMAIN (public DNS could answer the same). Set TS_TAILNET or pass a device name for strong evidence' % name
        if strong:
            break
    if strong or i == 2:
        break
    time.sleep(5 * PAUSE)
node_up = strong
check(strong, 'Tailscale node started and logged in', evidence)

# 6. the proxy works (the connection must be made on the phone, so this needs phone-side curl)
if not phone_has_curl():
    check(False, 'Proxy works', CURL_MISSING)
else:
    out, _ = adb("curl -s -m 12 -o /dev/null -w '%%{http_code}' %s" % shlex.quote(TEST_URL), 25)
    check(out[:3] == '204', 'Proxy works', '%s -> HTTP %s' % (TEST_URL, out[:3] or 'no answer'))

# 7. target reachability (optional): capture 14 s of kernel logs while dialing the target, then read the routing result
if not target:
    check(False, 'Target reachable', 'no target given, skipped (usage: ts_check.py <device-name or 100.x address[:port]>)', skipped=True)
elif not phone_has_curl():
    check(False, 'Target %s:%s reachable' % (thost, tport), CURL_MISSING)
else:
    if IPV4.fullmatch(thost) and addr and all(x.endswith('/32') for x in addr) and thost + '/32' not in addr:
        print('[note] target address %s is not in the per-device rules: connections to it will not use Tailscale. Use the device name instead, or add a %s/32 rule to the config' % (thost, thost))
    stream, raw = None, None
    try:
        try:
            stream = LogStream()
        except (OSError, http.client.HTTPException) as e:
            check(False, 'Target %s:%s reachable' % (thost, tport), 'cannot open the kernel log stream through adb forward: %s' % e)
        if stream is not None:
            time.sleep(2 * PAUSE)
            url = 'http://%s:%s/' % (thost, tport)
            out, rc = adb("curl -s -m 8 -o /dev/null -w '%%{http_code}' %s ; echo \" rc=$?\"" % shlex.quote(url), 20)
            time.sleep(6 * PAUSE)
            raw = stream.stop()
            stream = None
    finally:
        if stream is not None:
            stream.stop()
    if raw is not None:
        lines = []
        for line in raw:
            try:
                lines.append(json.loads(line).get('payload', ''))
            except ValueError:
                continue
        # Only a connection whose logged destination is exactly the target (or the exact address the
        # target name resolved to) counts; a bare "100." substring on the same port is someone else's.
        mine = []
        for l in lines:
            m = DEST.search(l)
            if not m or int(m.group(2)) != int(tport):
                continue
            dst = m.group(1)
            if dst.lower() == thost.lower() or (target_ip and dst == target_ip):
                mine.append(l)
        routed = [l for l in mine if 'using %s' % TS_NAME in l]
        dialed = [l for l in mine if 'dial %s' % TS_NAME in l]
        refused = [l for l in dialed if 'connection refused' in l]
        if routed:
            reach_ok, why = True, 'kernel log: %s' % routed[0]
        elif refused:
            reach_ok, why = True, 'kernel log: %s (refused = the packet reached the target device)' % refused[0]
        elif dialed:
            reach_ok, why = False, 'went through the Tailscale outbound but did not connect: %s (peer offline? port firewalled? tailnet ACL?)' % dialed[0]
        else:
            elsewhere = [l for l in mine if 'dial ' not in l]
            if elsewhere:
                reach_ok, why = False, 'connected to the target but not via Tailscale: %s (this device is not in the per-device rules, or the rules are not first)' % elsewhere[0]
            else:
                reach_ok, why = None, 'no connection to %s in the log (curl result: %s)' % (target, (out or '').replace('rc=', '') or rc)
        if reach_ok is None:
            check(False, 'Target reachable', why, skipped=True)
        else:
            node_up = node_up or reach_ok
            check(reach_ok, 'Target %s:%s reachable' % (thost, tport), why)

# 8. extra info (does not affect pass/fail)
c = api('/configs') or {}
print('[info] mode=%s sniffing=%s tcp-concurrent=%s' % (c.get('mode'), c.get('sniffing'), c.get('tcp-concurrent')))
if phone_has_curl():
    out, _ = adb("curl -s -m 10 -o /dev/null -w '%{remote_ip}' https://www.google.com", 20)
    print('[info] www.google.com resolves to %s on the phone (28.x = still fake-ip)' % (out or 'no answer'))
else:
    print('[info] www.google.com address on the phone: unknown (phone-side curl is missing)')
if not strong and node_up:
    print('[note] no strong MagicDNS evidence but the target is reachable: the node is up. Confirm the override DNS strategy is \"Don\'t modify\" and MagicDNS is enabled for the tailnet')

failed = [r for r in results if r[0] == 'FAIL']
print('Summary: %d passed, %d failed, %d skipped' % (
    len([r for r in results if r[0] == 'pass']), len(failed), len([r for r in results if r[0] == 'skip'])))
sys.exit(1 if failed else 0)

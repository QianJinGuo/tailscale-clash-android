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
    CLASH_ADDR=127.0.0.1:9090     diagnostic API address (default)
    TS_NAME=Tailscale              the name of the Tailscale outbound in the config
    TS_TAILNET=example.ts.net      your tailnet domain (visible in the login.tailscale.com URL bar or the
                                   machine details). Makes the "node is up" check conclusive; not needed
                                   when the target is a MagicDNS name.
    TEST_URL=https://www.gstatic.com/generate_204   the URL used to test the proxy
    TS_CHECK_PAUSE=1               wait-time multiplier. Keep 1 on a real phone; lower it in automated tests.

Exit codes: 0 all passed; 1 some failed; 2 usage / environment error
Output contains the target's name and address; mask it before sharing.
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
PAUSE = float(os.environ.get('TS_CHECK_PAUSE', '1'))  # wait-time multiplier
TS_NAME = os.environ.get('TS_NAME', 'Tailscale')
TEST_URL = os.environ.get('TEST_URL', 'https://www.gstatic.com/generate_204')
if not SERIAL or not SECRET:
    sys.stderr.write(__doc__)
    sys.exit(2)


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


def api(endpoint, timeout=10):
    """Call the diagnostic API and parse the JSON; returns None when unreachable or not JSON."""
    out, _ = adb("curl -s -m %d -H 'Authorization: Bearer %s' '%s/%s'" % (timeout, SECRET, ADDR, endpoint.lstrip('/')), timeout + 8)
    try:
        return json.loads(out)
    except ValueError:
        return None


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
for i in range(3):
    for name in candidates:
        q = api('/dns/query?name=%s&type=A' % urllib.parse.quote(name), timeout=15)
        if not isinstance(q, dict):
            continue
        answers = [str(a.get('data')) for a in (q.get('Answer') or [])]
        soa = [str(a.get('data', '')).split(' ')[0].strip('.') for a in (q.get('Authority') or [])]
        if any(a.startswith('100.') for a in answers):
            strong, evidence = True, '%s resolved to %s: answered by Tailscale MagicDNS' % (name, ', '.join(a for a in answers if a.startswith('100.')))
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
check(strong or weak, 'Tailscale node started and logged in', evidence)

# 6. the proxy works
out, _ = adb("curl -s -m 12 -o /dev/null -w '%%{http_code}' %s" % TEST_URL, 25)
check(out[:3] == '204', 'Proxy works', '%s -> HTTP %s' % (TEST_URL, out[:3] or 'no answer'))

# 7. target reachability (optional): capture 14 s of kernel logs while dialing the target, then read the routing result
if not target:
    check(False, 'Target reachable', 'no target given, skipped (usage: ts_check.py <device-name or 100.x address[:port]>)', skipped=True)
else:
    if re.fullmatch(r'\d{1,3}(?:\.\d{1,3}){3}', thost) and addr and all(x.endswith('/32') for x in addr) and thost + '/32' not in addr:
        print('[note] target address %s is not in the per-device rules: connections to it will not use Tailscale. Use the device name instead, or add a %s/32 rule to the config' % (thost, thost))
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
out, _ = adb("curl -s -m 10 -o /dev/null -w '%{remote_ip}' https://www.google.com", 20)
print('[info] www.google.com resolves to %s on the phone (28.x = still fake-ip)' % (out or 'no answer'))
if not strong and node_up:
    print('[note] no strong MagicDNS evidence but the target is reachable: the node is up. Confirm the override DNS strategy is \"Don\'t modify\" and MagicDNS is enabled for the tailnet')

failed = [r for r in results if r[0] == 'FAIL']
print('Summary: %d passed, %d failed, %d skipped' % (
    len([r for r in results if r[0] == 'pass']), len(failed), len([r for r in results if r[0] == 'skip'])))
sys.exit(1 if failed else 0)

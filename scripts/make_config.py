"""
make_config.py — add Tailscale to an existing Clash config, changing nothing else ("only additions").

Usage:
    python3 make_config.py --in original.yaml --out merged.yaml --hostname my-phone \
        [--auth-key-file key.txt] [--peers peers.txt | --whole-range] [more options]

Required:
    --in <file>            the config currently active on the phone
    --out <file>           the generated config. It holds node passwords and the Tailscale key,
                           gets 0600 permissions, and must never be shared
    --hostname <name>      the device name shown in the Tailscale admin console (lowercase letters,
                           digits, hyphens)
Address rules (choose one; per-device is the default):
    --peers <file>         tailnet device IPs, one IPv4 per line (generate with peer_rules.py --ips).
                           One /32 per device — no carrier-CGNAT side effects (recommended)
    --whole-range          the whole-range style instead: one 100.64.0.0/10 rule. Simpler, but on
                           mobile data, carrier-CGNAT traffic gets sucked into Tailscale and dies
Login (default: no auth-key; the core then prints a login URL on first start):
    --auth-key-file <file>  or the TS_AUTH_KEY environment variable
dns block:
    --dns auto            (default) keep the original block when its enable is already true,
                          otherwise write the CMFA built-in equivalent
    --dns keep            keep the original dns block, only force enable: true and add the +.ts.net policy
    --dns cmfa-builtin    replace it with the Clash Meta for Android built-in DNS equivalent (see README, DNS section)
Optional:
    --name <outbound>     the Tailscale outbound name, default Tailscale
    --accept-routes       accept subnet routes advertised in the tailnet (off by default)
    --no-local-api        do not add the 100.100.100.100/32 rule (added by default; it is Tailscale's
                          local API address with no side effects)
    --control-url <url>   for a self-hosted Headscale server
    --state-dir <dir>     default tailscale
    --pin a,b             persist settings currently handled by the app's override, e.g. tcp-concurrent,sniffer
    --no-verify           skip the built-in verify_merged.py self-check (not recommended)

It only ever does four things; everything else stays byte-identical: append one Tailscale outbound to
proxies; prepend the domain rule and address rules; handle the dns block (see above); write the --pin
keys. Afterwards it self-checks with verify_merged.py — the last line printed is "self-check passed".

Note: regenerating re-serializes the YAML, so comments/formatting of the original file are not preserved
(content is unchanged). If the original config uses on/off/yes/no spellings that YAML parses as booleans
in rarely-used fields, edit by hand instead and check with verify_merged.py.
Needs PyYAML:  uv run --with pyyaml make_config.py ...   or   pip install pyyaml
Exit codes: 0 success and self-check passed; 1 self-check failed or bad input; 2 usage / environment error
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
    print('PyYAML missing. Run as uv run --with pyyaml make_config.py ... or pip install pyyaml first')
    sys.exit(2)

# The DNS config Clash Meta for Android v2.11.33 actually uses when the override DNS strategy is "Use built-in"
# (source: that version's defaults.go)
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
    print('problem: ' + msg)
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
                fail('the peers list contains a line that is not an IPv4 address: %s' % line)
            ips.append(line)
    if not ips:
        fail('the peers list is empty')
    return ips


def build(orig, args, auth_key, peers):
    """Return (new config, verify flags). Only additions: nothing pre-existing is touched."""
    new = copy.deepcopy(orig)
    verify_flags = []
    name = args.name

    # ---- 1. The outbound ----
    proxies = new.get('proxies')
    if proxies is None:
        proxies = new['proxies'] = []
    if not isinstance(proxies, list):
        fail('the original proxies is not a list')
    if any(isinstance(p, dict) and p.get('type') == 'tailscale' for p in proxies):
        fail('the original config already contains a Tailscale outbound; use the config without one as input')
    groups = new.get('proxy-groups') if isinstance(new.get('proxy-groups'), list) else []
    taken = {p.get('name') for p in proxies if isinstance(p, dict)} | {g.get('name') for g in groups if isinstance(g, dict)}
    if name in taken or name in ('DIRECT', 'REJECT', 'REJECT-DROP', 'PASS', 'GLOBAL'):
        fail('outbound name %s collides with an existing node, group or reserved name; pick another with --name' % name)
    ts = {'name': name, 'type': 'tailscale', 'hostname': args.hostname}
    if auth_key:
        ts['auth-key'] = auth_key
        if args.auth_key_file:
            verify_flags += ['--expect-key', args.auth_key_file]  # a path, not the secret
        else:
            # pass the secret in the child's environment, never in its command line
            verify_flags += ['--expect-key-env', 'TS_AUTH_KEY']
    else:
        verify_flags.append('--expect-no-key')
    if args.control_url:
        ts['control-url'] = args.control_url
    if args.state_dir:
        ts['state-dir'] = args.state_dir
    ts['udp'] = True
    ts['accept-routes'] = bool(args.accept_routes)
    proxies.append(ts)

    # ---- 2. Rules ----
    rules = new.get('rules')
    if rules is None:
        rules = new['rules'] = []
    if not isinstance(rules, list):
        fail('the original rules is not a list')
    added = ['DOMAIN-SUFFIX,ts.net,' + name]
    if args.whole_range:
        added.append('IP-CIDR,100.64.0.0/10,%s,no-resolve' % name)
    else:
        added += ['IP-CIDR,%s/32,%s,no-resolve' % (ip, name) for ip in peers]
    if not args.no_local_api and not args.whole_range:  # the whole-range style already covers this address
        added.append('IP-CIDR,100.100.100.100/32,%s,no-resolve' % name)
    new['rules'] = added + rules
    if peers:
        verify_flags += ['--peers', args.peers]

    # ---- 3. The dns block ----
    orig_dns = orig.get('dns') if isinstance(orig.get('dns'), dict) else None
    mode = args.dns
    if mode == 'auto':
        mode = 'keep' if orig_dns is not None and orig_dns.get('enable') is True else 'cmfa-builtin'
    if mode == 'keep':
        if orig_dns is None:
            fail('the original config has no dns block to keep; use --dns cmfa-builtin')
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

    # ---- 4. Optional: persist settings currently handled by the app's override ----
    pins = [p.strip() for p in (args.pin or '').split(',') if p.strip()]
    for p in pins:
        if p == 'tcp-concurrent':
            new['tcp-concurrent'] = True
        elif p == 'sniffer':
            sniffer = dict(new['sniffer']) if isinstance(new.get('sniffer'), dict) else {}
            sniffer['enable'] = True
            new['sniffer'] = sniffer
        else:
            fail('--pin only supports %s, got %s' % (', '.join(PINS), p))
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
        print('problem: unrecognized arguments: %s' % ' '.join(extra))
        return 2
    if not (args.infile and args.outfile and args.hostname):
        sys.stderr.write(__doc__)
        return 2
    if not re.fullmatch(r'[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?', args.hostname):
        fail('--hostname accepts lowercase letters, digits and hyphens, starting/ending with a letter or digit')
    if bool(args.whole_range) == bool(args.peers):
        fail('choose one address-rule style: --peers <ip-list> (recommended) or --whole-range')
    if args.auth_key_file and (args.auth_key or os.environ.get('TS_AUTH_KEY')):
        fail('use only one of --auth-key-file and the TS_AUTH_KEY environment variable / --auth-key')
    if args.infile == args.outfile:
        fail('--out must not be the same file as --in: keep the original for rollback')

    try:
        with open(args.infile, encoding='utf-8') as f:
            orig = yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as e:
        fail('cannot read %s: %s' % (args.infile, str(e)[:160]))
        return 1
    if not isinstance(orig, dict):
        fail('%s: top level is not a key: value mapping' % args.infile)
    peers = [] if args.whole_range else read_peers(args.peers)
    auth_key = read_key(args)
    new, verify_flags, mode = build(orig, args, auth_key, peers)

    # Create the file with 0600 from the first instant: opening it normally would expose the
    # credentials to the default umask (usually 0644) until a later chmod. fchmod also tightens a
    # pre-existing output file before any sensitive content is written.
    fd = os.open(args.outfile, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    if hasattr(os, 'fchmod'):  # not available on Windows; the create mode still applies elsewhere
        os.fchmod(fd, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        yaml.safe_dump(new, f, allow_unicode=True, sort_keys=False, default_flow_style=False)
    print('generated %s: outbound %s, %d rules added, dns block: %s' % (
        args.outfile, args.name, len(new['rules']) - len(orig.get('rules') or []),
        'kept from the original' if mode == 'keep' else 'CMFA built-in equivalent'))
    print('This file holds passwords and keys; never share it.')

    if args.no_verify:
        return 0
    checker = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'verify_merged.py')
    if not os.path.isfile(checker):
        print('note: verify_merged.py not found next to this script; self-check skipped')
        return 0
    # The key from the environment / --auth-key goes to the checker through the environment, not
    # through argv: command lines are visible in `ps` to every local user.
    child_env = dict(os.environ)
    if auth_key and not args.auth_key_file:
        child_env['TS_AUTH_KEY'] = auth_key
    result = subprocess.run([sys.executable, checker, args.infile, args.outfile] + verify_flags,
                            capture_output=True, env=child_env)
    print(result.stdout.decode('utf-8', 'replace').rstrip())
    if result.returncode != 0:
        print('self-check failed (exit %d): fix the problems listed above' % result.returncode)
        return 1
    print('self-check passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())

"""
peer_rules.py — generate per-device Tailscale address rules from `tailscale status --json`.

Why per-device: the common whole-range rule (100.64.0.0/10 into Tailscale) has a side effect —
carrier CGNAT uses the same range, so on mobile data that traffic gets sucked into Tailscale and
dies. One /32 per tailnet device has no side effect. Devices added later remain reachable by
MagicDNS name (the DOMAIN-SUFFIX,ts.net rule covers them); regenerate this fragment when you also
want to reach them by address.

The computer running this command is itself a tailnet device, reported by `tailscale status` under
`Self` rather than `Peer`; its IPv4 addresses are included by default. Use --exclude to leave a
device out (for example the phone itself, which does not need a route to its own address).

Usage (on any computer already joined to the tailnet):
    python3 peer_rules.py                     print a YAML rules fragment; paste it right after the
                                              domain rule at the top of `rules`
    python3 peer_rules.py --ips peers.txt     write just the addresses to a file, for verify_merged.py --peers
Options:
    --name <outbound>     the Tailscale outbound name (default Tailscale)
    --local-api           additionally emit 100.100.100.100/32 (Tailscale's local API address)
    --exclude <name-or-ip>  leave this device out; accepts a hostname or an IPv4 address, repeatable
`tailscale status --json` can also be piped in on stdin.
"""
import json
import re
import subprocess
import sys


def main():
    args = sys.argv[1:]
    ips_file, name, local_api = None, 'Tailscale', False
    excludes = set()
    i = 0
    while i < len(args):
        if args[i] == '--ips' and i + 1 < len(args):
            ips_file, i = args[i + 1], i + 2
        elif args[i] == '--name' and i + 1 < len(args):
            name, i = args[i + 1], i + 2
        elif args[i] == '--local-api':
            local_api, i = True, i + 1
        elif args[i] == '--exclude' and i + 1 < len(args):
            excludes.add(args[i + 1].strip().lower())
            i += 2
        else:
            sys.exit('unrecognized argument: %s\n\n%s' % (args[i], __doc__))
    if sys.stdin.isatty():
        try:
            raw = subprocess.run(['tailscale', 'status', '--json'], capture_output=True, timeout=20).stdout
        except (OSError, subprocess.TimeoutExpired):
            sys.exit('failed to run tailscale status: make sure this computer is joined to the tailnet, or pipe the JSON in on stdin')
    else:
        raw = sys.stdin.buffer.read()
    try:
        status = json.loads(raw.decode('utf-8'))
    except ValueError:
        sys.exit('input is not valid JSON (expected the output of tailscale status --json)')

    # `Self` is the computer running this command; `Peer` holds every other device. Both are
    # tailnet devices the phone may need to reach, so merge them and collapse duplicate addresses.
    nodes = []
    if isinstance(status.get('Self'), dict):
        nodes.append(status['Self'])
    peer_map = status.get('Peer') or {}
    if isinstance(peer_map, dict):
        nodes.extend(p for p in peer_map.values() if isinstance(p, dict))

    peers, seen = [], set()
    for p in nodes:
        host = re.sub(r'[^A-Za-z0-9._-]+', '-', str(p.get('HostName') or '')).strip('-')
        if host.lower() in excludes:
            continue
        for ip in p.get('TailscaleIPs') or []:
            if ':' in ip:  # the generated rules are IPv4-only
                continue
            if ip.lower() in excludes or ip in seen:
                continue
            seen.add(ip)
            peers.append((host, ip))
    if not peers:
        sys.exit('no devices found (Self and Peer are empty, or every device was excluded)')
    peers.sort()

    if ips_file:
        with open(ips_file, 'w', encoding='utf-8') as f:
            f.write('\n'.join(ip for _, ip in peers) + '\n')
        print('wrote %d device addresses to %s' % (len(peers), ips_file), file=sys.stderr)
        return 0

    print('# Tailscale addresses of the tailnet devices, one rule per device; regenerate when the tailnet changes')
    for host, ip in peers:
        print('- IP-CIDR,%s/32,%s,no-resolve%s' % (ip, name, '  # %s' % host if host else ''))
    if local_api:
        print('- IP-CIDR,100.100.100.100/32,%s,no-resolve  # Tailscale local API' % name)
    return 0


if __name__ == '__main__':
    sys.exit(main())

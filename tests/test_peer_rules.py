"""peer_rules.py — generating per-device address rules from `tailscale status --json`."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import helpers  # noqa: E402

# tests/fixtures/status.json is a fake `tailscale status --json`: three devices, one of them offline, one with spaces in its name
STATUS = open(helpers.fixture('status.json'), encoding='utf-8').read()
EXPECTED = [
    '# Tailscale addresses of the tailnet devices, one rule per device; regenerate when the tailnet changes',
    '- IP-CIDR,100.55.66.77/32,Tailscale,no-resolve  # Home-Server',
    '- IP-CIDR,100.101.102.103/32,Tailscale,no-resolve  # my-phone',
    '- IP-CIDR,100.200.201.202/32,Tailscale,no-resolve  # office-box',
]


class PeerRules(unittest.TestCase):
    def run_it(self, *args, stdin=STATUS):
        # stdin is not a tty in tests, so the script reads the JSON from there
        return helpers.py('peer_rules.py', *args, stdin=stdin)

    def test_prints_one_rule_per_device_sorted_by_name(self):
        p = self.run_it()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.splitlines(), EXPECTED)

    def test_custom_name_and_local_api(self):
        p = self.run_it('--name', 'ts', '--local-api')
        lines = p.stdout.splitlines()
        self.assertEqual(lines[1], '- IP-CIDR,100.55.66.77/32,ts,no-resolve  # Home-Server')
        self.assertEqual(lines[-1], '- IP-CIDR,100.100.100.100/32,ts,no-resolve  # Tailscale local API')

    def test_ips_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, 'peers.txt')
            p = self.run_it('--ips', out)
            self.assertEqual(p.returncode, 0)
            with open(out, encoding='utf-8') as f:
                self.assertEqual(f.read().split(), ['100.55.66.77', '100.101.102.103', '100.200.201.202'])
            self.assertIn('wrote 3 device addresses', p.stderr)

    def test_self_is_excluded_and_ipv6_ignored(self):
        self.assertNotIn('100.9.9.9', self.run_it().stdout)
        self.assertNotIn('fd7a', self.run_it().stdout)

    def test_no_peers_and_bad_input(self):
        p = self.run_it(stdin=json.dumps({'Self': {'HostName': 'alone', 'TailscaleIPs': ['100.1.1.1']}}))
        self.assertEqual(p.returncode, 1)
        self.assertIn('no devices (Peer) found', p.stderr)
        p = self.run_it(stdin='not json')
        self.assertEqual(p.returncode, 1)
        self.assertIn('input is not valid JSON', p.stderr)


if __name__ == '__main__':
    unittest.main()

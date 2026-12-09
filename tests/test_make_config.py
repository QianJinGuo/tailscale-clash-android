"""make_config.py — the one-command generator."""
import os
import stat
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import helpers  # noqa: E402

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

PEERS = helpers.fixture('peers.txt')
KEY = helpers.fixture('key.txt')
KEY_VALUE = open(KEY).read().strip()
OUTBOUND = {'name': 'Tailscale', 'type': 'tailscale', 'hostname': 'my-phone', 'auth-key': KEY_VALUE,
            'udp': True, 'accept-routes': False}
NEW_RULES = [
    'DOMAIN-SUFFIX,ts.net,Tailscale',
    'IP-CIDR,100.101.102.103/32,Tailscale,no-resolve',
    'IP-CIDR,100.55.66.77/32,Tailscale,no-resolve',
    'IP-CIDR,100.100.100.100/32,Tailscale,no-resolve',
]


@unittest.skipIf(yaml is None, 'PyYAML is not installed')
class MakeConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        with open(helpers.fixture('original.yaml'), encoding='utf-8') as f:
            self.original = yaml.safe_load(f)

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, *extra, orig='original.yaml', out='out.yaml', env=None):
        path = os.path.join(self.dir, out)
        env = dict(env or {})  # a key passed here is intentional; anything else comes from the environment
        proc = helpers.py('make_config.py', '--in', helpers.fixture(orig), '--out', path, '--hostname', 'my-phone',
                          *extra, env=env)
        return proc, path

    def load(self, path):
        with open(path, encoding='utf-8') as f:
            return yaml.safe_load(f)

    def assert_ok(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip().splitlines()[-1], 'self-check passed')

    def test_default_per_device_with_key_file(self):
        proc, path = self.make('--peers', PEERS, '--auth-key-file', KEY)
        self.assert_ok(proc)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        data = self.load(path)
        self.assertEqual(data['proxies'][:-1], self.original['proxies'])
        self.assertEqual(data['proxies'][-1], OUTBOUND)
        self.assertEqual(data['rules'][:4], NEW_RULES)
        self.assertEqual(data['rules'][4:], self.original['rules'])
        self.assertEqual(data['dns']['nameserver'], self.original['dns']['nameserver'])
        self.assertEqual(data['dns']['nameserver-policy'], {'+.ts.net': 'tailscale://Tailscale'})
        for k in ('proxy-groups', 'rule-providers', 'mixed-port', 'mode', 'ipv6', 'unified-delay', 'log-level'):
            self.assertEqual(data[k], self.original[k])
        # the console output must never echo credentials
        for secret in ('password-a', 'password-b', KEY_VALUE):
            self.assertNotIn(secret, proc.stdout + proc.stderr)

    def test_whole_range_and_login_link(self):
        proc, path = self.make('--whole-range')
        self.assert_ok(proc)
        data = self.load(path)
        self.assertNotIn('auth-key', data['proxies'][-1])
        self.assertEqual(data['rules'][1], 'IP-CIDR,100.64.0.0/10,Tailscale,no-resolve')

    def test_key_from_environment_variable(self):
        proc, path = self.make('--peers', PEERS, env={'TS_AUTH_KEY': 'tskey-auth-fromenv'})
        self.assert_ok(proc)
        self.assertEqual(self.load(path)['proxies'][-1]['auth-key'], 'tskey-auth-fromenv')
        self.assertNotIn('tskey-auth-fromenv', proc.stdout + proc.stderr)

    def test_dns_off_original_gets_builtin_equivalent(self):
        proc, path = self.make('--peers', PEERS, orig='original-dns-off.yaml')
        self.assert_ok(proc)
        dns = self.load(path)['dns']
        self.assertIs(dns['enable'], True)
        self.assertEqual(dns['fake-ip-range'], '28.0.0.0/8')
        self.assertEqual(dns['nameserver'][-1], 'system://')
        self.assertEqual(dns['nameserver-policy'], {'+.ts.net': 'tailscale://Tailscale'})

    def test_dns_off_original_can_be_kept(self):
        proc, path = self.make('--peers', PEERS, '--dns', 'keep', orig='original-dns-off.yaml')
        self.assert_ok(proc)
        dns = self.load(path)['dns']
        self.assertEqual(dns['nameserver'], ['https://dns.example.com/dns-query'])
        self.assertIs(dns['enable'], True)

    def test_pins_accept_routes_no_local_api_and_custom_name(self):
        proc, path = self.make('--peers', PEERS, '--pin', 'tcp-concurrent,sniffer', '--accept-routes',
                               '--no-local-api', '--name', 'MyTS')
        self.assert_ok(proc)
        data = self.load(path)
        self.assertIs(data['tcp-concurrent'], True)
        self.assertEqual(data['sniffer'], {'enable': True})
        self.assertIs(data['proxies'][-1]['accept-routes'], True)
        self.assertEqual(data['proxies'][-1]['name'], 'MyTS')
        self.assertEqual(data['rules'][:3], [r.replace('Tailscale', 'MyTS') for r in NEW_RULES[:3]])
        self.assertEqual(data['dns']['nameserver-policy'], {'+.ts.net': 'tailscale://MyTS'})

    def test_provider_only_original(self):
        src = os.path.join(self.dir, 'provider-only.yaml')
        data = {k: v for k, v in self.original.items() if k != 'proxies'}
        data['proxy-groups'] = [{'name': 'Proxy', 'type': 'select', 'proxies': ['DIRECT']}]
        with open(src, 'w', encoding='utf-8') as f:
            yaml.safe_dump(data, f)
        path = os.path.join(self.dir, 'out.yaml')
        proc = helpers.py('make_config.py', '--in', src, '--out', path, '--hostname', 'my-phone', '--whole-range')
        self.assert_ok(proc)
        self.assertEqual([p['name'] for p in self.load(path)['proxies']], ['Tailscale'])

    # ---- rejected input ----
    def test_address_rules_are_mutually_exclusive(self):
        self.assertEqual(self.make('--peers', PEERS, '--whole-range')[0].returncode, 1)
        p, _ = self.make()
        self.assertEqual(p.returncode, 1)
        self.assertIn('choose one address-rule style', p.stdout)

    def test_refuses_to_overwrite_the_original(self):
        p = helpers.py('make_config.py', '--in', helpers.fixture('original.yaml'), '--out', helpers.fixture('original.yaml'),
                       '--hostname', 'my-phone', '--whole-range')
        self.assertEqual(p.returncode, 1)
        self.assertIn('must not be the same file as --in', p.stdout)

    def test_rejects_bad_hostname(self):
        p, _ = self.make('--whole-range', out='x.yaml')
        self.assertEqual(p.returncode, 0, p.stdout)
        p = helpers.py('make_config.py', '--in', helpers.fixture('original.yaml'), '--out', os.path.join(self.dir, 'y.yaml'),
                       '--hostname', 'My Phone', '--whole-range')
        self.assertEqual(p.returncode, 1)
        self.assertIn('--hostname', p.stdout)

    def test_rejects_config_that_already_has_tailscale(self):
        p = helpers.py('make_config.py', '--in', helpers.fixture('merged.yaml'), '--out', os.path.join(self.dir, 'z.yaml'),
                       '--hostname', 'my-phone', '--whole-range')
        self.assertEqual(p.returncode, 1)
        self.assertIn('already contains a Tailscale outbound', p.stdout)

    def test_rejects_colliding_outbound_name(self):
        p, _ = self.make('--whole-range', '--name', 'node-a')
        self.assertEqual(p.returncode, 1)
        self.assertIn('collides with an existing node, group or reserved name', p.stdout)

    def test_missing_required_arguments(self):
        p = helpers.py('make_config.py', '--in', helpers.fixture('original.yaml'))
        self.assertEqual(p.returncode, 2)
        self.assertIn('make_config.py', p.stderr)


if __name__ == '__main__':
    unittest.main()

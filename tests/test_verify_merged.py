"""verify_merged.py — the static "only additions" checker."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import helpers  # noqa: E402

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

ORIG = helpers.fixture('original.yaml')
MERGED = helpers.fixture('merged.yaml')
PEERS = helpers.fixture('peers.txt')
KEY = helpers.fixture('key.txt')
SECRET_STRINGS = ('password-a', 'password-b', 'tskey-auth-fakekey')


@unittest.skipIf(yaml is None, 'PyYAML is not installed')
class VerifyMerged(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        with open(MERGED, encoding='utf-8') as f:
            self.good = yaml.safe_load(f)

    def tearDown(self):
        self.tmp.cleanup()

    def variant(self, mutate, name='variant.yaml'):
        data = yaml.safe_load(yaml.safe_dump(self.good))  # deep copy
        mutate(data)
        path = os.path.join(self.dir, name)
        with open(path, 'w', encoding='utf-8') as f:
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
        return path

    def check(self, *args):
        return helpers.py('verify_merged.py', *args)

    def assert_clean(self, text):
        for s in SECRET_STRINGS:
            self.assertNotIn(s, text)

    # ---- passing cases ----
    def test_per_device_ok(self):
        p = self.check(ORIG, MERGED, '--peers', PEERS, '--expect-key', KEY)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(p.stdout.splitlines()[0], 'OK')
        self.assertIn('"mode": "per-device"', p.stdout)
        self.assert_clean(p.stdout)

    def test_per_device_with_literal_key_ok(self):
        p = self.check(ORIG, MERGED, '--peers', PEERS, '--expect-key', 'tskey-auth-fakekeyfakekeyfakekeyfake')
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_expect_key_from_environment_ok(self):
        p = helpers.py('verify_merged.py', ORIG, MERGED, '--peers', PEERS, '--expect-key-env', 'TS_AUTH_KEY',
                       env={'TS_AUTH_KEY': 'tskey-auth-fakekeyfakekeyfakekeyfake'})
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertNotIn('tskey-auth-fakekey', p.stdout)

    def test_expect_key_environment_missing_or_wrong(self):
        p = helpers.py('verify_merged.py', ORIG, MERGED, '--peers', PEERS, '--expect-key-env', 'TS_AUTH_KEY',
                       env={'TS_AUTH_KEY': None})
        self.assertEqual(p.returncode, 1)
        self.assertIn('TS_AUTH_KEY is empty or unset', p.stdout)
        p = helpers.py('verify_merged.py', ORIG, MERGED, '--peers', PEERS, '--expect-key-env', 'TS_AUTH_KEY',
                       env={'TS_AUTH_KEY': 'tskey-auth-wrong'})
        self.assertEqual(p.returncode, 1)
        self.assertIn('does not match the key in TS_AUTH_KEY', p.stdout)

    def test_expect_key_env_is_exclusive(self):
        p = self.check(ORIG, MERGED, '--peers', PEERS, '--expect-key-env', 'TS_AUTH_KEY',
                       '--expect-key', KEY)
        self.assertEqual(p.returncode, 2)
        self.assertIn('cannot be combined', p.stdout)

    def test_whole_range_ok(self):
        def to_whole(data):
            data['rules'][1:4] = ['IP-CIDR,100.64.0.0/10,Tailscale,no-resolve']
        p = self.check(ORIG, self.variant(to_whole))
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn('"mode": "whole-range"', p.stdout)

    def test_whole_range_followed_by_local_api_rule_ok(self):
        def to_whole(data):
            data['rules'][1:3] = ['IP-CIDR,100.64.0.0/10,Tailscale,no-resolve']
        p = self.check(ORIG, self.variant(to_whole))
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_dns_enable_flipped_to_true_is_fine_with_a_note(self):
        with open(helpers.fixture('original-dns-off.yaml'), encoding='utf-8') as f:
            data = yaml.safe_load(f)
        data['proxies'].append({k: v for k, v in self.good['proxies'][2].items() if k != 'auth-key'})
        data['rules'] = ['DOMAIN-SUFFIX,ts.net,Tailscale', 'IP-CIDR,100.64.0.0/10,Tailscale,no-resolve'] + data['rules']
        data['dns']['enable'] = True
        data['dns']['nameserver-policy'] = {'+.ts.net': 'tailscale://Tailscale'}
        path = os.path.join(self.dir, 'flipped.yaml')
        with open(path, 'w', encoding='utf-8') as f:
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
        p = self.check(helpers.fixture('original-dns-off.yaml'), path, '--expect-no-key')
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn('dns.enable was not true', p.stdout)

    # ---- rejected cases ----
    def test_tampered_node(self):
        def tamper(data):
            data['proxies'][0]['password'] = 'changed'
        p = self.check(ORIG, self.variant(tamper), '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn('was modified', p.stdout)
        self.assertNotIn('changed', p.stdout)

    def test_missing_device_rule(self):
        def drop(data):
            del data['rules'][2]
        p = self.check(ORIG, self.variant(drop), '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn('missing device 100.55.66.77/32', p.stdout)

    def test_per_device_needs_peers_flag(self):
        p = self.check(ORIG, MERGED)
        self.assertEqual(p.returncode, 1)
        self.assertIn('pass --peers', p.stdout)

    def test_whole_range_rejected_when_peers_given(self):
        def whole(data):
            data['rules'][1:4] = ['IP-CIDR,100.64.0.0/10,Tailscale,no-resolve']
        p = self.check(ORIG, self.variant(whole), '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn('whole-range 100.64.0.0/10 style', p.stdout)

    def test_address_rule_without_no_resolve(self):
        def strip(data):
            data['rules'][2] = 'IP-CIDR,100.55.66.77/32,Tailscale'
        p = self.check(ORIG, self.variant(strip), '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn('missing no-resolve', p.stdout)

    def test_rules_must_stay_first(self):
        def reorder(data):
            data['rules'][0], data['rules'][4] = data['rules'][4], data['rules'][0]
        p = self.check(ORIG, self.variant(reorder), '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn('rules[0] must be', p.stdout)

    def test_original_rule_changed(self):
        def change(data):
            data['rules'][-1] = 'MATCH,DIRECT'
        p = self.check(ORIG, self.variant(change), '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn('must equal the original', p.stdout)

    def test_group_changed(self):
        def change(data):
            data['proxy-groups'][0]['proxies'].append('Tailscale')
        p = self.check(ORIG, self.variant(change), '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn('proxy-groups was modified', p.stdout)

    def test_missing_dns_policy(self):
        def change(data):
            del data['dns']['nameserver-policy']
        p = self.check(ORIG, self.variant(change), '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn("'+.ts.net'", p.stdout)

    def test_key_mismatch(self):
        p = self.check(ORIG, MERGED, '--peers', PEERS, '--expect-key', 'tskey-auth-wrong')
        self.assertEqual(p.returncode, 1)
        self.assertIn('does not match the given auth key', p.stdout)

    def test_key_present_but_link_mode_expected(self):
        p = self.check(ORIG, MERGED, '--peers', PEERS, '--expect-no-key')
        self.assertEqual(p.returncode, 1)
        self.assertIn('carries an auth-key', p.stdout)

    def test_extra_top_level_key(self):
        def add(data):
            data['find-process-mode'] = 'off'
        p = self.check(ORIG, self.variant(add), '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn('unexpected top-level key find-process-mode', p.stdout)
        p = self.check(ORIG, self.variant(add, 'v2.yaml'), '--peers', PEERS, '--allow-top', 'find-process-mode')
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_ephemeral_node(self):
        def change(data):
            data['proxies'][2]['ephemeral'] = True
        p = self.check(ORIG, self.variant(change), '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn('ephemeral', p.stdout)

    def test_no_tailscale_outbound(self):
        p = self.check(ORIG, ORIG, '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn('tailscale', p.stdout)

    # ---- dns handling ----
    def test_dns_replace_needs_flag(self):
        def replace(data):
            data['dns']['nameserver'] = ['119.29.29.29']
        path = self.variant(replace)
        p = self.check(ORIG, path, '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn('--allow-dns-replace', p.stdout)
        p = self.check(ORIG, path, '--peers', PEERS, '--allow-dns-replace')
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_dns_enable_must_be_true(self):
        def disable(data):
            data['dns']['enable'] = False
        p = self.check(ORIG, self.variant(disable), '--peers', PEERS, '--allow-dns-replace')
        self.assertEqual(p.returncode, 1)
        self.assertIn('dns.enable must be true', p.stdout)

    # ---- usage / robustness ----
    def test_bad_peers_file(self):
        bad = os.path.join(self.dir, 'peers.txt')
        with open(bad, 'w') as f:
            f.write('100.1.2.3\nnot-an-ip\n')
        p = self.check(ORIG, MERGED, '--peers', bad)
        self.assertEqual(p.returncode, 2)
        self.assertIn('not an IPv4 address', p.stdout)

    def test_broken_yaml(self):
        broken = os.path.join(self.dir, 'broken.yaml')
        with open(broken, 'w') as f:
            f.write('proxies: [\n')
        p = self.check(ORIG, broken, '--peers', PEERS)
        self.assertEqual(p.returncode, 1)
        self.assertIn('cannot read', p.stdout)

    def test_missing_file_and_usage(self):
        self.assertEqual(self.check(ORIG, '/nonexistent.yaml', '--peers', PEERS).returncode, 1)
        p = self.check()
        self.assertEqual(p.returncode, 2)
        self.assertIn('verify_merged.py', p.stderr + p.stdout)


if __name__ == '__main__':
    unittest.main()

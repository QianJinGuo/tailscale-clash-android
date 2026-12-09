"""ts_check.py — the acceptance script, run end to end against the fake adb."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import helpers  # noqa: E402

FAST = {'TS_CHECK_PAUSE': '0.05'}


def check(*args, **env):
    return helpers.py('ts_check.py', *args, env=dict(FAST, **env))


class TsCheck(unittest.TestCase):
    def test_by_device_name_passes(self):
        p = check('my-laptop.example.ts.net')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(p.stdout.count('[pass]'), 7)
        self.assertIn('[pass] The Tailscale rules sit first — 4 rules; #1 DomainSuffix ts.net -> Tailscale; address rules: per-device, 1 × /32', p.stdout)
        self.assertIn('my-laptop.example.ts.net resolved to 100.101.102.103', p.stdout)
        self.assertIn('Target my-laptop.example.ts.net:22 reachable', p.stdout)
        self.assertIn('match DomainSuffix(ts.net) using Tailscale', p.stdout)
        self.assertIn('Summary: 7 passed, 0 failed, 0 skipped', p.stdout)

    def test_by_address_with_closed_port_counts_as_reachable(self):
        p = check('100.101.102.103:445', TS_TAILNET='example.ts.net')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn('connection refused', p.stdout)
        self.assertIn('Summary: 7 passed', p.stdout)

    def test_without_a_target_the_reachability_check_is_skipped(self):
        p = check(TS_TAILNET='example.ts.net')
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn('[skip] Target reachable', p.stdout)
        self.assertIn('Summary: 6 passed, 0 failed, 1 skipped', p.stdout)

    def test_address_outside_the_rules_is_reported(self):
        p = check('100.9.9.9:22', TS_TAILNET='example.ts.net')
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn('[note] target address 100.9.9.9 is not in the per-device rules', p.stdout)
        self.assertIn('not via Tailscale', p.stdout)
        self.assertIn('1 failed', p.stdout)

    def test_weak_evidence_alone_fails(self):
        # probe-check.ts.net NXDOMAIN is what public DNS also says; without TS_TAILNET or a device
        # name the node check must fail instead of passing on that weak evidence
        p = check('100.101.102.103:22')
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn('[FAIL] Tailscale node started and logged in', p.stdout)
        self.assertIn('weak evidence only', p.stdout)
        self.assertIn('Summary: 6 passed, 1 failed', p.stdout)

    def test_wrong_outbound_name_fails(self):
        p = check('my-laptop.example.ts.net', TS_NAME='Nope')
        self.assertEqual(p.returncode, 1)
        self.assertIn('[FAIL] The config has a Tailscale outbound', p.stdout)
        self.assertIn('Summary: 4 passed, 3 failed', p.stdout)

    def test_tailnet_variable_gives_strong_evidence_for_a_bare_name(self):
        # the target is an address, so the tailnet has to come from TS_TAILNET for the DNS check to be conclusive
        p = check('100.101.102.103:22', TS_TAILNET='example.ts.net')
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn('probe-check.example.ts.net got MagicDNS\'s own NXDOMAIN', p.stdout)
        self.assertNotIn('[note]', p.stdout)

    def test_whole_range_rules_are_recognised(self):
        p = check('my-laptop.example.ts.net', FAKE_ADB_RULES='whole')
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn('address rules: whole-range 100.64.0.0/10', p.stdout)

    def test_unrelated_100x_443_log_line_is_not_the_target(self):
        # the decoy is a 100.x:443 connection that is not this target; the old substring filter
        # would report it as "connected to the target but not via Tailscale"
        p = check('my-laptop.example.ts.net:443', FAKE_ADB_DECOY='1',
                  FAKE_ADB_NO_LOG_FOR='my-laptop.example.ts.net')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn('[skip] Target reachable', p.stdout)
        self.assertIn('no connection to my-laptop.example.ts.net', p.stdout)
        self.assertNotIn('connected to the target but not via Tailscale', p.stdout)

    def test_target_logged_by_resolved_ip_is_recognised(self):
        # MagicDNS resolved the name to 100.101.102.103; the kernel may log the dial by that IP
        p = check('my-laptop.example.ts.net:443', FAKE_ADB_LOG_TARGET_AS_IP='1')
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn('[pass] Target my-laptop.example.ts.net:443 reachable', p.stdout)
        self.assertIn('--> 100.101.102.103:443', p.stdout)

    def test_missing_phone_curl_is_reported_clearly(self):
        p = check('my-laptop.example.ts.net', FAKE_ADB_NO_CURL='1')
        self.assertEqual(p.returncode, 1, p.stdout)
        # the API is reached through adb forward, so the core check must still pass
        self.assertIn('[pass] Clash core is running', p.stdout)
        self.assertIn('[FAIL] Proxy works — phone-side curl is missing', p.stdout)
        self.assertIn('[FAIL] Target my-laptop.example.ts.net:22 reachable — phone-side curl is missing', p.stdout)
        self.assertNotIn('Clash is not running', p.stdout)

    def test_rejects_shell_metacharacters_in_the_target(self):
        p = check('100.101.102.103;id:22')
        self.assertEqual(p.returncode, 2)
        self.assertIn('target must be a hostname or IPv4 address', p.stderr)

    def test_rejects_bad_test_url(self):
        p = check('my-laptop.example.ts.net', TEST_URL='https://example.com/a b')
        self.assertEqual(p.returncode, 2)
        self.assertIn('TEST_URL', p.stderr)

    def test_rejects_non_loopback_clash_addr(self):
        p = check('my-laptop.example.ts.net', CLASH_ADDR='10.0.0.1:9090')
        self.assertEqual(p.returncode, 2)
        self.assertIn('loopback', p.stderr)

    def test_environment_is_required(self):
        p = helpers.py('ts_check.py', env={'CLASH_SECRET': None, **FAST})
        self.assertEqual(p.returncode, 2)
        self.assertIn('CLASH_SECRET', p.stderr)


if __name__ == '__main__':
    unittest.main()

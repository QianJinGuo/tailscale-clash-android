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
        self.assertEqual(p.stdout.count('[通过]'), 7)
        self.assertIn('[通过] Tailscale 规则排在最前 — 共 4 条; 第 1 条 DomainSuffix ts.net -> Tailscale; 地址规则: 按设备, 1 条 /32', p.stdout)
        self.assertIn('my-laptop.example.ts.net 解析得到 100.101.102.103', p.stdout)
        self.assertIn('目标 my-laptop.example.ts.net:22 可达', p.stdout)
        self.assertIn('match DomainSuffix(ts.net) using Tailscale', p.stdout)
        self.assertIn('汇总: 7 项通过, 0 项失败, 0 项跳过', p.stdout)

    def test_by_address_with_closed_port_counts_as_reachable(self):
        p = check('100.101.102.103:445')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn('connection refused', p.stdout)
        self.assertIn('汇总: 7 项通过', p.stdout)

    def test_without_a_target_the_reachability_check_is_skipped(self):
        p = check()
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn('[跳过] 目标可达', p.stdout)
        self.assertIn('汇总: 6 项通过, 0 项失败, 1 项跳过', p.stdout)

    def test_address_outside_the_rules_is_reported(self):
        p = check('100.9.9.9:22')
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn('[提醒] 目标地址 100.9.9.9 不在「按设备」的规则里', p.stdout)
        self.assertIn('没有经过 Tailscale', p.stdout)
        self.assertIn('1 项失败', p.stdout)

    def test_wrong_outbound_name_fails(self):
        p = check('my-laptop.example.ts.net', TS_NAME='Nope')
        self.assertEqual(p.returncode, 1)
        self.assertIn('[失败] 配置里有 Tailscale 出站', p.stdout)
        self.assertIn('汇总: 4 项通过, 3 项失败', p.stdout)

    def test_tailnet_variable_gives_strong_evidence_for_a_bare_name(self):
        # the target is an address, so the tailnet has to come from TS_TAILNET for the DNS check to be conclusive
        p = check('100.101.102.103:22', TS_TAILNET='example.ts.net')
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn('probe-check.example.ts.net 得到 MagicDNS 自己的 NXDOMAIN', p.stdout)
        self.assertNotIn('[提醒]', p.stdout)

    def test_whole_range_rules_are_recognised(self):
        p = check('my-laptop.example.ts.net', FAKE_ADB_RULES='whole')
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn('地址规则: 整段 100.64.0.0/10', p.stdout)

    def test_environment_is_required(self):
        p = helpers.py('ts_check.py', env={'CLASH_SECRET': None, **FAST})
        self.assertEqual(p.returncode, 2)
        self.assertIn('CLASH_SECRET', p.stderr)


if __name__ == '__main__':
    unittest.main()

"""route_probe.py — routing regression (run / parse / compare), including a full run against the fake adb."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import helpers  # noqa: E402

RAW = '\n'.join(json.dumps(d) for d in [
    {'type': 'info', 'payload': '[TCP] 172.19.0.1:40001 --> github.com:443 match RuleSet(proxy) using Proxy[node-b]'},
    {'type': 'debug', 'payload': 'unrelated noise'},
    {'type': 'info', 'payload': '[TCP] 172.19.0.1:40002 --> www.baidu.com:443 match RuleSet(direct) using DIRECT'},
    {'type': 'info', 'payload': '[TCP] 172.19.0.1:40003 --> github.com:443 match RuleSet(proxy) using Proxy[node-a]'},
]) + '\n'
FAST = {'ROUTE_PROBE_PAUSE': '0.05'}


class ParseAndCompare(unittest.TestCase):
    def test_parse_keeps_first_hit_per_host_and_escapes_are_decoded(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'dump.jsonl')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(RAW.replace('-->', '--\\u003e'))
            p = helpers.py('route_probe.py', 'parse', path)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.splitlines(), [
            'github.com\tmatch RuleSet(proxy) using Proxy[node-b]',
            'www.baidu.com\tmatch RuleSet(direct) using DIRECT',
        ])

    def table(self, d, name, lines):
        path = os.path.join(d, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
        return path

    def test_compare_identical_node_change_is_not_a_difference(self):
        with tempfile.TemporaryDirectory() as d:
            a = self.table(d, 'a.txt', ['github.com\tmatch RuleSet(proxy) using Proxy[node-a]', 'www.baidu.com\tmatch RuleSet(direct) using DIRECT'])
            b = self.table(d, 'b.txt', ['github.com\tmatch RuleSet(proxy) using Proxy[node-b]', 'www.baidu.com\tmatch RuleSet(direct) using DIRECT'])
            p = helpers.py('route_probe.py', 'compare', a, b)
            self.assertEqual(p.returncode, 0, p.stdout)
            self.assertIn('2 identical on "rule + group"', p.stdout)
            self.assertIn('differ only in the concrete node', p.stdout)

    def test_compare_reports_routing_differences_and_one_sided_hosts(self):
        with tempfile.TemporaryDirectory() as d:
            a = self.table(d, 'a.txt', ['github.com\tmatch RuleSet(proxy) using Proxy[node-a]', 'x.com\tmatch Match using Proxy[node-a]', 'only-before.com\tmatch Match using Proxy[node-a]'])
            b = self.table(d, 'b.txt', ['github.com\tmatch RuleSet(direct) using DIRECT', 'x.com\tmatch Match using Proxy[node-a]', 'only-after.com\tmatch Match using Proxy[node-a]'])
            p = helpers.py('route_probe.py', 'compare', a, b)
            self.assertEqual(p.returncode, 1)
            self.assertIn('1 different', p.stdout)
            self.assertIn('github.com', p.stdout)
            self.assertIn('only in the before table: only-before.com', p.stdout)
            self.assertIn('only in the after table: only-after.com', p.stdout)

    def test_compare_refuses_empty_tables(self):
        with tempfile.TemporaryDirectory() as d:
            a = self.table(d, 'a.txt', ['github.com\tmatch Match using Proxy[node-a]'])
            p = helpers.py('route_probe.py', 'compare', a, self.table(d, 'empty.txt', []))
            self.assertEqual(p.returncode, 1)
            self.assertIn('one of the tables is empty', p.stderr + p.stdout)


class RunAgainstFakePhone(unittest.TestCase):
    def test_run_twice_and_compare(self):
        with tempfile.TemporaryDirectory() as d:
            hosts = os.path.join(d, 'hosts.txt')
            with open(hosts, 'w') as f:
                f.write('# a comment\nwww.google.com\nwww.baidu.com\ngithub.com\n8.8.8.8\n192.168.0.1\n')
            before, after = os.path.join(d, 'before.txt'), os.path.join(d, 'after.txt')
            first = helpers.py('route_probe.py', 'run', '--hosts', hosts, '--out', before, env=FAST)
            second = helpers.py('route_probe.py', 'run', '--hosts', hosts, '--out', after, env=FAST)
            for p in (first, second):
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            with open(before, encoding='utf-8') as f:
                lines = f.read().splitlines()
            self.assertEqual(len(lines), 4)  # 192.168.0.1 never answers
            self.assertIn('www.baidu.com\tmatch RuleSet(direct) using DIRECT', lines)
            self.assertIn('no answer from: 192.168.0.1', first.stderr)
            p = helpers.py('route_probe.py', 'compare', before, after)
            self.assertEqual(p.returncode, 0, p.stdout)

    def test_run_needs_the_environment(self):
        p = helpers.py('route_probe.py', 'run', env={'CLASH_SECRET': None})
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('CLASH_SECRET', p.stderr + p.stdout)

    def test_run_rejects_a_host_with_shell_metacharacters(self):
        with tempfile.TemporaryDirectory() as d:
            hosts = os.path.join(d, 'hosts.txt')
            with open(hosts, 'w') as f:
                f.write('github.com;touch /tmp/route-probe-pwned\n')
            p = helpers.py('route_probe.py', 'run', '--hosts', hosts, env=FAST)
        self.assertEqual(p.returncode, 1)
        self.assertIn('not hostnames or IPv4 addresses', p.stderr)
        self.assertFalse(os.path.exists('/tmp/route-probe-pwned'))

    def test_run_reports_missing_phone_curl(self):
        with tempfile.TemporaryDirectory() as d:
            hosts = os.path.join(d, 'hosts.txt')
            with open(hosts, 'w') as f:
                f.write('github.com\n')
            p = helpers.py('route_probe.py', 'run', '--hosts', hosts, env=dict(FAST, FAKE_ADB_NO_CURL='1'))
        self.assertEqual(p.returncode, 1)
        self.assertIn('phone-side curl is missing', p.stderr)
        self.assertNotIn('0 produced a routing result', p.stderr)

    def test_run_rejects_non_loopback_clash_addr(self):
        with tempfile.TemporaryDirectory() as d:
            hosts = os.path.join(d, 'hosts.txt')
            with open(hosts, 'w') as f:
                f.write('github.com\n')
            p = helpers.py('route_probe.py', 'run', '--hosts', hosts, env=dict(FAST, CLASH_ADDR='10.0.0.1:9090'))
        self.assertEqual(p.returncode, 1)
        self.assertIn('loopback', p.stderr)


if __name__ == '__main__':
    unittest.main()

"""ui_find.py — locating controls in a uiautomator dump, and clash_api.sh — the adb wrapper."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import helpers  # noqa: E402

XML = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<hierarchy rotation="0"><node index="0" text="" resource-id="" class="android.widget.FrameLayout" package="x" '
    'content-desc="" checkable="false" checked="false" clickable="false" enabled="true" focusable="false" '
    'focused="false" scrolling="false" long-clickable="false" password="false" selected="false" bounds="[0,0][1264,2780]">'
    '<node index="0" text="Profiles" resource-id="" class="android.widget.TextView" package="x" content-desc="" '
    'clickable="false" bounds="[350,1210][1089,1286]" />'
    '<node index="0" text="" resource-id="" class="android.widget.ImageView" package="x" content-desc="Save" '
    'clickable="true" bounds="[1098,185][1203,290]" />'
    '<node index="0" text="ProfileCard" resource-id="" class="android.widget.TextView" package="x" content-desc="" '
    'clickable="false" bounds="[288,718][653,794]" />'
    '</node></hierarchy>'
).replace('clickable="false" bounds', 'clickable="false" selected="false" bounds')


class UiFind(unittest.TestCase):
    def test_exact_match_by_text_and_by_description(self):
        p = helpers.py('ui_find.py', 'Profiles', stdin=XML)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(p.stdout.startswith('719 1248 | '), p.stdout)
        p = helpers.py('ui_find.py', 'Save', stdin=XML)
        self.assertEqual(p.returncode, 0)
        self.assertTrue(p.stdout.startswith('1150 237 | '), p.stdout)
        self.assertIn("desc='Save'", p.stdout)

    def test_contains_is_case_insensitive(self):
        p = helpers.py('ui_find.py', '-c', 'profilecard', stdin=XML)
        self.assertEqual(p.returncode, 0)
        self.assertTrue(p.stdout.startswith('470 756 | '), p.stdout)

    def test_list_everything_with_text(self):
        p = helpers.py('ui_find.py', '--all', stdin=XML)
        self.assertEqual(len(p.stdout.splitlines()), 3)

    def test_not_found_and_broken_xml(self):
        p = helpers.py('ui_find.py', 'Nope', stdin=XML)
        self.assertEqual(p.returncode, 1)
        self.assertIn('not found', p.stdout)
        p = helpers.py('ui_find.py', 'x', stdin='<broken')
        self.assertEqual(p.returncode, 1)
        self.assertIn('failed to parse the UI tree', p.stdout)

    def test_usage(self):
        p = helpers.py('ui_find.py', stdin=XML)
        self.assertEqual(p.returncode, 2)
        self.assertIn('ui_find.py', p.stderr)


@unittest.skipIf(os.name == 'nt', 'clash_api.sh is a bash script')
class ClashApi(unittest.TestCase):
    def test_get_and_query_with_ampersand(self):
        p = helpers.run([helpers.script('clash_api.sh'), '/version'])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), '{"meta":true,"version":"fake-core-1.0"}')
        p = helpers.run([helpers.script('clash_api.sh'), '/dns/query?name=my-laptop.example.ts.net&type=A'])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('"Status":0', p.stdout)
        p = helpers.run([helpers.script('clash_api.sh'), '/proxies/Nope'])
        self.assertIn('proxy not found', p.stdout)

    def test_double_slash_is_tolerated(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, 'curl.log')
            p = helpers.run([helpers.script('clash_api.sh'), '//version'], env={'FAKE_CURL_LOG': log})
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn('"meta":true', p.stdout)
            with open(log, encoding='utf-8') as f:
                call = f.read().splitlines()[-1]
        url = [a for a in call.split() if a.startswith('http://')][-1]
        self.assertNotIn('//version', url.replace('http://', '', 1))  # the fake API rejects //version

    def test_triple_slash_is_tolerated(self):
        p = helpers.run([helpers.script('clash_api.sh'), '///version'])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('"meta":true', p.stdout)
        self.assertNotIn('duplicate slash', p.stdout)

    def test_rejects_a_non_loopback_addr(self):
        p = helpers.run([helpers.script('clash_api.sh'), '/version'], env={'CLASH_ADDR': '10.0.0.1:9090'})
        self.assertEqual(p.returncode, 2)
        self.assertIn('loopback', p.stderr)

    def test_rejects_a_malformed_method(self):
        p = helpers.run([helpers.script('clash_api.sh'), '/version'], env={'CLASH_METHOD': 'GET;id'})
        self.assertEqual(p.returncode, 2)
        self.assertIn('CLASH_METHOD', p.stderr)

    def test_environment_is_required(self):
        p = helpers.run([helpers.script('clash_api.sh'), '/version'], env={'CLASH_SECRET': None})
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('CLASH_SECRET', p.stderr)


class Sources(unittest.TestCase):
    def test_every_python_script_compiles(self):
        import py_compile
        for name in sorted(os.listdir(helpers.SCRIPTS)):
            if name.endswith('.py'):
                try:
                    py_compile.compile(os.path.join(helpers.SCRIPTS, name), doraise=True)
                except py_compile.PyCompileError as e:
                    self.fail('%s does not compile: %s' % (name, e))

    @unittest.skipIf(os.name == 'nt', 'bash syntax check needs bash')
    def test_shell_script_is_valid_bash(self):
        p = helpers.run(['bash', '-n', helpers.script('clash_api.sh')])
        self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == '__main__':
    unittest.main()

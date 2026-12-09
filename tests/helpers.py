"""Shared helpers for the test-suite. Everything here runs against fake data and a fake `adb` — no phone needed."""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, 'scripts')
BIN = os.path.join(ROOT, 'tests', 'bin')
FIXTURES = os.path.join(ROOT, 'tests', 'fixtures')
_STATE_DIR = tempfile.mkdtemp(prefix='tailscale-clash-tests-')
_STATE = 0


def script(name):
    return os.path.join(SCRIPTS, name)


def fixture(name):
    return os.path.join(FIXTURES, name)


def fresh_state():
    """A private state file for the fake adb, so tests never see each other's remembered hosts."""
    global _STATE
    _STATE += 1
    return os.path.join(_STATE_DIR, 'adb-state-%d.json' % _STATE)


def run(args, env=None, stdin=None, cwd=None, timeout=180):
    """Run a command with tests/bin first on PATH (so `adb` is the fake one). Returns CompletedProcess."""
    e = dict(os.environ)
    e['PATH'] = BIN + os.pathsep + e.get('PATH', '')
    e.setdefault('CLASH_SERIAL', 'FAKESERIAL')
    e.setdefault('CLASH_SECRET', 'fake-secret')
    e['FAKE_ADB_STATE'] = fresh_state()
    for k, v in (env or {}).items():
        if v is None:
            e.pop(k, None)
        else:
            e[k] = v
    return subprocess.run(args, input=stdin, capture_output=True, text=True, env=e, cwd=cwd, timeout=timeout)


def py(name, *args, **kwargs):
    return run([sys.executable, script(name)] + list(args), **kwargs)


def out_and_err(proc):
    return proc.stdout + proc.stderr

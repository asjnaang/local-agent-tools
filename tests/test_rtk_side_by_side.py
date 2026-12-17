"""RTK and the read guard side by side in Claude Code: neither setup step removes the other's
hook, and the guard does not block commands RTK has rewritten. RTK itself is not run here."""
import importlib.util
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / 'bin/agentic_guard.py'
RTK_ENTRY = {"matcher": "Bash", "hooks": [{"type": "command", "command": "~/.claude/hooks/rtk-rewrite.sh"}]}


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def guard(event, cwd):
    result = subprocess.run([sys.executable, str(GUARD)], input=json.dumps({**event, 'cwd': str(cwd)}),
                            capture_output=True, text=True, timeout=20)
    return result.returncode


class RtkSideBySideTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / 'home'
        (self.home / '.claude').mkdir(parents=True)
        self.settings = self.home / '.claude/settings.json'
        self.settings.write_text(json.dumps({"hooks": {"PreToolUse": [RTK_ENTRY]}}))
        with contextlib.redirect_stdout(io.StringIO()):
            self.setup = load('agent_setup_rtk', ROOT / 'bin/agent_setup.py')

    def hooks(self):
        return json.loads(self.settings.read_text()).get('hooks', {}).get('PreToolUse', [])

    def test_guard_install_and_removal_keep_the_rtk_hook(self):
        command = self.home / '.local/bin/agentic-guard'
        self.assertEqual(self.setup.apply_guard(self.home, command, stamp='a')['action'], 'added')
        self.assertIn(RTK_ENTRY, self.hooks())
        matchers = sorted(entry['matcher'] for entry in self.hooks())
        self.assertEqual(matchers, ['Bash', self.setup.GUARD_MATCHER])  # no overlap: Bash vs Read
        self.assertEqual(self.setup.apply_guard(self.home, command, remove=True, stamp='b')['action'], 'removed')
        self.assertEqual(self.hooks(), [RTK_ENTRY])

    def test_guard_lets_rtk_commands_through(self):
        work = Path(self.tmp.name)
        (work / 'big.log').write_text('x' * 200_000)
        (work / 'doc.pdf').write_bytes(b'%PDF-1.4\n')
        for command in ('rtk read big.log', 'rtk pytest', 'rtk git diff', 'agentic-run -- pytest'):
            event = {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash', 'tool_input': {'command': command}}
            self.assertEqual(guard(event, work), 0, command)
        # Its own job is unchanged: a whole-PDF Read is still stopped with the hint.
        read = {'hook_event_name': 'PreToolUse', 'tool_name': 'Read', 'tool_input': {'file_path': 'doc.pdf'}}
        self.assertEqual(guard(read, work), 2)


if __name__ == '__main__':
    unittest.main()

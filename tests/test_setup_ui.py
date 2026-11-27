import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / 'bin' / 'setup_ui.py'


class SetupUiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()

    def run_ui(self, *args, data):
        env = {**os.environ, 'HOME': str(self.home), 'NO_COLOR': '1'}
        result = subprocess.run([sys.executable, str(UI), *args], input=json.dumps(data, indent=2),
                                capture_output=True, text=True, env=env, check=True)
        return result.stdout

    def rules_plan(self, applied):
        return {'applied': applied, 'files': [
            {'file': str(self.home / '.claude/CLAUDE.md'), 'harnesses': ['claude'], 'action': 'append',
             **({'backup': str(self.home / '.claude/CLAUDE.md.bak')} if applied else {})},
            {'file': str(self.home / '.codex/AGENTS.md'), 'harnesses': ['codex'], 'action': 'preview-append'},
        ]}

    def test_rules_preview_is_plain_language_with_home_shortened(self):
        out = self.run_ui('rules', data=self.rules_plan(False))
        self.assertIn('~/.claude/CLAUDE.md  (Claude Code)', out)
        self.assertIn('will add the note', out)
        self.assertIn('shared file, left alone unless you agree below', out)
        self.assertNotIn(str(self.home), out)
        self.assertNotIn('{', out)

    def test_rules_applied_reports_backup_and_skipped_shared_file(self):
        out = self.run_ui('rules', data=self.rules_plan(True))
        self.assertIn('note added (backup: ~/.claude/CLAUDE.md.bak)', out)
        self.assertIn('shared file, left alone\n', out)

    def test_rules_count_separates_direct_and_shared(self):
        self.assertEqual(self.run_ui('rules-count', 'direct', data=self.rules_plan(False)).strip(), '1')
        self.assertEqual(self.run_ui('rules-count', 'linked', data=self.rules_plan(False)).strip(), '1')

    def test_install_summary_replaces_json(self):
        out = self.run_ui('installed', data={
            'installed': str(self.home / '.local/bin/agentic-media'), 'skills_dir': str(self.home / '.agents/skills'),
            'skills': ['a', 'b'], 'ocr': False})
        self.assertIn('Tools installed: commands in ~/.local/bin, 2 skills in ~/.agents/skills.', out)
        self.assertIn('OCR): not available on this Mac', out)

    def test_unknown_output_is_shown_unchanged(self):
        env = {**os.environ, 'NO_COLOR': '1'}
        result = subprocess.run([sys.executable, str(UI), 'installed'], input='plain error text\n',
                                capture_output=True, text=True, env=env, check=True)
        self.assertEqual(result.stdout, 'plain error text\n')

    def test_shared_file_shows_where_it_links(self):
        plan = self.rules_plan(False)
        plan['files'][1]['resolves_to'] = str(self.home / 'repo/AGENTS.md')
        self.assertIn('links to ~/repo/AGENTS.md', self.run_ui('rules', data=plan))


class InteractiveInstallTests(unittest.TestCase):
    def test_no_terminal_means_stop_not_yes(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            (home / '.claude').mkdir()
            env = {**os.environ, 'HOME': str(home), 'NO_COLOR': '1'}
            result = subprocess.run(['bash', str(ROOT / 'install.sh'), '--interactive'], env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                    start_new_session=True, timeout=60)  # new session: no controlling terminal
            self.assertEqual(result.returncode, 1)
            self.assertIn('needs a Terminal window', result.stderr)
            self.assertFalse((home / '.local').exists())
            self.assertEqual(list((home / '.claude').iterdir()), [])


# Each stub notes whether the install lock is held by someone else while it runs ("locked") by trying
# to take it on a fresh handle; the runtime stub also goes through the real install_lock, like the
# real installer, to prove it does not wait for the lock its own parent holds.
PROBE = ("import fcntl, os\ndef probe(tag):\n    fd = os.open(os.environ['HOME'] + '/.local', os.O_RDONLY)\n"
         "    try:\n        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); state = 'free'\n"
         "    except BlockingIOError:\n        state = 'locked'\n    os.close(fd)\n"
         "    open(os.environ['HOME'] + '/locks.log', 'a').write(tag + ' ' + state + '\\n')\n")
STUBS = {
    'install_runtime.py': PROBE + "import json, sys, install_lock\ndef main():\n    if '--check' not in sys.argv:\n"
                          "        probe('runtime')\n"
                          "        print(json.dumps({'installed': os.environ['HOME'] + '/.local/bin/agentic-media',"
                          " 'skills_dir': os.environ['HOME'] + '/.agents/skills', 'skills': [], 'ocr': False}))\n"
                          "install_lock.run_locked(main, sys.argv[1:])\n",
    'install_llm.py': "import sys\nif '--check' not in sys.argv:\n    sys.exit('stub: dependency sync failed')\n",
    'agent_setup.py': PROBE + "import json, sys\nopen(os.environ['HOME'] + '/calls.log', 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                      "if 'links-plan' in sys.argv:\n    h = os.environ['HOME']\n"
                      "    print(json.dumps({'source': h + '/rules', 'error': None, 'missing': [h + '/AGENTS.md'] if os.environ.get('STUB_LINKS') else [],"
                      " 'conflicts': [], 'linked': 0}))\n    sys.exit(0)\n"
                      "if 'install' in sys.argv:\n    sys.exit(0)\n"
                      "if 'guard' in sys.argv:\n    print(json.dumps({'action': 'added' if '--apply' in sys.argv else 'add',"
                      " 'file': os.environ['HOME'] + '/.claude/settings.json', 'command': 'g', 'reason': None}))\n    sys.exit(0)\n"
                      "if '--apply' in sys.argv:\n    probe('rules')\n"
                      "print(json.dumps({'applied': '--apply' in sys.argv, 'plan_id': 'p', 'files': [{'file': "
                      "os.environ['HOME'] + '/.claude/CLAUDE.md', 'harnesses': ['claude'], 'action': 'append'}]}))\n",
    'toolbox.py': PROBE + "import json, sys\nopen(os.environ['HOME'] + '/calls.log', 'a').write('toolbox ' + ' '.join(sys.argv[1:]) + '\\n')\n"
                  "if '--apply' in sys.argv:\n    probe('tools')\n"
                  "    print(json.dumps({'results': [{'argv': ['brew', 'install', 'homebrew/core/ruff'], 'exit_code': 0, 'log': 'l'}], 'exit_code': 0}))\n"
                  "else:\n    print(json.dumps({'groups': [{'profile': 'code', 'add': [{'id': 'ruff', 'purpose': 'p', 'via': 'brew'}], 'present': []}],"
                  " 'steps': [{'kind': 'brew', 'argv': ['brew', 'install', 'homebrew/core/ruff']}],"
                  " 'copyleft_skipped': [{'id': 'ffmpeg', 'formula': 'ffmpeg', 'license': 'GPL-3.0-or-later', 'purpose': 'p'}],"
                  " 'manual': [], 'missing_managers': []}))\n",
    'agentic_usage.py': "import json, os\nh = os.environ['HOME']\n"
                        "print(json.dumps({'state_dir': h + '/notes', 'retros': h + '/notes/retros/r.md'}))\n",
}


class InstallWrapperTests(unittest.TestCase):
    """install.sh itself, with the installers replaced by stubs, so no real setup runs."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root, self.home = Path(temp.name) / 'repo', Path(temp.name) / 'home'
        (self.root / 'bin').mkdir(parents=True)
        self.home.mkdir()
        (self.root / 'install.sh').write_bytes((ROOT / 'install.sh').read_bytes())
        (self.root / 'bin/setup_ui.py').write_bytes(UI.read_bytes())
        (self.root / 'bin/install_lock.py').write_bytes((ROOT / 'bin/install_lock.py').read_bytes())
        for name, body in STUBS.items():
            (self.root / 'bin' / name).write_text(body)
        # System python3 (3.9 on a new Mac), as install.sh uses; version-manager shims would
        # stop on a trust prompt under this fake home.
        self.env = {**os.environ, 'HOME': str(self.home), 'NO_COLOR': '1', 'PATH': '/usr/bin:/bin:/usr/sbin:/sbin'}

    def calls(self):
        log = self.home / 'calls.log'
        return log.read_text() if log.exists() else ''

    def run_interactive(self, *args, answers):
        return self.run_tty('--interactive', *args, answers=answers)

    def run_tty(self, *args, answers):
        import pty
        pid, fd = pty.fork()  # the child gets a real controlling terminal, so /dev/tty works
        if pid == 0:
            os.execve('/bin/bash', ['bash', str(self.root / 'install.sh'), *args], self.env)
        os.write(fd, answers.encode())
        out = b''
        while True:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
        _, status = os.waitpid(pid, 0)
        return os.waitstatus_to_exitcode(status), out.decode(errors='replace')

    def test_no_rules_is_honoured_when_every_default_is_accepted(self):
        code, out = self.run_interactive('--no-rules', answers='\n' * 8)
        self.assertEqual(code, 0, out)
        self.assertIn('Skipped: you chose --no-rules', out)
        self.assertNotIn('rules', self.calls())  # agent_setup was never asked to plan or apply rules

    def test_defaults_without_no_rules_apply_the_reviewed_plan(self):
        code, out = self.run_interactive(answers='\n' * 8)
        self.assertEqual(code, 0, out)
        self.assertIn('rules --apply --json --expect-plan p', self.calls())
        # Installing the tools and adding the note happen in one locked turn: an uninstall
        # started meanwhile can't slip in between them.
        self.assertEqual((self.home / 'locks.log').read_text(), 'runtime locked\ntools locked\nrules locked\n')
        self.assertIn('toolbox --data-dir', self.calls())
        self.assertNotIn('--copyleft', self.calls())  # the copyleft question defaults to no

    def test_default_run_shows_everything_and_asks_once(self):
        code, out = self.run_tty(answers='\n')
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count('Go ahead?'), 1)
        for part in ('Helper tools', 'ruff', 'copyleft', 'Agent instructions files', '--llm'):
            self.assertIn(part, out)
        self.assertIn('setup --apply', self.calls())
        self.assertNotIn('--copyleft', self.calls())
        self.assertIn('rules --apply --json --expect-plan p', self.calls())
        self.assertEqual((self.home / 'locks.log').read_text(), 'runtime locked\ntools locked\nrules locked\n')
        self.assertIn('Read guard for Claude Code', out)
        self.assertIn('guard --apply', self.calls())

    def test_no_guard_leaves_claude_settings_alone(self):
        code, out = self.run_tty('--no-guard', answers='\n')
        self.assertEqual(code, 0, out)
        self.assertNotIn('guard --apply', self.calls())

    def test_default_run_links_a_configured_rules_folder_before_the_note(self):
        self.env['STUB_LINKS'] = '1'
        code, out = self.run_tty(answers='\n')
        self.assertEqual(code, 0, out)
        self.assertIn('Shared rules links', out)
        self.assertIn('will link ~/AGENTS.md', out)
        calls = self.calls()
        self.assertIn('install --skip-conflicts', calls)
        self.assertLess(calls.index('install --skip-conflicts'), calls.index('rules --apply'))

    def test_default_run_also_installs_copyleft_tools_on_a(self):
        code, out = self.run_tty(answers='a\n')
        self.assertEqual(code, 0, out)
        self.assertIn('setup --apply --copyleft', self.calls())

    def test_default_run_changes_nothing_on_no(self):
        code, out = self.run_tty(answers='n\n')
        self.assertEqual(code, 0, out)
        self.assertIn('Nothing was changed', out)
        self.assertFalse((self.home / 'locks.log').exists())
        self.assertNotIn('--apply', self.calls())

    def test_yes_installs_helper_tools_without_a_terminal(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--yes'], env=self.env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('setup --apply', self.calls())
        self.assertNotIn('--copyleft', self.calls())
        self.assertIn('guard --apply', self.calls())

    def test_one_click_install_holds_the_lock_throughout(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh')], env=self.env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.home / 'locks.log').read_text(), 'runtime locked\nrules locked\n')
        self.assertNotIn('--apply --', self.calls().replace('rules --apply --json', ''))  # no Terminal: no helper tools
        self.assertIn('./install.sh --yes', result.stdout)
        self.assertNotIn('guard --apply', self.calls())  # settings change needs a yes

    def test_setup_refuses_while_another_install_or_uninstall_runs(self):
        holder = subprocess.Popen([sys.executable, '-c', "import sys, time; sys.path.insert(0, sys.argv[1]);"
                                   " import install_lock\nwith install_lock.held():\n print('held', flush=True);"
                                   " time.sleep(30)", str(self.root / 'bin')], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(holder.stdout.close)
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        self.assertEqual(holder.stdout.readline().strip(), 'held')
        result = subprocess.run(['bash', str(self.root / 'install.sh')], env=self.env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('nothing was changed', result.stderr)
        self.assertEqual(self.calls(), '')

    def test_failed_model_runtime_is_not_reported_as_all_set(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--llm', '--no-rules'], env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('except: on-device model runtime', result.stdout)
        self.assertNotIn('All set', result.stdout)


if __name__ == '__main__':
    unittest.main()

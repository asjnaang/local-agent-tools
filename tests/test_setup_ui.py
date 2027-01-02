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
        env.pop('CODEX_HOME', None)  # it says where Codex lives, also outside this test's home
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

    def test_one_line_says_which_agents_see_the_skills(self):
        data = {'installed': str(self.home / '.local/bin/agentic-media'), 'skills_dir': str(self.home / '.agents/skills')}
        self.assertIn('Skills visible to: no agent yet. Run setup again after you add one.', self.run_ui('installed', data=data))
        for folder in ('.codex', '.claude', '.cursor'):
            (self.home / folder).mkdir()
        line = '   Skills visible to: Codex, Claude Code (not confirmed for Cursor).\n'
        for command in ('preflight', 'installed'):
            self.assertIn(line, self.run_ui(command, data=data))
            # A folder of your own: setup copies the skills to where each agent looks.
            self.assertIn(line, self.run_ui(command, data={**data, 'skills_dir': str(self.home / 'mine')}))

    def test_memory_is_explained_with_the_models_it_runs(self):
        for gb, words in ((64, 'text tasks use Qwen3-14B, the UI agents Qwen3.6-35B.'),
                          (36, 'text tasks use Qwen3-8B, the UI agents Qwen3.6-35B.'),
                          (16, 'text tasks and the UI agents use Qwen3-4B.')):
            self.assertEqual(self.run_ui('memory', str(gb), data={}),
                             f'{gb} GB of memory: {words} Weights download only when you ask.\n')
        self.assertIn('8 GB of memory: too little for the on-device models (they start at 16 GB)', self.run_ui('memory', '8', data={}))
        self.assertIn('could not be read', self.run_ui('memory', '0', data={}))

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
    'llm_roster.py': "def detect_ram_gb(): return 36\n"
                     "def load_roster(): return {'models': [{'hf_id': 'test/text-model', 'disk_gb': 4}]}\n"
                     "def recommended_set(ram): return []\n"
                     "def recommend(ram, task, roster): return {'recommended': 'test/text-model'}\n",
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
                      "if '--apply' in sys.argv:\n    probe('rules')\n"
                      "print(json.dumps({'applied': '--apply' in sys.argv, 'plan_id': 'p', 'files': [{'file': "
                      "os.environ['HOME'] + '/.claude/CLAUDE.md', 'harnesses': ['claude'], 'action': 'append'}]}))\n",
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
        (self.root / 'bin/harnesses.py').write_bytes((ROOT / 'bin/harnesses.py').read_bytes())
        (self.root / 'bin/install_lock.py').write_bytes((ROOT / 'bin/install_lock.py').read_bytes())
        for name, body in STUBS.items():
            (self.root / 'bin' / name).write_text(body)
        bindir = self.home / '.local/bin'
        bindir.mkdir(parents=True)
        installed = {
            'agentic-ready': """printf '%s\n' '{"rows":[{"item":"shell PATH","status":"needs attention","detail":"Commands are not on PATH"}]}'""",
            'agentic-code': "printf '%s\\n' 'def paint(kind, text):'",
        }
        for name, body in installed.items():
            path = bindir / name
            path.write_text('#!/bin/sh\n' + body + '\n')
            path.chmod(0o755)
        # install.sh asks uv for its Python; version-manager shims would stop on a trust prompt under this fake home.
        fake = Path(temp.name) / 'fake-uv/uv'
        fake.parent.mkdir()
        fake.write_text(f'#!/bin/sh\necho "{sys.executable}"\n')
        fake.chmod(0o755)
        self.env = {**os.environ, 'HOME': str(self.home), 'NO_COLOR': '1',
                    'PATH': f'{fake.parent}:/usr/bin:/bin:/usr/sbin:/sbin'}

    def calls(self):
        log = self.home / 'calls.log'
        return log.read_text() if log.exists() else ''

    def run_interactive(self, *args, answers):
        import pty
        pid, fd = pty.fork()  # the child gets a real controlling terminal, so /dev/tty works
        if pid == 0:
            os.execve('/bin/bash', ['bash', str(self.root / 'install.sh'), '--interactive', *args], self.env)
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
        self.assertEqual((self.home / 'locks.log').read_text(), 'runtime locked\nrules locked\n')

    def test_one_click_install_holds_the_lock_throughout(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh')], env=self.env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.home / 'locks.log').read_text(), 'runtime locked\nrules locked\n')
        self.assertIn('Sample passed', result.stdout)
        self.assertIn('Commands are not on PATH', result.stdout)
        self.assertIn('Why did these tests fail?', result.stdout)

    def mac(self):
        """Report Darwin to install.sh, so its Mac-only model step shows on any test host."""
        fake = self.home / 'fake-mac'
        fake.mkdir(exist_ok=True)
        (fake / 'uname').write_text('#!/bin/sh\necho Darwin\n')
        (fake / 'uname').chmod(0o755)
        self.env['PATH'] = f"{fake}:{self.env['PATH']}"

    def test_plan_names_the_chosen_folders_and_the_models_for_this_memory(self):
        self.mac()
        self.root, self.home = self.root.resolve(), self.home.resolve()  # a Mac's temp folder is a link
        for name in ('install_runtime.py', 'install_lock.py', 'agent_setup.py', 'llm_roster.py'):
            (self.root / 'bin' / name).unlink()
        env = {**{k: v for k, v in self.env.items() if not k.startswith('AGENTIC_')}, 'HOME': str(self.home),
               'CODEX_HOME': str(self.home / '.codex')}
        (self.home / '.codex').mkdir()
        roster = (ROOT / 'bin/llm_roster.py').read_text() + '\n\ndef detect_ram_gb():\n    return 64\n'
        for path in [*(ROOT / 'bin').iterdir()]:
            if path.name not in ('llm_roster.py', 'setup_ui.py') and path.is_file():
                (self.root / 'bin' / path.name).write_bytes(path.read_bytes())
        (self.root / 'bin/llm_roster.py').write_text(roster)
        for item in ROOT.iterdir():
            if not (self.root / item.name).exists() and item.name != '.git':
                (self.root / item.name).symlink_to(item)
        out = subprocess.run(['bash', str(self.root / 'install.sh'), '--plan', '--bin-dir', str(self.home / 'tools'),
                              '--skills-dir', str(self.home / 'sk'), '--runtime', str(self.home / 'rt')],
                             env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('Commands go to ~/tools, skills to ~/sk.\n', out.stdout)
        self.assertIn('Their Python environment goes to ~/rt.\n', out.stdout)
        self.assertIn('Skills visible to: Codex.\n', out.stdout)
        self.assertIn('64 GB of memory: text tasks use Qwen3-14B, the UI agents Qwen3.6-35B. Weights download only when you ask.\n',
                      out.stdout)

    def test_public_setup_does_not_offer_or_enable_autorepair(self):
        self.mac()
        code, out = self.run_interactive('--no-rules', answers='\n' * 8)
        self.assertEqual(code, 0, out)
        self.assertNotIn('Turn on the health check?', out)
        self.assertIn('Install the model runtime (without weights)? [y/N]', out)
        self.assertIn('agentic-llm models --id test/text-model', out)
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--with-autorepair'],
                                env=self.env, capture_output=True, text=True, timeout=60)
        self.assertIn('Automatic reinstall was removed', result.stderr)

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

    def test_linux_is_not_offered_the_mac_model_runtime(self):
        fake = self.home / 'fake-linux'
        fake.mkdir()
        (fake / 'uname').write_text('#!/bin/sh\necho Linux\n')
        (fake / 'uname').chmod(0o755)
        self.env['PATH'] = f"{fake}:{self.env['PATH']}"
        code, out = self.run_interactive('--no-rules', answers='\n' * 8)
        self.assertEqual(code, 0, out)
        self.assertNotIn('Install the model runtime', out)


if __name__ == '__main__':
    unittest.main()

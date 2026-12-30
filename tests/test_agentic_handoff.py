"""The idle handoff hooks, run as the agents run them, with short times."""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'bin/agentic_handoff.py'
REPLY = 'HANDOFF: Fix "the" login\nRead PLAN.md.\nNext: run it.\nEND HANDOFF\nWhich port?'


def stamp(ago=0.0):
    return datetime.datetime.fromtimestamp(time.time() - ago, datetime.timezone.utc).isoformat().replace('+00:00', 'Z')


class Handoff(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.log = self.root / '.claude/projects/p/s-1.jsonl'
        self.log.parent.mkdir(parents=True)
        self.log.touch()

    def write(self, *rows):
        with self.log.open('a') as out:
            out.writelines(json.dumps(row) + '\n' for row in rows)

    def talk(self, tokens=150_000, ago=0.0, cache='ephemeral_1h_input_tokens', **extra):
        use = {'input_tokens': 1, 'cache_read_input_tokens': tokens, 'cache_creation_input_tokens': 9, 'cache_creation': {cache: 9}}
        self.write({'type': 'user', 'timestamp': stamp(ago), 'message': {'content': 'Fix the login'}, **extra},
                   {'type': 'assistant', 'timestamp': stamp(ago), **extra,
                    'message': {'usage': use, 'content': [{'type': 'text', 'text': 'Half done'}]}})
        with self.log.open('a') as out:
            out.write('broken line\n[]\n')

    def start(self, action, seconds=1.0, sid='s-1', env=(), args=(), **data):
        clean = {k: v for k, v in os.environ.items() if not k.startswith(('GROK_', 'CLAUDE'))}
        env = {**clean, 'CLAUDE_CODE_ENTRYPOINT': 'cli', 'AGENTIC_HANDOFF_STATE': str(self.root / 'state'), 'HOME': str(self.root),
               'AGENTIC_HANDOFF_IDLE_MINUTES': str(seconds / 60), 'AGENTIC_HANDOFF_COLD_MINUTES': '1', **dict(env)}
        run = subprocess.Popen([sys.executable, str(SCRIPT), action, *args], env=env, text=True, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        run.stdin.write(json.dumps({'session_id': sid, 'transcript_path': str(self.log), 'cwd': str(self.root / 'a b'), **data}))
        run.stdin.close()
        run.stdin = None
        return run

    def hook(self, *args, **kw):
        run = self.start(*args, **kw)
        err = run.communicate(timeout=30)[1]
        return run.returncode, err

    def command(self, sid='s-1', state='state'):
        return json.loads((self.root / state / f'handoffs/{sid}.json').read_text())['command']

    def go_cold(self, **kw):
        self.log.write_text('')
        self.talk(ago=120, **kw)

    def test_idle_session_is_asked_once_and_its_reply_saved(self):
        self.talk()
        code, err = self.hook('wait')
        self.assertEqual(code, 2)
        self.assertIn('150,010 tokens', err)
        self.assertIn('approves nothing', err)
        begun = time.time()
        self.assertEqual(self.hook('wait', seconds=60, last_assistant_message=REPLY), (0, ''))
        self.assertLess(time.time() - begun, 20)  # no second timer: the handoff itself is not new work
        note = self.root / 'state/handoffs/s-1.md'
        self.assertEqual(note.read_text(), 'Read PLAN.md.\nNext: run it.\n')
        self.assertEqual(note.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.hook('wait')[0], 2)  # later work gets a new one

    def test_the_log_may_be_written_after_the_hook_started(self):
        # Seen live: at Stop the log had no reply yet, the context read as 0 and the session was never woken.
        run = self.start('wait', seconds=3)
        time.sleep(.5)
        self.talk()
        run.communicate(timeout=30)
        self.assertEqual(run.returncode, 2)

    def test_other_agents_and_headless_runs_never_wait(self):
        self.talk()
        begun = time.time()
        self.assertEqual(self.hook('wait', seconds=60, env={'GROK_WORKSPACE_ROOT': '/x'})[0], 0)
        self.assertEqual(self.hook('wait', seconds=60, transcript_path=str(self.root / '.grok/s.jsonl'))[0], 0)
        self.assertEqual(self.hook('wait', seconds=60, env={'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'})[0], 0)
        self.assertLess(time.time() - begun, 20)

    def test_not_woken_when_small_compacted_short_cached_or_asleep(self):
        self.talk()
        self.talk(tokens=50_000)
        self.talk(tokens=900_000, isSidechain=True)
        self.assertEqual(self.hook('wait')[0], 0)
        self.talk()
        self.write({'type': 'system', 'subtype': 'compact_boundary', 'timestamp': stamp()})
        self.assertEqual(self.hook('wait')[0], 0)
        self.talk(cache='ephemeral_5m_input_tokens')
        self.assertEqual(self.hook('wait')[0], 0)
        self.go_cold()
        self.assertEqual(self.hook('wait')[0], 0)

    def test_the_user_a_new_turn_or_activity_stops_the_timer(self):
        self.talk()
        for action in ('resume', 'wait'):
            timer = self.start('wait', seconds=6)
            time.sleep(1)
            other = self.start(action, seconds=1, prompt='hi')
            self.assertEqual(timer.communicate(timeout=30), ('', ''))
            self.assertEqual(timer.returncode, 0)
            other.communicate(timeout=30)
        timer = self.start('wait', seconds=8, sid='s-3')
        time.sleep(7)
        self.talk()
        timer.communicate(timeout=30)
        self.assertEqual(timer.returncode, 0)

    def test_a_message_sent_while_the_handoff_is_asked_for_does_not_lose_the_next_timer(self):
        self.talk()
        self.assertEqual(self.hook('wait')[0], 2)
        self.hook('resume', prompt='<task-notification>')
        self.assertEqual(self.hook('wait', last_assistant_message='No.')[0], 0)  # refused: not asked again
        self.assertEqual(self.hook('wait')[0], 2)
        self.hook('resume', prompt='I am back')
        self.assertEqual(self.hook('wait', last_assistant_message='Done.')[0], 2)

    def test_two_sessions_do_not_stop_each_other(self):
        self.talk()
        for run in [self.start('wait'), self.start('wait', sid='s-2')]:
            run.communicate(timeout=30)
            self.assertEqual(run.returncode, 2)

    def test_cold_message_is_held_once_per_pause_with_a_safe_command(self):
        self.talk()
        self.hook('wait')
        self.hook('wait', last_assistant_message=REPLY)
        self.go_cold()
        code, err = self.hook('resume', prompt='go on', args=('--open', 'tab {dir} {work} {file}'))
        self.assertEqual(code, 2)
        self.assertIn('\nagentic-handoff open s-1\n', err)  # short: a wrapped command cannot be copied
        self.assertEqual(self.command(), f"tab '{self.root}/a b' 'Fix the login' {self.root}/state/handoffs/s-1.md")
        self.assertEqual(self.hook('resume', prompt='go on'), (0, ''))
        self.go_cold()
        self.assertEqual(self.hook('resume', prompt='go on')[0], 2)

    def test_without_a_current_handoff_a_draft_comes_from_the_log(self):
        self.go_cold()
        code, err = self.hook('resume', prompt='go on')
        self.assertEqual(code, 2)
        self.assertIn('claude "Read "', self.command())
        text = (self.root / 'state/handoffs/s-1.draft.md').read_text()
        for part in ('1. Fix the login', 'Half done', str(self.log), 'not written by that session'):
            self.assertIn(part, text)

    def test_codex_log(self):
        self.write({'type': 'session_meta', 'timestamp': stamp(120), 'payload': {'source': 'cli'}},
                   *({'type': 'response_item', 'timestamp': stamp(120), 'payload': {'type': 'message', 'role': r, 'content': [
                       {'type': t, 'text': x}]}} for r, t, x in (('user', 'input_text', '<environment_context>'),
                                                                 ('user', 'input_text', 'Add search'), ('assistant', 'output_text', 'Added'))),
                   {'type': 'event_msg', 'timestamp': stamp(120), 'payload': {
                       'type': 'token_count', 'info': {'last_token_usage': {'input_tokens': 160_000}}}})
        code, err = self.hook('resume', prompt='go on', env={'CLAUDE_CODE_ENTRYPOINT': ''})
        self.assertEqual(code, 2)
        self.assertIn('codex "Read "', self.command())
        text = (self.root / 'state/handoffs/s-1.draft.md').read_text()
        self.assertIn('1. Add search', text)
        self.assertNotIn('environment_context', text)
        self.write({'type': 'session_meta', 'timestamp': stamp(110), 'payload': {'source': 'exec'}},
                   {'type': 'response_item', 'timestamp': stamp(110), 'payload': {'type': 'message', 'role': 'user', 'content': 'x'}})
        self.assertEqual(self.hook('resume', prompt='go on', env={'CLAUDE_CODE_ENTRYPOINT': ''})[0], 0)

    def test_messages_that_are_never_held(self):
        self.go_cold()
        for prompt in ('/compact', '/branch-loop go', '<task-notification>done', '<cross-session-message from="x">hi'):
            self.assertEqual(self.hook('resume', prompt=prompt)[0], 0)
        self.assertEqual(self.hook('resume', prompt='x', env={'CLAUDE_CODE_ENTRYPOINT': 'sdk-py'})[0], 0)
        self.go_cold(tokens=50_000)
        self.assertEqual(self.hook('resume', prompt='go on')[0], 0)
        self.talk()
        self.assertEqual(self.hook('resume', prompt='go on')[0], 0)

    def test_paths_and_pasted_html_are_ordinary_messages(self):
        self.go_cold()
        self.assertEqual(self.hook('resume', prompt='/tmp/app.py fails')[0], 2)
        self.go_cold()
        self.assertEqual(self.hook('resume', prompt='<div class="a">why?</div>')[0], 2)

    def test_a_session_with_scheduled_jobs_is_not_held(self):
        self.go_cold()
        self.assertEqual(self.hook('wait', session_crons=[{'id': 'a'}])[0], 0)
        self.assertEqual(self.hook('resume', prompt='check the deploy')[0], 0)
        self.assertEqual(self.hook('end')[0], 0)  # closed: resumed later, it has no jobs
        self.assertEqual(self.hook('resume', prompt='check the deploy')[0], 2)

    def test_leaving_the_session_stops_its_timer(self):
        self.talk()
        timer = self.start('wait', seconds=4)
        time.sleep(1)
        self.assertEqual(self.hook('end', reason='clear')[0], 0)
        timer.communicate(timeout=30)
        self.assertEqual(timer.returncode, 0)

    def test_a_draft_shows_only_what_the_user_wrote(self):
        for text, extra in (('SUMMARY', {'isCompactSummary': True}), ('[Request interrupted by user]', {}), ('<system-reminder>x', {})):
            self.write({'type': 'user', 'timestamp': stamp(120), 'message': {'content': text}, **extra})
        self.talk(ago=120)
        self.hook('resume', prompt='go on')
        text = (self.root / 'state/handoffs/s-1.draft.md').read_text()
        self.assertIn('(1 of 1 messages', text)
        self.assertIn('1. Fix the login', text)

    def test_the_default_command_works_in_a_shell_with_spaces_in_paths(self):
        self.go_cold()
        (self.root / 'a b').mkdir()
        env = {**os.environ, 'AGENTIC_HANDOFF_STATE': str(self.root / 'my state'), 'PATH': f'{self.root}:/usr/bin:/bin'}
        (self.root / 'claude').write_text('#!/bin/sh\nprintf "%s|%s" "$PWD" "$1"\n')
        (self.root / 'claude').chmod(0o755)

        def run(*args):
            return subprocess.run([sys.executable, str(SCRIPT), 'open', *args], env=env, capture_output=True, text=True)
        self.assertEqual(run().returncode, 1)  # nothing held yet
        for sid in ('s-1', 's-10', 's-2'):
            self.hook('resume', sid=sid, prompt='go on', env={'AGENTIC_HANDOFF_STATE': env['AGENTIC_HANDOFF_STATE']})
        for args, sid in ((('s-1',), 's-1'), (('s-2',), 's-2'), ((), 's-2')):  # by id, else the one held last
            self.assertEqual(run(*args).stdout, f'{self.root}/a b|Read {self.root}/my state/handoffs/{sid}.draft.md and continue that work')
        self.assertEqual(run('other').returncode, 1)
        self.assertIn('3 held sessions start with s-, use the whole id', run('s-').stderr)

    def test_bad_input_never_blocks_and_old_files_go(self):
        old = self.root / 'state/handoffs/old.md'
        old.parent.mkdir(parents=True)
        old.touch()
        os.utime(old, (1, 1))
        self.assertEqual(self.hook('resume', prompt='go on', sid='../x')[0], 1)
        for first in (str(self.root / 'none'), None):  # seen live: a new session has no log at its first message
            self.assertEqual(self.hook('resume', prompt='go on', transcript_path=first), (0, ''))
        self.assertFalse(old.exists())

    def test_setup_keeps_other_hooks_and_takes_its_own_out(self):
        sys.path.insert(0, str(ROOT / 'bin'))
        import agent_setup
        claude, codex = self.root / '.claude/settings.json', self.root / '.codex/hooks.json'
        codex.parent.mkdir()
        old = {'model': 'x', 'hooks': {'Stop': [{'hooks': [{'type': 'command', 'command': 'other'}]}]}}
        for path in (claude, codex):
            path.write_text(json.dumps(old))

        def run(**kw):
            return [p['action'] for p in agent_setup.handoff_setup(self.root, self.root / 'b in/agentic-handoff', **kw)]
        self.assertEqual(run(), ['add', 'add'])
        self.assertEqual(json.loads(claude.read_text()), old)  # a preview writes nothing
        self.assertEqual(run(apply=True, stamp='1'), ['added', 'added'])
        self.assertEqual(run(apply=True, stamp='2'), ['unchanged', 'unchanged'])
        self.assertEqual(run(apply=True, open_with='tab {file}'), ['added', 'added'])
        self.assertEqual(run(apply=True), ['unchanged', 'unchanged'])  # keeps the chosen command
        self.assertIn('tab {file}', claude.read_text())
        agent_setup.apply_guard(self.root, 'agentic-guard')  # several changes in one second, as uninstall makes
        agent_setup.apply_guard(self.root, 'agentic-guard', remove=True)
        hooks = json.loads(claude.read_text())['hooks']
        self.assertTrue(hooks['Stop'][1]['hooks'][0]['asyncRewake'])
        self.assertIn("b in/agentic-handoff' resume", hooks['UserPromptSubmit'][0]['hooks'][0]['command'])
        self.assertEqual(len(json.loads(codex.read_text())['hooks']['Stop']), 1)  # Codex cannot be woken
        self.assertEqual(run(apply=True, remove=True, stamp='3'), ['removed', 'removed'])
        self.assertEqual([json.loads(p.read_text()) for p in (claude, codex)], [old, old])

    def test_setup_uses_the_codex_folder_that_is_in_use(self):
        used, default = self.root / 'codex-two', self.root / '.codex'
        used.mkdir()
        default.mkdir(exist_ok=True)
        environment = {**os.environ, 'HOME': str(self.root), 'CODEX_HOME': str(used)}
        done = subprocess.run([sys.executable, str(ROOT / 'bin/agent_setup.py'), 'handoff', '--apply'],
                              env=environment, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('UserPromptSubmit', json.loads((used / 'hooks.json').read_text())['hooks'])
        self.assertFalse((default / 'hooks.json').exists())


if __name__ == '__main__':
    unittest.main()

"""The long-job agent: the check decides, the original stays as it was, and commands stay inside the sandbox."""
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('local_long_agent', ROOT / 'scripts/local-long-agent.py')
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)


def script(*steps):
    """A stand-in model that sends STEPS in order and keeps what it was told. A tuple is (text, finish_reason)."""
    told, left = [], list(steps)

    def chat(messages):
        told.append(messages[-1]['content'])
        step = left.pop(0)
        text, reason = step if isinstance(step, tuple) else (step if isinstance(step, str) else json.dumps(step), 'stop')
        return {'text': text, 'finish_reason': reason}
    return chat, told


@unittest.skipUnless(shutil.which('sandbox-exec'), 'needs the macOS sandbox')
class LongAgentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name).resolve() / 'job'
        self.dir.mkdir()

    def work(self, *steps, check=None, turns=20, minutes=5):
        chat, told = script(*steps)
        status, used = agent.work(self.dir, 'goal', check, minutes, turns, io.StringIO(), chat)
        return status, used, told

    def test_the_check_decides_and_its_output_goes_back(self):
        status, used, told = self.work({'action': 'done'}, {'action': 'write', 'path': 'a/b.txt', 'content': 'ok'},
                                       {'action': 'done'}, check='cat a/b.txt')
        self.assertEqual((status, used), ('passed', 3))
        self.assertIn('No such file', told[1])

    def test_without_a_check_the_result_is_unchecked(self):
        self.assertEqual(self.work({'action': 'done'})[0], 'unchecked')

    def test_commands_cannot_write_outside_reach_the_network_or_read_env_files(self):
        outside = self.dir.parent / 'outside.txt'
        (self.dir / '.env').write_text('TOKEN=1')
        for command in (f'echo x > {outside}', 'cat .env', '/usr/bin/curl -s -m 3 http://127.0.0.1:1 || /usr/bin/nc -z -G 2 1.1.1.1 443'):
            self.assertNotEqual(agent.run_command(command, self.dir)[0], 0, command)
        self.assertFalse(outside.exists())
        self.assertEqual(agent.run_command('echo x > in.txt && cat in.txt', self.dir), (0, 'x\n'))

    def test_a_write_outside_the_folder_is_refused(self):
        _, _, told = self.work({'action': 'write', 'path': '../x.txt', 'content': 'x'}, {'action': 'done'})
        self.assertIn('refused', told[1])
        self.assertFalse((self.dir.parent / 'x.txt').exists())

    def test_a_cut_off_reply_is_told_apart_from_a_malformed_one(self):
        _, _, told = self.work(('', 'length'), {'action': 'write', 'content': 'x'}, {'action': 'done'})
        self.assertIn('cut off', told[1])
        self.assertIn('all its fields', told[2])
        whole = json.dumps({'action': 'write', 'path': 'a.txt', 'content': 'a'})
        _, _, told = self.work((whole + '\n{"action":"write","path":"b.txt","content":"half', 'length'), {'action': 'done'})
        self.assertIn('written: a.txt', told[1])
        self.assertIn('cut off', told[1])

    def test_every_action_in_one_reply_is_done_in_order(self):
        write = [json.dumps({'action': 'write', 'path': f'{n}.txt', 'content': n + ' {"action": "done"}'}) for n in 'ab']
        for reply in ('\n'.join(write), '```json\n[' + ','.join(write) + ']\n```', 'First:\n' + write[0] + '\nthen\n' + write[1]):
            for name in 'ab':
                (self.dir / f'{name}.txt').unlink(missing_ok=True)
            status, used, told = self.work(reply, {'action': 'done'}, check='cat a.txt b.txt')
            self.assertEqual((status, used), ('passed', 2), reply)
            self.assertIn('b.txt', told[1])

    def test_it_stops_on_nonsense_on_time_and_on_turns(self):
        self.assertEqual(self.work(*['no json'] * 9)[0], 'stopped')
        self.assertEqual(self.work({'action': 'done'}, minutes=-1)[:2], ('out_of_time', 0))
        self.assertEqual(self.work(*[{'action': 'run', 'command': 'true'}] * 2, turns=2)[0], 'failed')

    def test_old_output_is_dropped_before_the_context_is_full(self):
        messages = [{'role': 'user', 'content': 'x' * 10_000} for _ in range(20)]
        agent.trim(messages)
        self.assertLessEqual(sum(len(m['content']) for m in messages), agent.HISTORY_LIMIT)
        self.assertEqual(len(messages[0]['content']), 10_000)  # the rules and the goal stay whole
        self.assertEqual(len(messages[-1]['content']), 10_000)

    def test_the_history_follows_the_context_the_server_has(self):
        self.assertEqual(agent.history_limit(None, 6000), agent.HISTORY_LIMIT)      # the server does not say
        self.assertEqual(agent.history_limit(65536, 16000), agent.HISTORY_LIMIT)    # 64K: as before
        small = agent.history_limit(32768, 8000)
        self.assertLess(small / 3 + 8000, 32768)
        self.assertGreater(small, 60_000)

    def test_a_turn_with_many_big_outputs_still_fits(self):
        messages = [{'role': 'system', 'content': 's' * 900}, {'role': 'user', 'content': 'g' * 3000}]
        messages += [{'role': 'user', 'content': 'y' * 60_000} for _ in range(3)]
        agent.trim(messages, 69_000)
        self.assertLessEqual(sum(len(m['content']) for m in messages), 69_000)
        self.assertEqual(len(messages[1]['content']), 3000)

    def test_changed_files_are_listed(self):
        copy = self.dir.parent / 'copy'
        for folder, files in ((self.dir, {'same': '1', 'edit': '1', 'gone': '1'}), (copy, {'same': '1', 'edit': '2', 'new': '1'})):
            folder.mkdir(exist_ok=True)
            for name, text in files.items():
                (folder / name).write_text(text)
        self.assertEqual(agent.changed(self.dir, copy), ['edit', 'new', 'gone (deleted)'])


if __name__ == '__main__':
    unittest.main()


class LongJobRefusalTests(unittest.TestCase):
    def test_a_build_without_long_settings_is_refused_with_a_reason(self):
        roster = {'models': [{'served_id': 'some/small', 'max_context': '16K', 'jobs': {'ask': {}}}]}
        with unittest.mock.patch('llm_roster.load_roster', return_value=roster):
            self.assertIn('16K', agent.refusal('some/small'))

    def test_builds_with_long_settings_and_unknown_models_may_run(self):
        for model in ('unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_XL', 'unsloth/Qwen4-35B-A3B-GGUF:UD-IQ4_XS', 'some/other-model'):
            self.assertIsNone(agent.refusal(model))

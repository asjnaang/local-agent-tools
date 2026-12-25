"""local-web-agent.py waits for a page to show controls before the model's first step (no browser, no model)."""
import importlib.util
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load():
    spec = importlib.util.spec_from_file_location('local_web_agent', ROOT / 'scripts/local-web-agent.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class WaitReadyTests(unittest.TestCase):
    def snapshots(self, mod, outputs, seconds):
        clock = iter(range(0, 10000, 2))
        with mock.patch.object(mod, 'ab', side_effect=[(0, o, '') for o in outputs]), \
                mock.patch.object(mod.time, 'monotonic', lambda: next(clock)), \
                mock.patch.object(mod.time, 'sleep', lambda s: None):
            return mod.wait_ready('s', seconds)

    def test_a_slow_workbench_is_waited_for(self):
        mod = load()
        blank = '(no interactive elements)'
        self.assertTrue(self.snapshots(mod, [blank, blank, '- button "Explorer" [ref=e1]'], 60))

    def test_a_page_that_never_shows_controls_is_reported(self):
        mod = load()
        self.assertFalse(self.snapshots(mod, ['(no interactive elements)'] * 100, 10))


if __name__ == '__main__':
    unittest.main()


class EyesRoutingTests(unittest.TestCase):
    """With --eyes, one model decides and sees only when no other model was forced: a forced text model sent to the
    vision server made it unload its vision model and load a second copy of the text model."""
    def route(self, forced, loaded='org/Eyes-4bit', down=False):
        mod = load()
        def seen(base=None):
            if down:
                raise RuntimeError('no vision model')
            return loaded
        with mock.patch.object(mod.eyes_client, 'model', seen), \
                mock.patch.object(mod.eyes_client, 'eyes_url', lambda: 'http://127.0.0.1:8091/v1'):
            return mod.eyes_routing(forced)

    def test_no_forced_model_lets_the_eyes_model_decide(self):
        self.assertEqual(self.route(None), ('http://127.0.0.1:8091/v1', 'org/Eyes-4bit'))

    def test_a_forced_text_model_stays_on_its_own_server(self):
        self.assertEqual(self.route('org/Text-4bit'), (None, 'org/Text-4bit'))

    def test_forcing_the_eyes_model_itself_uses_the_eyes_server(self):
        self.assertEqual(self.route('org/Eyes-4bit'), ('http://127.0.0.1:8091/v1', 'org/Eyes-4bit'))

    def test_a_forced_model_keeps_working_when_the_eyes_are_down(self):
        self.assertEqual(self.route('org/Text-4bit', down=True), (None, 'org/Text-4bit'))


class AppNotesTests(unittest.TestCase):
    """The model gets built-in notes only for an app the page is known to be; --hint is always passed on."""
    def test_vs_code_notes_only_on_a_vs_code_page(self):
        mod = load()
        self.assertEqual(mod.notes({'app': ''}, None), '')
        self.assertEqual(mod.notes({'status': []}, None), '')  # the page state could not be read
        self.assertEqual(mod.notes({'app': ''}, 'Tabs are at the bottom.'), '\nApp notes: Tabs are at the bottom.')
        told = mod.notes({'app': 'vscode'}, 'Tabs are at the bottom.')
        self.assertIn('This is VS Code.', told)
        self.assertTrue(told.endswith(' Tabs are at the bottom.'))
        self.assertIn("'.monaco-workbench'", mod.PAGE)


class NoteTests(unittest.TestCase):
    """Only the current page is shown, so a value read on another page must be carried along."""
    def test_a_note_stays_when_the_history_has_moved_on(self):
        mod, asked = load(), []

        def ask(port, messages):
            asked.append(messages[1]['content'])
            return {'action': 'click', 'ref': 'e9', **({'note': 'run 7 took 25 minutes'} if len(asked) == 1 else {})}
        for name, value in {'ask': ask, 'open_page': lambda *a: None, 'wait_ready': lambda *a: True, 'check': lambda *a: '',
                            'snapshot': lambda *a: ('', {}), 'page_state': lambda *a: {'status': [], 'app': ''},
                            'dialog_text': lambda *a: '', 'met': lambda *a: ('', {'status': []})}.items():
            setattr(mod, name, value)
        args = types.SimpleNamespace(session='s', url='u', cdp=None, port=1, max_steps=12, max_lines=9, hint=None, eyes=False,
                                     trust_cmd=False, trust_js=False, cmd_cwd=None, settle=0, isolated=False, deny=None)
        result = mod._run({'name': 'n', 'goal': 'g', 'expect': 'x'}, args, [])
        self.assertNotIn('run 7', asked[0])
        self.assertIn('Your notes: run 7 took 25 minutes', asked[11])
        self.assertEqual(result['notes'], ['run 7 took 25 minutes'])  # what it found is in the result as well


class PageTextTests(unittest.TestCase):
    """The model is told what the page says, not only which controls it has."""
    def test_text_that_tells_equal_controls_apart_is_shown(self):
        mod = load()
        refs = {'e1': '- heading "Pixel A" [ref=e1]', 'e2': '- button "Stop" [ref=e2]', 'e3': '- heading "Pixel B" [ref=e3]'}
        told = mod.page_text({'app': '', 'text': 'Pixel A\nRunning garden\nStop\nPixel B\nRunning weather\nStop\nRun\tApp\n7\tgarden\t'}, refs)
        self.assertIn('Pixel B\nRunning weather\nStop', told)  # in reading order: the heading says whose line it is
        self.assertIn('Run | App\n7 | garden', told)

    def test_it_is_bounded_and_left_out_where_it_does_not_help(self):
        mod = load()
        self.assertLess(len(mod.page_text({'text': 'word ' * 5000}, {})), mod.TEXT_LIMIT + 100)
        self.assertEqual(mod.page_text({'app': 'vscode', 'text': 'a'}, {}), '')
        self.assertEqual(mod.page_text({'app': '', 'text': 'Save\n'}, {'e1': '- button "Save" [ref=e1]'}), '')


class ReportTests(unittest.TestCase):
    """A tester can say an app is broken only where the scenario asks for it; elsewhere the word means nothing."""
    def run_with(self, scenario, refs=None):
        mod, told = load(), []
        self.asked = asked = []

        def ask(port, messages):
            told.append(messages[0]['content'])
            asked.append(messages[1]['content'])
            return {'action': 'blocked', 'reason': 'the report of another run opened'}
        for name, value in {'ask': ask, 'open_page': lambda *a: None, 'wait_ready': lambda *a: True, 'check': lambda *a: '',
                            'snapshot': lambda *a: ('', refs or {}), 'page_state': lambda *a: {'status': [], 'app': ''},
                            'dialog_text': lambda *a: '', 'met': lambda *a: ('', {'status': []})}.items():
            setattr(mod, name, value)
        args = types.SimpleNamespace(session='s', url='u', cdp=None, port=1, max_steps=2, max_lines=9, hint=None, eyes=False,
                                     trust_cmd=False, trust_js=False, cmd_cwd=None, settle=0, isolated=False, deny=None)
        return mod._run({'name': 'n', 'goal': 'g', 'expect': 'x', **scenario}, args, []), told[0]

    def test_a_fault_ends_the_run_with_its_reason(self):
        result, told = self.run_with({'report': True})
        self.assertEqual((result['verdict'], result['steps']), ('BLOCKED', 1))
        self.assertIn('another run', result['evidence'])
        self.assertIn('"blocked"', told)

    def test_a_fault_is_taken_only_after_the_other_tabs_were_opened_or_named(self):
        refs = {'e1': '- tab "Runs" [selected, ref=e1]', 'e2': '- tab "Devices" [ref=e2]'}
        result, _ = self.run_with({'report': True}, refs)
        self.assertEqual((result['verdict'], result['steps']), ('BLOCKED', 2))
        self.assertIn('Devices', self.asked[1].split('Status messages')[0])
        self.assertNotIn('Runs', self.asked[1].split('Status messages')[0])

    def test_without_the_request_nothing_changes(self):
        result, told = self.run_with({})
        self.assertEqual(result['verdict'], 'FAIL')
        self.assertNotIn('blocked', told)


class MenuShieldTests(unittest.TestCase):
    """A VS Code click blocked by the open-menu shield is retried once after Escape; other failures are not."""
    def run_with(self, first_err):
        mod = load()
        calls = []
        def ab(session, *args, timeout=60):
            calls.append(args)
            return (0, 'ok', '') if len(calls) > 1 else (1, '', first_err)
        with mock.patch.object(mod, 'ab', ab), mock.patch.object(mod.time, 'sleep', lambda s: None):
            code, out, err = mod.ab('s', 'click', '@e1')
            return mod.retry_past_menu_shield('s', ['click', '@e1'], code, out, err), calls

    def test_the_menu_shield_is_closed_with_escape_and_the_click_retried(self):
        (code, _, _, unblocked), calls = self.run_with('click covered by <div.context-view-block> at its click point')
        self.assertEqual((code, unblocked), (0, True))
        self.assertEqual(calls[1:], [('press', 'Escape'), ('click', '@e1')])

    def test_a_dialog_that_blocks_the_click_is_left_to_the_model(self):
        (code, _, _, unblocked), calls = self.run_with('click covered by <div.modal-dialog> at its click point')
        self.assertEqual((code, unblocked, len(calls)), (1, False, 1))

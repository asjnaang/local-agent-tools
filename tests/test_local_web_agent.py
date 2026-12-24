"""local-web-agent.py waits for a page to show controls before the model's first step (no browser, no model)."""
import importlib.util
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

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

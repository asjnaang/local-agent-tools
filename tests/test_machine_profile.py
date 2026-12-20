"""machine_profile reads Apple model readiness from `fm models`, caches it and agentic-ready shows it."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

BIN = Path(__file__).resolve().parents[1] / 'bin'
sys.path.insert(0, str(BIN))
import machine_profile as mp  # noqa: E402

READY = 'Apple Foundation Models\n  \u2713 **system** (AFM 3 Core Advanced)\n  \u2717 **pcc**    (Private Cloud Compute is not available)\n'
NOT_READY = 'Apple Foundation Models\n  \u2717 system (modelNotReady)\n'


class MachineProfileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def fake_fm(self, output):
        fm = self.dir / 'fm'
        fm.write_text(f"#!/bin/sh\ncat <<'EOF'\n{output}EOF\n")
        fm.chmod(0o755)
        return mock.patch.dict(os.environ, {'PATH': f"{self.dir}{os.pathsep}{os.environ['PATH']}"})

    def test_ready_system_and_unavailable_pcc(self):
        with self.fake_fm(READY):
            apple = mp.apple_models()
        self.assertEqual(apple['system'], {'ready': True, 'detail': 'AFM 3 Core Advanced'})
        self.assertFalse(apple['pcc']['ready'])
        ok, text = mp.apple_line({'apple_models': apple})
        self.assertTrue(ok)
        self.assertIn('AFM 3 Core Advanced', text)

    def test_model_not_ready_is_reported_not_ready(self):
        with self.fake_fm(NOT_READY):
            profile = {'apple_models': mp.apple_models()}
        self.assertFalse(mp.apple_ready(profile))
        ok, text = mp.apple_line(profile)
        self.assertFalse(ok)
        self.assertIn('modelNotReady', text)

    def test_missing_fm_is_unavailable(self):
        with mock.patch.object(mp.shutil, 'which', return_value=None):
            profile = {'apple_models': mp.apple_models()}
        self.assertFalse(mp.apple_ready(profile))
        self.assertIn('fm not found', mp.apple_line(profile)[1])

    def test_unparsed_output_is_not_ready(self):
        with self.fake_fm('something new\n'):
            profile = {'apple_models': mp.apple_models()}
        self.assertFalse(mp.apple_ready(profile))
        self.assertIn('something new', mp.apple_line(profile)[1])

    def test_cache_reused_when_fresh_and_redetected_after_os_change_or_age(self):
        path = self.dir / 'machine.json'
        with mock.patch.object(mp, 'detect', side_effect=lambda: {'checked': time.time(), 'os': mp.os_build(), 'n': 1}):
            mp.load(path=path)
        with mock.patch.object(mp, 'detect', side_effect=lambda: {'checked': time.time(), 'os': mp.os_build(), 'n': 2}):
            self.assertEqual(mp.load(path=path)['n'], 1)
            saved = json.loads(path.read_text())
            path.write_text(json.dumps({**saved, 'os': 'older build'}))
            self.assertEqual(mp.load(path=path)['n'], 2)
            path.write_text(json.dumps({**saved, 'checked': time.time() - mp.MAX_AGE - 1}))
            self.assertEqual(mp.load(path=path)['n'], 2)
            self.assertEqual(mp.load(refresh=True, path=path)['n'], 2)

    def test_agentic_ready_shows_apple_model_and_saves_profile(self):
        home = self.dir / 'home'
        home.mkdir()
        with self.fake_fm(NOT_READY):
            result = subprocess.run([sys.executable, str(BIN / 'agentic_ready.py'), '--json'],
                                    capture_output=True, text=True, timeout=60,
                                    env={**os.environ, 'HOME': str(home)})
        rows = {r['item']: r for r in json.loads(result.stdout)['rows']}
        self.assertTrue(rows['Apple model']['ok'])  # optional: never a failure
        self.assertEqual(rows['Apple model']['status'], 'unavailable')
        self.assertIn('modelNotReady', rows['Apple model']['detail'])
        saved = json.loads((home / '.local/state/agentic-tools/machine.json').read_text())
        self.assertFalse(saved['apple_models']['system']['ready'])


class VisionBackendTests(unittest.TestCase):
    """agentic-media vision --backend auto follows what this machine has."""
    def pick(self, ready_sequence, backend='auto', model=None):
        import media_local
        profiles = iter([{'apple_models': {'cli': True, 'system': {'ready': r, 'detail': 'modelNotReady'}}}
                         for r in ready_sequence])
        with mock.patch.object(mp, 'load', side_effect=lambda refresh=False: next(profiles)) as load:
            return media_local.vision_backend(backend, model), load

    def test_auto_uses_apple_when_ready_without_rechecking(self):
        backend, load = self.pick([True])
        self.assertEqual(backend, 'apple')
        self.assertEqual(load.call_count, 1)

    def test_auto_rechecks_once_when_saved_profile_says_not_ready(self):
        self.assertEqual(self.pick([False, True])[0], 'apple')

    def test_auto_explains_what_is_missing(self):
        with self.assertRaises(RuntimeError) as caught:
            self.pick([False, False])
        self.assertIn('modelNotReady', str(caught.exception))
        self.assertIn('--backend lmstudio --model ID', str(caught.exception))

    def test_explicit_choices_win(self):
        self.assertEqual(self.pick([], model='worker')[0], 'lmstudio')
        self.assertEqual(self.pick([], backend='apple')[0], 'apple')


if __name__ == '__main__':
    unittest.main()

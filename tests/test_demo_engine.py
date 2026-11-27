"""make-demo-video engine: cue sheet, SRT and option handling (no browser needed)."""
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / 'skills/make-demo-video/scripts/demo-engine.cjs'
NODE = shutil.which('node')


def node(script, env=None):
    return subprocess.run([NODE, '-e', script], capture_output=True, text=True, timeout=30,
                          env={**os.environ, **(env or {})})


@unittest.skipUnless(NODE, 'node not installed')
class DemoEngineTests(unittest.TestCase):
    def js(self, expr):
        r = node(f'const e = require({json.dumps(str(ENGINE))}); console.log(JSON.stringify({expr}))')
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_srt_cues_run_until_the_next_cue_and_the_end(self):
        srt = self.js("e.toSrt([{at: 0, text: 'Intro'}, {at: 65.25, text: 'Tables'}], 3700)")
        self.assertEqual(srt, '1\n00:00:00,000 --> 00:01:05,200\nIntro\n\n'
                              '2\n00:01:05,250 --> 01:01:39,950\nTables\n')

    def test_cue_sheet_clock_adds_hours_only_when_needed(self):
        self.assertEqual(self.js('[e.clock(59.9), e.clock(61), e.clock(3725)]'), ['00:59', '01:01', '01:02:05'])

    def test_options_read_environment(self):
        o = self.js("e.options({APP_URL: 'http://x/', SPEED: '0.1', DRY: '1', VIEWPORT: '1280x720', RECORD: 'r'})")
        self.assertEqual((o['appUrl'], o['speed'], o['dry'], o['width'], o['height'], o['out']),
                         ('http://x', 0.1, True, 1280, 720, 'r'))

    def test_options_reject_missing_url_and_bad_viewport(self):
        for env in ('{}', "{APP_URL: 'http://x', VIEWPORT: 'big'}"):
            r = node(f'require({json.dumps(str(ENGINE))}).options({env})')
            self.assertNotEqual(r.returncode, 0)

    def test_unreachable_app_fails_before_launching_a_browser(self):
        tour = ROOT / 'skills/make-demo-video/examples/datasette/home-tour.cjs'
        r = subprocess.run([NODE, str(ENGINE), str(tour)], capture_output=True, text=True, timeout=30,
                           env={**os.environ, 'APP_URL': 'http://127.0.0.1:9', 'CHROME_PATH': '/nonexistent'})
        self.assertEqual(r.returncode, 2)
        self.assertIn('app not reachable', r.stderr)


if __name__ == '__main__':
    unittest.main()

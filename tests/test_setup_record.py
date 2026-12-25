"""The written reference setup must name what the code really runs, or going back to it would build something else."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / 'docs/setups/qwen3.6-optiq-4bit'
MODEL = 'mlx-community/Qwen3.6-35B-A3B-OptiQ-4bit'


class SetupRecord(unittest.TestCase):
    def setUp(self):
        self.doc = SETUP.with_name(SETUP.name + '.md').read_text()
        self.lock = dict(re.findall(r'^([\w.-]+)==([^ ;\\]+)', SETUP.with_name(SETUP.name + '.lock').read_text(), re.M))

    def test_engine_version_is_the_same_in_script_lock_and_document(self):
        script = (ROOT / 'scripts/local-sidekick.sh').read_text()
        version = re.search(r'^OPTIQ_VERSION="([^"]+)"', script, re.M)[1]
        self.assertEqual(self.lock['mlx-optiq'], version, 'the default engine changed: write a new setup record')
        self.assertIn(f'mlx-optiq {version} on mlx-lm {self.lock["mlx-lm"]}', self.doc)
        self.assertIn(f'MLX {self.lock["mlx"]}', self.doc)

    def test_default_model_is_the_recorded_one(self):
        roster = json.loads((ROOT / 'skills/local-agent-tools/references/llm-roster.json').read_text())['models']
        self.assertEqual([m['hf_id'] for m in roster if m.get('role') == 'agent'], [MODEL])
        self.assertIn(MODEL, self.doc)

    def test_reply_limits_match_the_agents(self):
        web = (ROOT / 'scripts/local-web-agent.py').read_text()
        desktop = (ROOT / 'scripts/local-ui-agent.py').read_text()
        self.assertIn('max_tokens=200, timeout=180', web)
        self.assertIn('max_tokens=120, timeout=300', desktop)
        self.assertRegex(self.doc, r'local-web-agent.py`\) \| 0 \| 200 tokens')
        self.assertRegex(self.doc, r'local-ui-agent.py`\) \| 0 \| 120 tokens')


if __name__ == '__main__':
    unittest.main()

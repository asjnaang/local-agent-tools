"""`agentic-llm eyes start` when the text server already reads images."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bin'))
import llm_eyes  # noqa: E402


class SharedServerTests(unittest.TestCase):
    def start(self, shared, env=None, **kwargs):
        clean = {k: v for k, v in os.environ.items() if k != 'AGENTIC_EYES_PORT'}
        with patch.object(llm_eyes, 'status', return_value={'running': False}), \
                patch.object(llm_eyes, '_text_server_model', return_value=shared), \
                patch.object(llm_eyes, '_loaded', return_value=False), \
                patch.dict(os.environ, {**clean, **(env or {})}, clear=True):
            return llm_eyes.start(**kwargs)

    def test_nothing_starts_when_the_text_server_reads_images(self):
        result = self.start('qwen4')
        self.assertEqual((result['running'], result['started'], result['model']), (True, False, 'qwen4'))

    def test_a_named_model_or_port_or_a_text_only_server_still_goes_to_its_own_server(self):
        for shared, env, kwargs in (('qwen4', None, {'model': 'holo'}), ('qwen4', None, {'port': 9000}),
                                    ('qwen4', {'AGENTIC_EYES_PORT': '9000'}, {}), (None, None, {})):
            with self.assertRaisesRegex(RuntimeError, 'already in use'):  # reached the normal start path
                self.start(shared, env, **kwargs)


if __name__ == '__main__':
    unittest.main()

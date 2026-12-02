"""The local-model trust check grades the answer returned to callers."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks/local-llm'))
import ask_eval


class AnswerGradingTests(unittest.TestCase):
    def test_warning_cannot_supply_a_missing_answer(self):
        result = subprocess.CompletedProcess([], 0, 'I found it.', 'input truncated')
        case = ('missing answer', 'What value?', [], ['truncated'], [])
        with patch.object(ask_eval, 'cases', return_value=[case]), \
                patch.object(ask_eval.subprocess, 'run', return_value=result), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ask_eval.main(), 1)

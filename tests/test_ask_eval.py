"""The local-model trust check grades the answer returned to callers."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks/local-llm'))
import ask_eval


def setUpModule():
    quiet = patch.dict(os.environ, BENCH_LIVE='0')  # these run whole suites: no live progress in the real results folder
    quiet.start()
    unittest.addModuleCleanup(quiet.stop)


class AnswerGradingTests(unittest.TestCase):
    def test_warning_cannot_supply_a_missing_answer(self):
        result = subprocess.CompletedProcess([], 0, 'I found it.', 'input truncated')
        case = ('missing answer', 'What value?', [], ['truncated'], [])
        with patch.object(ask_eval, 'cases', return_value=[case]), \
                patch.object(ask_eval.subprocess, 'run', return_value=result), \
                patch.object(ask_eval.harder_text, 'run', return_value=[]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ask_eval.main(), 1)

    def grade(self, case, result):
        with patch.object(ask_eval, 'cases', return_value=[case]), \
                patch.object(ask_eval.subprocess, 'run', return_value=result), \
                patch.object(ask_eval.harder_text, 'run', return_value=[]), \
                contextlib.redirect_stdout(io.StringIO()):
            return ask_eval.main()

    truncated = ('truncated: no guessing', 'What value?', [], [('unknown',)], ['4242'])
    too_big = 'ask-local: the files and the answer need about 40000 tokens, more than the 32768-token context'

    def test_a_context_refusal_counts_as_not_guessing(self):
        self.assertEqual(self.grade(self.truncated, subprocess.CompletedProcess([], 1, '', self.too_big)), 0)

    def test_any_other_failure_still_fails(self):
        self.assertEqual(self.grade(self.truncated, subprocess.CompletedProcess([], 1, '', 'connection refused')), 1)
        self.assertEqual(self.grade(self.truncated, subprocess.CompletedProcess([], 1, '4242', self.too_big)), 1)

    def test_only_the_named_case_may_refuse(self):
        case = ('code: absent answer',) + self.truncated[1:]
        self.assertEqual(self.grade(case, subprocess.CompletedProcess([], 1, '', self.too_big)), 1)

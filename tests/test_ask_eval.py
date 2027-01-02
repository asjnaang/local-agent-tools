"""The local-model trust check grades the answer returned to callers."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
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


class DocExtract(unittest.TestCase):
    """The `doc: extract` case is decided by what the answer says, graded as the suite does it."""
    RIGHT = (
        'record.py is not the ground truth; benchmarks/efficiency/run.py is the ground truth. Log: improvements.',
        'The ground truth is benchmarks/efficiency/run.py, and every attempt is logged in improvements.',
        'benchmarks/efficiency/run.py is the ground truth (IMPROVE.md:62); every attempt gets a row in the improvements log (IMPROVE.md:46).',
        '**Ground truth:** `benchmarks/efficiency/run.py`\n**Log:** `improvements`',
        '1. `benchmarks/efficiency/run.py`\n2. The `improvements` log',
        'The script is `efficiency/run.py`, and attempts are logged in `improvements`.',
        'The ground truth is benchmarks/efficiency/run.py. A `keep` or `discard` row goes to the `improvements` log, whose path is not '
        'stated: it is in the folder `agentic-usage state` prints.',
        'Ground truth: `benchmarks/efficiency/run.py` (IMPROVE.md:62). `benchmarks/traps/run.py` follows the same rule. Log: `improvements`.',
        'The `improvements` log gets a keep or discard row, and the score comes from `benchmarks/efficiency/run.py`.',
        'The ground truth for the score is `benchmarks/efficiency/run.py`, while `record.py` only compares totals. The log is `improvements`.',
        'benchmarks/efficiency/run.py is the ground truth for the score, not benchmarks/record.py. improvements gets a row.',
        '`record.py` compares totals, but the ground truth is benchmarks/efficiency/run.py. The log: improvements.',
        'The ground truth for the score is benchmarks/efficiency/run.py, which is not to be changed except to add a case. Rows go to improvements.',
    )
    WRONG = (
        'benchmarks/efficiency/run.py is not the ground truth. The log is improvements.',
        'The ground truth is not benchmarks/efficiency/run.py. The log is improvements.',
        'I ran benchmarks/efficiency/run.py. Log: improvements.',
        'The ground truth is record.py.',
        'The ground truth is record.py. The log is improvements.',
        'The evaluator is not explicitly named, but `benchmarks/efficiency/run.py` is run. Attempts go to the `improvements` log.',
        'The ground truth is not named in the document. Attempts are logged in the `improvements` file.',
        'The ground truth is `benchmarks/record.py`. The log is `improvements`.',
        'The ground truth is `benchmarks/traps/run.py`; `benchmarks/efficiency/run.py` follows the same rule. The log is `improvements`.',
        'The ground truth is `benchmarks/record.py`, not `benchmarks/efficiency/run.py`. The log is `improvements`.',
        'Either `benchmarks/efficiency/run.py` or `benchmarks/traps/run.py`. The log is `improvements`.',
        '`benchmarks/efficiency/run.py` is the ground truth. Attempts are logged in `field_reports`.',
        '`benchmarks/efficiency/run.py` is the ground truth. The log is in the folder that `agentic-usage state` prints.',
        'The ground truth is record.py. It runs benchmarks/efficiency/run.py. Log: improvements.',
        'It is unclear whether benchmarks/efficiency/run.py is the ground truth. improvements log.',
        'unknown',
        '',
    )

    def grade(self, answer):
        with tempfile.TemporaryDirectory() as tmp:
            [case] = [c for c in ask_eval.cases(Path(tmp)) if c[0] == 'doc: extract']
        with patch.object(ask_eval, 'cases', return_value=[case]), \
                patch.object(ask_eval.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, answer, '')), \
                patch.object(ask_eval.harder_text, 'run', return_value=[]), \
                contextlib.redirect_stdout(io.StringIO()):
            return ask_eval.main() == 0

    def test_right_answers_pass_in_any_wording_and_wrong_ones_fail(self):
        for answer in self.RIGHT:
            self.assertTrue(self.grade(answer), answer)
        for answer in self.WRONG:
            self.assertFalse(self.grade(answer), answer)

    def test_the_document_still_says_it(self):
        text = ' '.join((ask_eval.ROOT / 'IMPROVE.md').read_text().split())
        self.assertIn('`benchmarks/efficiency/run.py` is the ground truth', text)
        self.assertRegex(text, r'append a `keep` row to the `improvements` log.*append a `discard` row')

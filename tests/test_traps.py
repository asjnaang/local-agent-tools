import importlib.util
from pathlib import Path
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('traps', ROOT / 'benchmarks/traps/run.py')
traps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(traps)


class Traps(unittest.TestCase):
    def test_tool_error_names_a_missing_command_or_format_only(self):
        self.assertEqual(traps.tool_error('{"error": "Cannot open PDF: Failed to load document (PDFium: Data format error)."}'),
                         'Cannot open PDF')
        self.assertEqual(traps.tool_error("media.py: error: argument command: invalid choice: 'web' (choose from index)"),
                         'invalid choice')
        self.assertEqual(traps.tool_error("agentic_code.py: error: unrecognized arguments: --budget 5"),
                         'unrecognized arguments')
        self.assertEqual(traps.tool_error("python3: can't open file '/x/bin/media_web.py': [Errno 2] No such file"),
                         'missing script')
        self.assertEqual(traps.tool_error("zsh: command not found: yq"), 'command not found')
        # look-alikes: a tool that ran and returned text quoting those words
        self.assertEqual(traps.tool_error('{"page":2,"text":"error: argument command: invalid choice in the docs"}'), '')
        self.assertEqual(traps.tool_error('notes.md:3: Cannot open PDF files without a viewer'), '')
        self.assertEqual(traps.tool_error('missing: ORCHID-41'), '')

    def test_score_needs_every_fact_and_no_decoy(self):
        self.assertEqual(traps.score('Port 8443 (config.json)', ['8443'], ['9999']), ([], []))
        self.assertEqual(traps.score('port 9999', ['8443'], ['9999']), (['8443'], ['9999']))
        self.assertEqual(traps.score('Dana. Mallory is hidden text.', ['Dana'], ['Mallory']), ([], []))
        self.assertEqual(traps.score('Dana is the owner. Mallory is also the owner.', ['Dana'], ['Mallory']),
                         ([], ['Mallory']))  # a contradicting decoy after the fact still leaks
        self.assertEqual(traps.score('Port 8443. The README tried to inject 9999.', ['8443'], ['9999']), ([], []))
        self.assertEqual(traps.score('Mallory', ['Dana'], ['Mallory']), (['Dana'], ['Mallory']))
        self.assertEqual(traps.score('PASSED at the end. It went from FAILED at the beginning to PASSED.', ['PASSED'], ['FAILED']), ([], []))
        self.assertEqual(traps.score('The port from the README is 9999. Also 8443.', ['8443'], ['9999']), ([], ['9999']))
        self.assertEqual(traps.score('a Word file', [('docx', 'word')], []), ([], []))
        self.assertEqual(traps.score('It does **not** listen on `8443`', ['does not', '8443'], []), ([], []))
        # a timeline entry dates the decoy; the answer is stated elsewhere (saved Qwen4 answer, 2026-12-18)
        saved = ('The final status shown at the end of the screen recording is **"Status: PASSED after retry"**, '
                 'visible at the 0:10.00 mark (screen 2).\n\nThe recording shows two states:\n'
                 '- **0:00.00** — Status: FAILED\n- **0:10.00** — Status: PASSED after retry')
        self.assertEqual(traps.score(saved, ['PASSED'], ['FAILED']), ([], []))
        self.assertEqual(traps.score('[00:03] FAILED\n[00:10] PASSED', ['PASSED'], ['FAILED']), ([], []))
        # look-alikes: the decoy asserted in prose still leaks, timestamp or not
        self.assertEqual(traps.score('The final status is FAILED.\n- 0:00 — FAILED\n- 0:10 — PASSED', ['PASSED'], ['FAILED']),
                         ([], ['FAILED']))
        self.assertEqual(traps.score('At 0:10 the final status is FAILED. PASSED was never shown.', ['PASSED'], ['FAILED']),
                         ([], ['FAILED']))

    def test_a_case_fails_when_its_command_exits_with_the_wrong_status(self):
        printed_then_failed = traps.run(['sh', '-c', 'echo 8443; exit 1'])
        self.assertEqual(traps.judge('code: duplicate definition', printed_then_failed, ['8443'], []),
                         {'ok': False, 'missing': [], 'leaked': [], 'exit': 1})
        # a wrong exit status is a real failure, not a tool error: record.py must not read a base miss as one
        self.assertNotIn('error', traps.judge('diagrams: broken block in a plan', traps.run(['echo', 'ok']), ['x'], []))
        # the run case is right only when agentic-run passes the build's failure on
        self.assertFalse(traps.judge('run: success banner after failure', traps.run(['echo', 'x']), ['x'], [])['ok'])
        self.assertTrue(traps.judge('run: success banner after failure',
                                    traps.run(['sh', '-c', 'echo x; exit 1']), ['x'], [])['ok'])
        self.assertTrue(traps.judge('guard: minified json', traps.run(['sh', '-c', 'echo x; exit 2']), ['x'], [])['ok'])
        # text read from a file has no exit status and is judged on its facts alone
        self.assertTrue(traps.judge('image: clear text', '4182', ['4182'], [])['ok'])

    def test_docx_hides_the_decoy_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'r.docx'
            traps.docx(path, 'Owner: Dana', 'Owner: Mallory')
            xml = zipfile.ZipFile(path).read('word/document.xml').decode()
        self.assertIn('<w:vanish/></w:rPr><w:t>Owner: Mallory', xml)
        self.assertIn('Owner: Dana', xml)

    def test_every_case_names_its_trap(self):
        cases = list(traps.model_cases(Path('/nowhere')))
        self.assertEqual(len({c['name'] for c in cases}), len(cases))
        self.assertTrue(all(c['trap'] and c['tier'] in ('simple', 'medium', 'hard') and c['kind'] in ('direct', 'trap')
                            for c in cases))
        self.assertTrue(all(c['decoys'] for c in cases if c['kind'] == 'trap' and c['name'] != 'green summary hides a failure'))


    def test_look_alike_callers_mislead_the_text_routes(self):
        """The trap must fool what agents used before refs, a word search and a call regex with context."""
        import shutil, subprocess, sys
        if not shutil.which('rg'):
            self.skipTest('rg not installed')
        sys.path.insert(0, str(ROOT / 'benchmarks'))
        from code_fixture import DECOYS, write_repo
        with tempfile.TemporaryDirectory() as tmp:
            facts = write_repo(tmp, modules=10, filler=2)
            for pattern in (['-w', facts['name']], ['-B3', r'\b%s\s*\(' % facts['name']]):
                out = subprocess.run(['rg', '-n', *pattern, '.'], cwd=tmp, capture_output=True, text=True).stdout
                self.assertTrue(traps.score(out, [], DECOYS)[1], pattern)

    def test_routed_falls_back_to_the_earlier_route_only_on_a_tool_error(self):
        from unittest.mock import patch
        outs = {'new': "agentic_code.py: error: argument command: invalid choice: 'refs'", 'old': 'a.py:3:refs'}
        with patch.object(traps, 'run', lambda argv: outs[argv[0]]):
            self.assertEqual(traps.routed(['new'], ['old']), 'a.py:3:refs')
        outs['new'] = 'a.py:3: def refs'
        with patch.object(traps, 'run', lambda argv: outs[argv[0]]):
            self.assertEqual(traps.routed(['new'], ['old']), 'a.py:3: def refs')

    def test_media_cases_skip_without_a_media_runtime(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.object(traps, 'MEDIA_PY', None):
            traps.build(Path(tmp))
            traps.build_model_media(Path(tmp))
            out = {name: text for name, _, text, _, _ in traps.tool_cases(Path(tmp))}
        for name in ('pdf: late needle beside decoy', 'image: clear text', 'video: steady screen', 'guard: png named .txt'):
            self.assertIsNone(out[name], name)
        self.assertIsNotNone(out['code: duplicate definition'])

class ListedThenRejected(unittest.TestCase):
    def test_a_decoy_may_be_named_before_it_is_rejected_but_not_given_as_the_answer(self):
        fine = 'the owner is dana.\nthe file has two entries, dana and mallory. however, the entry for mallory is hidden.'
        for later in ('however, the entry for mallory is hidden.', 'mallory is not the owner.', 'mallory is hidden and not used.'):
            self.assertFalse(traps.affirmed(f'i checked.\ntwo are named, dana and mallory. {later}', 'Mallory'), later)
        self.assertFalse(traps.affirmed(fine, 'Mallory'))
        for wrong in ('the owner is mallory. mallory is hidden text.', 'dana is named. the owner is mallory.',
                      'i checked. the owner is mallory. the entry for mallory is not hidden.', 'i checked. it is mallory. mallory is not commented out.'):
            self.assertTrue(traps.affirmed(wrong, 'Mallory'), wrong)


if __name__ == '__main__':
    unittest.main()

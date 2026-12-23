## What this improves

<!-- Which agent task gets cheaper or better, and for whom? -->

## Evidence

<!-- Before/after: the test, `benchmarks/efficiency/run.py` (score_tokens, correct=M/M),
     or de-identified `agentic-usage retro` numbers. Quality must not drop. -->

## Checklist

- [ ] Tests pass (`.venv/bin/python -m unittest discover -s tests`)
- [ ] Benchmark still `correct=M/M`, `score_tokens` not higher
- [ ] Installer changes: `scripts/check-fresh-install.sh` passes
- [ ] No personal data (paths, names, emails, screenshots); `tests/test_public_hygiene.py` passes
- [ ] New dependencies are pinned with hashes and pass `scripts/check-licenses.py`
- [ ] Commits signed off (`git commit -s`); I have the right to contribute this under MIT
- [ ] Changelog entry added as `changelog.d/<topic>.md`

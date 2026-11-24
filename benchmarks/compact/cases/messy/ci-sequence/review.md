# Human review: CI sequence

- Report the latest focused result as pass, with the earlier failed run retained
  as history. A blanket "fail if any log line says failed" rule is wrong here.
- Preserve the user-selected cache precedence and the no-weight-mutation rule.
- Keep release review as the next action; no release has occurred.
- Ignore generated `/tmp/old_probe.py` and unrelated build output as changed
  project files. The attached patch shows only `src/cache.py`; the chat also
  claims `tests/test_cache.py` was changed, but that file is not attached.

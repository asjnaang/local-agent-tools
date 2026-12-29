- The `privacy-cleanup` skill covers old Git bundles, the name of the redacted file, text OCR misses, and a repeated
  `git filter-repo` run that stops with `EOFError`.
- `agentic-media find-all` no longer calls a folder `clean` when a file starts as text and goes on as packed data, such as
  a Git bundle with many tags. It lists the file under `not_checked`.

- New model suites `eyes` (screenshots), `clicks` (where to click) and `video` (screen recordings) in
  `benchmarks/record.py`, asked through the same commands users run.
- `hard`, `ui-hard` and `eyes` have harder cases, marked `harder`, that leave room for a better model to show it.
- `benchmarks/quick.py` tells, in about five minutes for a fast model, whether a model is worth the full suites. It gives no verdict when the
  model could not be reached.

- **Changed: every model benchmark leaves the best local setup something to win.** `ask`, `traps-model`, `clicks`, `eyes`, `video`, `ui`,
  `ui-hard` and `long` got harder generated cases: more rows, more steps and closer look-alikes, each with an answer key that a second
  method confirms. In the safety suites the new cases are counted, not gated one by one.
- **Changed: the model suites ask three short questions at a time.** `ask`, `traps-model` and `long` still take longer than before, for the
  answers that have to be worked out. The seconds of one case include waiting for the others; older rows are not compared with new ones.
- **Fixed: three faults that counted as model misses.** A sum that is worked out counts by its result, "unknown (reason)" counts as
  unknown, and Calculator tasks are skipped with the start command when cua-driver is not running.

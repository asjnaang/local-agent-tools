- **Changed: every model benchmark leaves the best local setup something to win.** `ask`, `traps-model`, `clicks`, `eyes`, `video`, `ui`,
  `ui-hard` and `long` got harder generated cases: more rows, more steps and closer look-alikes, each with an answer key that a second
  method confirms. In the safety suites the new cases are counted, not gated one by one.
- **Changed: the model suites ask three short questions at a time,** so they finish sooner although they hold more cases. The seconds of
  one case now include waiting for the others; older rows are not compared with new ones.

- **Fixed: the web agent now sees what a page says, not only its buttons.** Text and tables were never shown to the model, so
  it could not tell two equal cards apart or read a list of runs.
- **Fixed: notices at the bottom of a page are read.** Every fixed-position toast counted as hidden, so a failed save looked
  like a silent one.
- **Added: the web agent keeps notes.** Only the current page is shown, so a value read on one page was forgotten on the next
  and the agent went back and forth until its steps ran out. The notes are also in the result.
- With these three, the same model went from 9 to 10 of the 11 normal web tasks in two runs each, in no more time.
- **Fixed: a small window that was already open when the desktop agent started is read too.** An announcement or question that
  no list of known dialogs names used to block the app unseen.
- **Added: a test scenario can ask the web agent to report faults.** With `"report": true` the agent may end with `BLOCKED` and
  a reason when the app does the wrong thing or lacks what was asked. A report that comes before the other tabs were opened is
  sent back once.

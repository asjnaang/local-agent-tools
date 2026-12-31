- **`agentic-challenge --time-limit MINUTES`** stops the review after that time and still reports what was reviewed. When the model
  server fails halfway, the findings so far are now reported too, with exit status 2. What was not reviewed is named by file and
  lines, in the report, in `--json` (`not_reviewed`, `stopped_by`) and in the packet. Progress goes to stderr, one line for each part.

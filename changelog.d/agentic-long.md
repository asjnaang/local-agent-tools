- **Added: `agentic-long` for long jobs with a local model.** Give it a project folder, a written goal and a check command.
  It works on a copy inside the macOS sandbox (no network, no writes elsewhere, no reading of keys or `.env` files), and
  ends only when your check passes or its time is up. The local-llm skill now says which command suits which job.

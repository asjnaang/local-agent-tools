- **Changed: `agentic-long` runs on a model with a 32K context.** The history it keeps now follows the context the server
  reports, so the 36 GB build of Qwen4 on Splash does long jobs too. With 64K nothing changes.

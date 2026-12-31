- **Clearer messages when something is missing or does not match.** `agentic-llm doctor --context` refuses a model folder whose
  weights are missing or only partly there, instead of saying it fits. `./install.sh` and `agentic-ready` say when the packages of the on-device model
  runtime are not the ones this version pins. `agentic-media websearch` names `AGENTIC_SEARXNG_PORT` when another app holds its port.

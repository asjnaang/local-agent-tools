- **Added: `agentic-challenge`, an adversarial review by the local model.** Give it a branch (`--range BASE..HEAD`), a plan or
  a claim. A finding is reported only when it quotes a line that is really in the work; what the model then
  refutes is listed apart, with its reason.
  For a branch it also says how many commits the base already has and which files conflict. Nothing leaves the machine.

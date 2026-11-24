#!/usr/bin/env bash
# Ask the local sidekick model a question about files without loading them into an agent's context.
#   scripts/ask-local.sh [--think] "question" FILE [FILE...]     (FILE may be - for stdin)
# Default (no-think, ~2-11 s): lookups, extraction, log triage, citations. --think (~40-60 s): answers
# that must be pieced together from different parts of the files. Trust evidence for both modes:
# benchmarks/local-llm/ask_eval.py. Lines are sent numbered, so file:line citations are real.
# Env: SIDEKICK_PORT (8080) or LOCAL_LLM_URL (loopback only unless LOCAL_LLM_ALLOW_REMOTE=1), ASK_MODEL
# (default: chosen by RAM from what the server serves), ASK_MAX_TOKENS (800; 8000 with --think),
# ASK_MAX_BYTES per file (60000).
set -euo pipefail
think=0; [ "${1:-}" = --think ] && { think=1; shift; }
[ $# -ge 2 ] || { sed -n 2,6p "$0"; exit 2; }
question=$1; shift
if [ "$think" = 1 ]; then max=${ASK_MAX_TOKENS:-8000}; else max=${ASK_MAX_TOKENS:-800}; fi
BIN="$(cd "$(dirname "$0")/../bin" && pwd)"
python3 - "$question" "$BIN" "$max" "${ASK_MAX_BYTES:-60000}" "$think" "$@" <<'PY'
import sys
question, bin_dir, max_tokens, max_bytes, think, *files = sys.argv[1:]
sys.path.insert(0, bin_dir)
import llm_client
model = llm_client.pick_model('agent', think=think == '1')
parts = []
for name in files:
    data = (sys.stdin.read() if name == '-' else open(name, errors='replace').read())
    cut = len(data) > int(max_bytes)
    numbered = '\n'.join(f'{i}| {line}' for i, line in enumerate(data[:int(max_bytes)].splitlines(), 1))
    parts.append(f'=== {name}{" (truncated)" if cut else ""} ===\n{numbered}')
# optiq selects thinking by model suffix; llama.cpp and others read chat_template_kwargs.
messages = [
    dict(role='system', content=(
        'You answer questions about the files given, for a coding agent that will act on your answer. '
        'Each file line starts with its line number and "| "; that prefix is not part of the file. '
        'Answer tersely and exactly from the files. Cite as file:line using those numbers only. '
        'A fact may be stated in different words or in different parts of a file: connect them. '
        'If the files do not contain the answer, say "unknown" and what is missing; never guess.')),
    dict(role='user', content='\n\n'.join(parts) + '\n\nQuestion: ' + question)]
try:
    reply = llm_client.chat(messages, model, max_tokens=int(max_tokens), temperature=0.2,
                            think=think == '1', timeout=900)
except ValueError as error:
    sys.exit(f'ask-local: {error}')
except OSError as error:
    sys.exit(f'ask-local: no local model server at {llm_client.base_url()} ({error}); '
             'start one (scripts/local-sidekick.sh start, LM Studio or Ollama) or set LOCAL_LLM_URL')
answer = llm_client.strip_noise(reply['text'])
if not answer:
    used = reply['usage'].get('completion_tokens', '?')
    sys.exit(f'ask-local: no answer (finish_reason={reply["finish_reason"]}, {used} tokens used); '
             'the model spent its budget thinking: raise ASK_MAX_TOKENS or drop --think')
print(answer)
PY

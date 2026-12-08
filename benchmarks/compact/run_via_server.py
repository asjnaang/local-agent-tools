"""Run both compact suites through any OpenAI-compatible server (llama.cpp, LM Studio, sidekick).

    .venv/bin/python benchmarks/compact/run_via_server.py MODEL_ID RUN_ID

Same prompt, JSON repair, parser and scorer as `agentic-llm benchmark run`, which drives mlx-lm in
process only; greedy (temperature 0), thinking off. Results go to temp/compact-runs/ (gitignored).
Run each model at least twice: run-to-run spread on the messy suite has been larger than the gap
between models."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'bin'))
import llm_client
from llm_generate import generate_json
from llm_suite import run_suite

model, run_id = sys.argv[1], sys.argv[2]

def raw(prompt, model_id, max_tokens=1024):
    return llm_client.chat([{'role': 'user', 'content': prompt}], model, max_tokens=max_tokens,
                           temperature=0, think=False, timeout=900)['text']

def gen(prompt, model_id, **kw):
    return generate_json(prompt, model_id, generate_fn=raw, **kw)

for suite in ('benchmarks/compact/cases', 'benchmarks/compact/cases/messy'):
    r = run_suite(ROOT / suite, ROOT / 'temp/compact-runs' / Path(suite).name, model, run_id, generate_fn=gen)
    print(suite, json.dumps({k: r[k] for k in r if k in ('aggregate', 'cases', 'totals', 'summary')})[:1500])

---
name: model-scout
description: Use when asked whether a newer open model could beat the local picks on this machine, to look through the Hugging Face top or trending models, or to check a named model against this machine's memory and jobs. Remembers what it already looked at, so repeat runs show only what is new or changed.
---
Enter from [local-agent-tools](../local-agent-tools/SKILL.md). The script is `agentic-scout`
(or `python3 bin/model_scout.py` in a checkout). Stdlib only; it never downloads a model and
sends nothing about the machine anywhere. Its only request is the public model list.

## The loop

1. **The machine.** `agentic-scout hardware` gives the chip, memory, GPUs, free disk, the
   formats it can run (Apple silicon: MLX, then GGUF; NVIDIA: GGUF or safetensors; CPU: GGUF)
   and, on a Mac, the MLX servers already installed with the model types each can load.
   Planning for another machine: run `hardware > machine.json` there and pass `--machine machine.json`.
2. **The list, for this platform.** `agentic-scout scan` reads the top 50 by trending score
   (`--sort downloads|likes`, `--limit N`) from the hub list that matches the machine
   (`--library auto`): the MLX list on Apple silicon, the GGUF list on a CPU-only box, every
   model on a machine with its own GPU card. `--library any` reads the whole hub (new base models
   show there days before their MLX builds). When the network refuses the host, save the list with
   your web tool (the error prints the API address) or paste the ids into a text file, one per line,
   optionally as `org/name | pipeline-tag`, and pass `--input FILE`; add `--library mlx` when the
   page was the hub's MLX filter, because a saved page names the filter once, not on each row.
   A saved API JSON is best: it carries the download size, model type and quant links that a plain
   list lacks, and without them a 35B name that loads 35 GB reads as 21 GB.
3. **Room for other models.** `--keep-gb N` keeps memory for a model that runs beside the
   candidate (for example the eyes model next to the agent model).
4. **Read the result.** Rows come in four groups:
   - *Worth a benchmark run:* a job local agents do (agent, vision, video, judge, decide),
     fits the memory budget at 4 bits with room for context, has a build this machine runs.
   - *Watch:* size or local build unknown. Read the card and its quantizations before deciding.
   - *Known:* already a roster pick, already in `temp/benchmarks`, or another build of a model
     a person already tried.
   - *Skip:* wrong job, too big, base weights, or refusal training removed (never for an agent
     that clicks, types or runs commands).
   Builds of one model share a line, led by the build to try first here: this machine's best
   format (MLX on a Mac), then the most downloaded. Size comes from the download when the repo
   holds one build, since that counts the vision tower, MTP head and lookup tables a name leaves
   out. An MLX build whose model type no installed MLX server loads waits in Watch: new families
   reach the hub weeks before stock mlx-lm loads them, and the card names the server that does.
   A repo that runs its own code when it loads (trust remote code) and a claim of distillation
   from another model are flagged: read the code, and check who made it and from what.
   A model already benchmarked here in another format is Known, with what a new format can change.
5. **Check before you recommend.** The scout reads names, tags and sizes, not quality. A new
   format or quant of a model already measured changes speed, memory and runtime faults, rarely
   which cases pass: if its highest-precision build failed the same cases as its 4-bit, another
   4-bit format will not fix them. Retest a model in a new format only for speed, memory or a
   runtime fault, and keep the engine, thinking setting and sampling the same as the pick's. For each
   row worth a run, read the card: vendor scores, licence, runtime support (llama.cpp version,
   MLX), known faults such as reasoning loops. Vendor scores are claims; only the same suites
   on this machine decide (`benchmarks/record.py`, the same suites and repeats as the current
   pick). A model of the same family as the candidate is a poor judge of it (`benchmarks/judge.py`).
6. **Record the outcome.** `agentic-scout mark ORG/NAME --verdict benchmarked|rejected|watch --note "why"`.
   A person's verdict outranks the scout's and stays until the model's repo changes.

## Not looping on the same information

The ledger (`seen.json` in the local notes folder, `AGENTIC_STATE_DIR` or
`~/local-agent-tools-notes/model-scout/`; `MODEL_SCOUT_LEDGER` or `--ledger` to move it) is
outside every checkout, so it is never committed and survives a re-clone. A model already seen
at the same revision is hidden on the next run (`--all` shows it). A changed repo comes back
marked "changed since last look" with the earlier verdict. Models listed elsewhere as tried
count too: `agentic-scout import FILE` reads org/name ids out of any text (a notes file, a
tried list) and marks them tried. `agentic-scout seen` prints the ledger.

## Limits

- Size comes from the repo's weight count, else from the name (`35B-A3B`). "Mini" or "Flash"
  names carry no size: those rows wait in Watch.
- The memory rule is a floor, not a promise: Apple GPUs get about 3/4 of memory (2/3 below
  36 GB), and long context needs more. Load the model and watch swap before calling it a fit.
- The trending list changes by the hour, and page two of the web listing can be an old cached
  copy: prefer the API, and note the date of what you read.

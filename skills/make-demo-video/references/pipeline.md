# make-demo-video pipeline

Reference for agents. The loop and tour API are in [SKILL.md](../SKILL.md); this page has every command,
what each step reads and writes, and how it fails. The example app is Datasette over synthetic data
(`examples/datasette/`). A visual version for people: [show-me-pipeline.html](show-me-pipeline.html).

## Flow

```mermaid
flowchart LR
    A[App running locally] -->|curl check| B[Selectors as text<br/>curl + rg, DOM dump]
    B --> C[tour.cjs]
    C --> D{Dry run<br/>SPEED=0.1 DRY=1}
    D -->|problems.txt not empty| C
    D -->|0 problems| E[Full take<br/>RECORD=take, background]
    E --> F[assemble.py<br/>frames → MP4]
    F -->|length off| E
    F --> G[qa_frames.py<br/>OCR per chapter + sheet]
    G -->|caption missing| C
    G -->|all pass| H[demo.mp4 + cues.txt + cues.srt]
```

## Where the cloud model is used

```mermaid
sequenceDiagram
    participant Agent as Cloud agent
    participant Engine as demo-engine (local)
    participant Chrome as Chrome headless (local)
    participant Tools as ffmpeg + agentic-media (local)
    Agent->>Engine: tour.cjs
    Engine->>Chrome: drive, overlay, screencast
    Chrome-->>Engine: frames, errors
    Engine-->>Agent: problems.txt (a few lines)
    Agent->>Tools: assemble.py, qa_frames.py
    Tools-->>Agent: JSON summary + one contact sheet
```

The agent reads short text results and one small image per check, never the frames or the video.

## Commands

| Step | Command | Writes | Fails when |
| --- | --- | --- | --- |
| App check | `curl -sf -o /dev/null $APP_URL` | nothing | the server is down |
| Dry run | `APP_URL=… SPEED=0.1 DRY=1 OUT=dry node scripts/demo-engine.cjs tour.cjs` | `dry/problems.txt`, `cues.txt`, `cues.srt` | exit 1: any problem; exit 2: app unreachable, no Chrome or no Playwright |
| Take | `APP_URL=… SPEED=1.3 RECORD=take node scripts/demo-engine.cjs tour.cjs` | the above plus `take/frames/*.jpg`, `take/frames.json` | as the dry run |
| Assemble | `python3 scripts/assemble.py take take/demo.mp4 [--fps 30] [--size 1920x1080] [--crf 20]` | `take/demo.mp4`, `take/frames.ffconcat` | exit 1: length differs from the recording by more than two frames |
| QA | `python3 scripts/qa_frames.py take/demo.mp4 take/cues.srt [--offset S] [--strip 0.14]` | `take/demo-qa/chapter-NN.jpg`, `qa.json`, `sheet.jpg` | exit 1: a chapter's caption is not in the OCR of its caption strip |

`frames.json` is `[["frames/000001.jpg", t], …, ["end", t]]` with wall-clock seconds. Each frame lasts until
the next one, because the screencast only sends a frame when the screen changes. `assemble.py` caps the encode
at the recorded span, because ffmpeg plays the concat list's repeated last entry for its full duration.

## The datasette example, measured

| Run | Length | Problems | QA |
| --- | --- | --- | --- |
| `home-tour.cjs`, `SPEED=1` | 29.5 s | 0 | 3/3 |
| `tour.cjs` dry, `SPEED=0.1` | 59 s wall | 0 | n/a |
| `tour.cjs`, `SPEED=1.3` | 10:54 (3,754 frames) | 0 | 11/11 |

Sample setup: a venv with hash-pinned `datasette==0.65.6` and `datasette-vega==0.7`, plus a `make_data.py` that
writes 400 synthetic sessions and 8,506 tool calls from a fixed seed. Serve it with
`datasette serve agent_sessions.db -m metadata.json -p 8001`.

## Diagnosing a bad take

| Symptom | Look at | Usual fix |
| --- | --- | --- |
| `point …: Timeout` | the selector in `problems.txt` | take it from the served HTML; the element may sit on another page |
| `expected …` | a result that never appeared | wait for the element that really changes; check the action that comes before it |
| A QA chapter fails, OCR shows page text | `qa.json` `ocr` field | the caption was hidden or covered: check the overlay is not behind a modal |
| Video too short | `cues.txt` times | raise `SPEED` or the dwells of thin chapters |
| Blank or stale area | the contact sheet | point at the element that holds the result before dwelling |

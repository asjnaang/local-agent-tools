---
name: image-efficient
description: Use when inspecting local screenshots, rendered PDF pages, diagrams, or visual diffs with metadata, crops, native OCR, or optional local vision.
---
Enter from [local-agentic-tools](../local-agentic-tools/SKILL.md). PDF pixels come from [pdf-efficient](../pdf-efficient/SKILL.md) `M render`. Use `~/.local/bin/agentic-media` (`M`). `M doctor` checks executables, not model readiness.

1. `M info FILE` for width/height. `M crop FILE NEW.png --box left,top,right,bottom` is a source-preserving crop (top-left origin). Crop the region of interest **before** OCR. On explorer timeline pages the phone is the right-hand pane; the left pane is logs. Confirm with `info` rather than guessing. Keep fine text readable.
2. `M text FILE --chars 3000` is cached Apple OCR (`--mode document` adds paragraphs/tables). Full text and bounds stay in the JSON artifact. Return excerpts plus the path. `--offset` continues.
3. Many images: `M sheet OUT.png A.png B.png ... --width 240` tiles them into one numbered small PNG; Read that once instead of each image.
4. Video (any length), coarse to fine, like text. Needs `ffmpeg`/`ffprobe` on PATH. `watch`, `look` and `agentic-llm eyes` run MLX on the GPU over loopback: in a sandboxed shell (Codex, Claude Code sandbox) they fail with a GPU/loopback message, so request an unsandboxed run for those commands; `frames`, `index` and `search` work anywhere.
   - Overview: `M frames VIDEO NEWDIR` keeps each distinct screen once (full resolution, with its time) plus a numbered `sheet.png`; Read only the sheet. Text-only changes count, a moving cursor, transitions and animations do not. Over `--max-frames 24` it keeps the biggest changes and says so in `warning`. A 30-minute recording takes ~35 s.
   - Fixed times, no scan (well under a second at any length): `--even 5` (first to last, evenly spaced) or `--at 2:30,5:00`.
   - Zoom in: `--start 7:00 --end 8:30` scans only that range.
   - Find a moment by words seen or said: `M index VIDEO` once (OCRs each distinct screen and transcribes any speech, on device, cached; ~40 s for 30 min of screen recording), then `M search "error timeout" --file VIDEO` returns times with `source` screen or speech, the screen image and a short excerpt, merging repeats into `also_at`. Then Read that screen or zoom around its time.
   - Ask what happened: `M watch VIDEO "question"` cuts clips where the screen changes and a local video model (48 GB+ Macs) answers per clip with times; clips with nothing relevant are dropped. Name the behaviour you are checking ("does another section close by itself?"). It finds candidates, not verdicts: confirm each with `frames --at` plus `text`, since scrolling can look like a change.
   - Screenshots: `M look BEFORE.png AFTER.png --ask "what changed besides X?"` or `M look SHOT.png --point "Save button"` (pixel x,y) after `agentic-llm eyes start`.
   - Speech uses the Mac's installed speech model (`AGENTIC_SPEECH_LOCALE=en-GB` to pick another installed one); it never downloads one, and `speech_note` says why speech was skipped. Not covered: pictures without text. OCR and speech can misread or mishear; check the screen or zoom in for critical details.
5. On-device check: `M device NEWDIR [--platform ios] [--serial S] [--install APP] [--launch ID] --motion 2` installs/launches, screenshots, diffs two captures for motion and writes `preview.png`. With `--launch` it waits (up to `--wait 20`) for that app to be on screen past any splash and warns if it crashed to the launcher; check `foreground` and `warnings`. Motion ignores status/nav bars and needs `--min-change 0.005`. Read only the preview. Do this before calling UI work done.
6. `M diff BEFORE AFTER --output NEW-DIFF.png` reports changed pixels/bounds. Unequal dimensions are reported. Pixel equality is not functional proof.
7. Semantic questions need an explicit local backend:
   - Apple: `M vision FILE 'specific question' --backend apple`. Requires available Apple Intelligence and human acceptance of fm terms. Never accept terms or switch to Private Cloud Compute for the user.
   - LM Studio: loopback `127.0.0.1`, owned model id, finite context/TTL. `M vision FILE 'q' --backend lmstudio --model agentic-media-worker`. Do not evict unrelated models, download weights, or retry an unsupported model.

Repeated UI checks use the app's Playwright/XCTest baselines. Native install/click/verify: computer-use / cua-driver, then this skill on saved PNGs. No blanket capture loop. Local OCR/vision can miss or invent; escalate a crop to frontier vision only when quality requires it and sharing is authorized.

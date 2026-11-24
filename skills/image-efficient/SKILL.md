---
name: image-efficient
description: Use when inspecting local screenshots, rendered PDF pages, diagrams, or visual diffs with metadata, crops, native OCR, or optional local vision.
---
Enter from [local-agentic-tools](../local-agentic-tools/SKILL.md). PDF pixels come from [pdf-efficient](../pdf-efficient/SKILL.md) `M render`. Use `~/.local/bin/agentic-media` (`M`). `M doctor` checks executables, not model readiness.

1. `M info FILE` for width/height. `M crop FILE NEW.png --box left,top,right,bottom` is a source-preserving crop (top-left origin). Crop the region of interest **before** OCR. On explorer timeline pages the phone is the right-hand pane; the left pane is logs. Confirm with `info` rather than guessing. Keep fine text readable.
2. `M text FILE --chars 3000` is cached Apple OCR (`--mode document` adds paragraphs/tables). Full text and bounds stay in the JSON artifact. Return excerpts plus the path. `--offset` continues.
3. Many images: `M sheet OUT.png A.png B.png ... --width 240` tiles them into one numbered small PNG; Read that once instead of each image.
4. On-device check: `M device NEWDIR [--platform ios] [--serial S] [--install APP] [--launch ID] --motion 2` installs/launches, screenshots, diffs two captures for motion and writes `preview.png`. With `--launch` it waits (up to `--wait 20`) for that app to be on screen past any splash and warns if it crashed to the launcher; check `foreground` and `warnings`. Motion ignores status/nav bars and needs `--min-change 0.005`. Read only the preview. Do this before calling UI work done.
5. `M diff BEFORE AFTER --output NEW-DIFF.png` reports changed pixels/bounds. Unequal dimensions are reported. Pixel equality is not functional proof.
6. Semantic questions need an explicit local backend:
   - Apple: `M vision FILE 'specific question' --backend apple`. Requires available Apple Intelligence and human acceptance of fm terms. Never accept terms or switch to Private Cloud Compute for the user.
   - LM Studio: loopback `127.0.0.1`, owned model id, finite context/TTL. `M vision FILE 'q' --backend lmstudio --model agentic-media-worker`. Do not evict unrelated models, download weights, or retry an unsupported model.

Repeated UI checks use the app's Playwright/XCTest baselines. Native install/click/verify: computer-use / cua-driver, then this skill on saved PNGs. No blanket capture loop. Local OCR/vision can miss or invent; escalate a crop to frontier vision only when quality requires it and sharing is authorized.

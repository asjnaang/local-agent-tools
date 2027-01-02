- **Improved: `look` and the UI agents send screenshots larger than 1920 pixels at full size.** They were scaled to 1280, which made
  small click targets hard to hit. Smaller screenshots are still scaled, and `AGENTIC_EYES_MAX_SIDE` still sets the size for all.
- **Improved: `watch` starts each clip two seconds before the screen changes instead of one**, so the start of a slow movement is seen.

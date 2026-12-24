# Media evidence

Use the sibling [PDF workflow](../../pdf-efficient/SKILL.md) or
[image workflow](../../image-efficient/SKILL.md). Index PDFs before reading
them. Rendered PDF pages are images: crop the region of interest, then OCR.
The `agentic-media` adapter owns cached extraction, native Vision OCR, bounds
and source freshness. `doctor` checks presence, not quality or model readiness.
`agentic-tools list --query pdf` (also `ocr`, `image`) indexes this adapter.

Web pages: `agentic-media web URL` (or a saved `.html`) returns the main text without navigation,
scripts or markup, 83% fewer tokens on a 171 KB docs page; `--offset N` reads on. The text is cached by
content hash and indexed, so `agentic-media search "terms" --file URL` answers one fact with the URL and
offset. A failed fetch returns the last copy marked `stale`. Needs the optional trafilatura package:
`agentic-tools install --profile web --apply`.
Web search: `agentic-media websearch "QUERY"` asks a local SearXNG and returns up to 8 results as rank,
title, URL, a 240-character snippet and the engines that found it; one page under several addresses
(http/https, www, tracking parameters, a fragment) shows once with `addresses`, and failed engines are
named in `failed_engines`. On a saved 24-result response it returns 812 tokens against 5,536 for the raw JSON.
Then `web URL` reads the one page you need. After `./install.sh --with-websearch` it starts its own SearXNG
when needed (about 3 s; it stops when idle). Otherwise it needs a SearXNG with JSON on (`search: formats:
[html, json]` in its settings.yml) at `AGENTIC_SEARXNG_URL` (default `http://127.0.0.1:8888`); a non-local
instance is refused unless `AGENTIC_SEARXNG_ALLOW_REMOTE=1`. `--time-range day|month|year`, `--language`.
Quotes: `agentic-media quote-check "QUOTE" URL [URL ...]` says whether a quote is word for word in each page
(typography, spacing and case folded), shows the closest passage when it is not, and groups pages that are copies
of one text so `independent_sources` counts them once. The steps around it: [research](research.md).
Office files: `agentic-media index|search` also read `.docx`, `.pptx`, `.xlsx` and `.epub` through MarkItDown;
a match cites its slide, sheet or section. Hidden sheets are not indexed and are named in `hidden_sheets`.
Needs the optional MarkItDown package: `agentic-tools install --profile office --apply`; without it, `.docx` and `.epub`
fall back to pandoc when installed.

Useful installed alternatives, selected only for a task gap:

```sh
mutool draw -q -F txt -o /tmp/unique-pages.txt report.pdf 2-3
pdftotext -f 2 -l 3 report.pdf /tmp/unique-text.txt
qpdf --show-npages report.pdf
magick identify screenshot.png
ffprobe -v error -show_entries format=duration,size -of json clip.mp4
pandoc report.docx -t plain -o /tmp/unique-report.txt
7z l archive.zip
```

Check output paths are new before running utilities that overwrite by default.
Preserve source bytes. OCRmyPDF needs tesseract; it writes a separate searchable
derivative. Explicitly choose languages and verify critical pages. For screen recordings use
`agentic-media frames VIDEO NEWDIR` (distinct screens plus one sheet) before raw FFmpeg. FFmpeg can sample
selected frames or audio; inspect duration first and process the smallest relevant interval.
CLI help and project checks own exact flags. These optional third-party tools
are indexed, not all installed by the profile. Use existing equivalents before
adding large dependency trees. Artifact creation follows the installed format
skill and its rendering/verification requirements.

Scripted demo videos of a local web UI (drawn cursor, captions, cue sheet, `.srt`, frame QA) are made with the
`make-demo-video` skill: read its `SKILL.md`. Needs Node, Chrome, `ffmpeg` and `agentic-media`; nothing is downloaded.

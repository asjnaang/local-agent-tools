#!/usr/bin/env python3
"""Check a demo MP4 against its cues: one frame per chapter, caption strip OCR, one contact sheet.

Usage: python3 qa_frames.py VIDEO.mp4 cues.srt [--out DIR] [--offset SECONDS] [--strip 0.14]
For each SRT cue it grabs the frame at the cue's midpoint (or OFFSET seconds after its start), OCRs the bottom STRIP of the frame with `agentic-media text`
and passes when most words of the chapter title (text before " — ") are found. Writes DIR/qa.json and
DIR/sheet.jpg (read the sheet, not the frames). Exits 1 when any chapter fails. Python 3.9 compatible.
"""
import argparse
import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

TIME = re.compile(r'(\d+):(\d+):(\d+),(\d+) --> (\d+):(\d+):(\d+),(\d+)')


def parse_srt(text):
    cues = []
    for block in re.split(r'\n\s*\n', text.strip()):
        lines = block.strip().splitlines()
        m = TIME.search(block)
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        body = ' '.join(lines[lines.index(next(x for x in lines if TIME.search(x))) + 1:])
        cues.append({'start': start, 'end': end, 'text': body})
    return cues


def words(s):
    return re.findall(r'[a-z0-9]+', s.lower())


def _seen(word, got):
    if word in got:
        return True
    return len(word) > 2 and any(difflib.SequenceMatcher(None, word, g).ratio() >= 0.75 for g in got)


def caption_found(title, ocr, need=0.75):
    """True when at least NEED of the title's words appear in the OCR text; a close spelling counts for
    words over two letters, since OCR mangles some ("tabie")."""
    want, got = words(title), set(words(ocr))
    return bool(want) and sum(_seen(w, got) for w in want) / len(want) >= need


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('video', type=Path)
    ap.add_argument('srt', type=Path)
    ap.add_argument('--out', type=Path)
    ap.add_argument('--offset', type=float, help='seconds after the cue start; default: the midpoint')
    ap.add_argument('--strip', type=float, default=0.14, help='bottom fraction of the frame holding the caption')
    a = ap.parse_args(argv)
    out = a.out or a.video.with_name(a.video.stem + '-qa')
    out.mkdir(parents=True, exist_ok=True)
    results, frames = [], []
    for i, cue in enumerate(parse_srt(a.srt.read_text()), 1):
        mid = (cue['start'] + cue['end']) / 2
        at = mid if a.offset is None else min(cue['start'] + a.offset, mid)
        frame, strip = out / ('chapter-%02d.jpg' % i), out / ('chapter-%02d-caption.png' % i)
        grab = ['ffmpeg', '-v', 'error', '-y', '-ss', '%.3f' % at, '-i', str(a.video), '-frames:v', '1']
        subprocess.run(grab + [str(frame)], check=True)
        subprocess.run(grab + ['-vf', 'crop=iw:ih*%.3f:0:ih*%.3f' % (a.strip, 1 - a.strip), str(strip)], check=True)
        ocr = json.loads(subprocess.run(['agentic-media', 'text', str(strip)], capture_output=True,
                                        text=True, check=True).stdout).get('text', '')
        title = cue['text'].split(' — ')[0]
        results.append({'chapter': i, 'at': round(at, 2), 'title': title, 'ok': caption_found(title, ocr),
                        'ocr': ' '.join(ocr.split())[:120]})
        frames.append(str(frame))
    sheet = out / 'sheet.jpg'
    if sheet.exists():  # our own output from an earlier run; agentic-media refuses to overwrite
        sheet.unlink()
    if len(frames) >= 2:  # a sheet takes 2 to 24 images
        subprocess.run(['agentic-media', 'sheet', '--width', '400', '--columns', '3', str(sheet)] + frames[:24],
                       capture_output=True, check=True)
    else:
        sheet = Path(frames[0]) if frames else sheet
    report = {'video': str(a.video), 'chapters': len(results), 'failed': [r for r in results if not r['ok']],
              'sheet': str(sheet), 'results': str(out / 'qa.json')}
    (out / 'qa.json').write_text(json.dumps(results, indent=1))
    print(json.dumps(report))
    return 1 if report['failed'] or not results else 0


if __name__ == '__main__':
    sys.exit(main())

#!/usr/bin/env python3
"""Check a screen recording from its frames, and compare a before and an after take, with no model.

  evidence.py gate VIDEO [--expect TEXT ...] [--absent TEXT ...] [--ban WORD ...] [--out DIR]
  evidence.py pair SPEC.json [--out DIR]

gate samples the video every --every seconds, groups samples into screens by thumbnail difference and OCRs one
frame per screen. It fails on black stretches, blank (single-colour) stretches, frozen stretches longer
than --freeze seconds, a screen that comes back after other screens (--max-repeats), a banned word
anywhere (placeholder text such as "test"), expected text missing or out of order, or text that must
be absent. It writes DIR/gate.json and DIR/sheet.jpg (one tile per screen) and prints a short summary.

pair reads a spec, gates both takes and writes DIR/evidence.json plus DIR/side-by-side.mp4:
  {"name": "Run picker keeps the earlier run",
   "ban": ["test", "lorem"],
   "before": {"video": "before.webm", "expect": ["Runs"], "absent": []},
   "after":  {"video": "after.webm", "expect": ["Runs", "Run 2 selected"], "absent": ["No run selected"]}}
Video paths are relative to the spec. The pass means both takes are clean and each shows its own
expected text; put the bug's text in before.expect and in after.absent to prove the fix.

OCR: `agentic-media text` when it is on PATH (Apple Vision on a Mac), else `tesseract`. Needs ffmpeg,
ffprobe and Pillow. Python 3.9 compatible. Exit 0 pass, 1 fail, 2 usage or tool error.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qa_frames import caption_found, words  # noqa: E402

BLACK = re.compile(r'black_start:([\d.]+) black_end:([\d.]+)')
FREEZE_START = re.compile(r'freeze_start: ([\d.]+)')
FREEZE_END = re.compile(r'freeze_end: ([\d.]+)')
FONTS = ['/System/Library/Fonts/Helvetica.ttc', '/System/Library/Fonts/Supplemental/Arial.ttf',
         '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf']


# ---------- pure logic (unit tested without ffmpeg) ----------

def parse_detect(log, duration=None):
    """Black and frozen stretches from one ffmpeg blackdetect+freezedetect pass."""
    black = [(float(a), float(b)) for a, b in BLACK.findall(log)]
    starts = [float(x) for x in FREEZE_START.findall(log)]
    ends = [float(x) for x in FREEZE_END.findall(log)]
    freeze = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else duration  # a freeze that runs to the end has no freeze_end
        if e is not None:
            freeze.append((s, e))
    return black, freeze


def distance(a, b, step=24):
    """Share of pixels whose grey level differs by more than STEP between two equal-size thumbnails.
    A sparse change (one new line of text on a white page) moves about 1% of a 128x72 thumbnail;
    a drawn cursor or video noise stays well under 0.4%."""
    return sum(abs(x - y) > step for x, y in zip(a, b)) / max(1, len(a))


def screens(samples, every, hold=1.0, near=0.004):
    """Group (time, hash, blank) samples into screens: consecutive samples that differ in under NEAR of their pixels.
    A screen shorter than HOLD seconds is a transition and is dropped."""
    out = []
    for t, h, blank in samples:
        if out and distance(out[-1]['hash'], h) <= near:
            out[-1]['end'] = t + every
            out[-1]['times'].append(t)
            continue
        out.append({'start': t, 'end': t + every, 'hash': h, 'blank': blank, 'times': [t]})
    return [s for s in out if s['end'] - s['start'] >= hold - 1e-6]


def repeats(scr, near=0.004):
    """Screens that come back after a different screen was shown in between."""
    found = []
    for j, s in enumerate(scr):
        for i in range(j - 1):
            if not s['blank'] and distance(scr[i]['hash'], s['hash']) <= near:
                found.append({'first': round(scr[i]['start'], 2), 'again': round(s['start'], 2)})
                break
    return found


def blank_runs(samples, every, minimum=1.0):
    """Stretches of single-colour samples at least MINIMUM seconds long."""
    runs, cur = [], None
    for t, _h, blank in samples:
        if blank:
            cur = [cur[0], t + every] if cur else [t, t + every]
            continue
        if cur and cur[1] - cur[0] >= minimum - 1e-6:
            runs.append(tuple(cur))
        cur = None
    if cur and cur[1] - cur[0] >= minimum - 1e-6:
        runs.append(tuple(cur))
    return runs


def check_text(texts, expect=(), absent=(), ban=()):
    """texts: [(start, ocr)] in time order. Expected texts must appear in order; absent texts and
    banned words (whole words, any case) must not appear anywhere."""
    problems, found, pos = [], [], 0
    for want in expect:
        hit = next((i for i in range(pos, len(texts)) if caption_found(want, texts[i][1])), None)
        if hit is None:
            earlier = any(caption_found(want, x) for _t, x in texts[:pos])
            problems.append('expected text %s %s' % (json.dumps(want), 'out of order' if earlier else 'not seen'))
            continue
        found.append({'text': want, 'at': round(texts[hit][0], 2)})
        pos = hit
    for bad in absent:
        hit = next(((t, x) for t, x in texts if caption_found(bad, x)), None)
        if hit:
            problems.append('text %s should be absent, seen at %.1fs' % (json.dumps(bad), hit[0]))
    banned = {w.lower() for w in ban}
    for t, x in texts:
        for w in sorted(banned & set(words(x))):
            problems.append('banned word %s at %.1fs' % (json.dumps(w), t))
    return problems, found


def verdict(black, blank, freeze, reps, text_problems, max_repeats=0):
    reasons = ['black %.1f-%.1fs' % r for r in black]
    reasons += ['blank %.1f-%.1fs' % r for r in blank]
    reasons += ['frozen %.1f-%.1fs' % r for r in freeze]
    if len(reps) > max_repeats:
        reasons += ['screen from %.1fs repeats at %.1fs' % (r['first'], r['again']) for r in reps]
    return reasons + list(text_problems)


# ---------- media ----------

def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def duration(video):
    out = run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(video)])
    try:
        return float(out.stdout.strip())
    except ValueError:
        raise SystemExit('cannot read video %s: %s' % (video, out.stderr.strip()[:200]))


def detect(video, freeze_s, dur):
    vf = 'blackdetect=d=0.5:pix_th=0.10,freezedetect=n=0.001:d=%g' % freeze_s
    return parse_detect(run(['ffmpeg', '-hide_banner', '-nostats', '-i', str(video), '-vf', vf, '-an',
                             '-f', 'null', '-']).stderr, dur)


def sample(video, every, folder):
    run(['ffmpeg', '-v', 'error', '-y', '-i', str(video), '-vf', 'fps=1/%g,scale=min(iw\\,1600):-2' % every,
         str(folder / 'f%05d.png')], check=True)
    return sorted(folder.glob('f*.png'))


def image_hash(path):
    """A 128x72 greyscale thumbnail (bytes) and whether the frame is a single colour."""
    from PIL import Image, ImageStat
    img = Image.open(path).convert('L')
    return img.resize((128, 72)).tobytes(), ImageStat.Stat(img).stddev[0] < 4.0


def ocr(path, cmd=None):
    """Text in an image: CMD if given, else agentic-media (Apple Vision), else tesseract."""
    if cmd:
        return run(cmd + [str(path)]).stdout
    text, tried = '', False
    if shutil.which('agentic-media'):
        tried = True
        try:
            text = json.loads(run(['agentic-media', 'text', str(path)]).stdout).get('text', '')
        except ValueError:
            text = ''
    if not text.strip() and shutil.which('tesseract'):
        tried = True
        text = run(['tesseract', str(path), '-', '--psm', '11']).stdout
    if not tried:
        raise SystemExit('no OCR: install agentic-media or tesseract')
    return text


def contact_sheet(tiles, out):
    from PIL import Image, ImageDraw
    if not tiles:
        return None
    w, cols = 320, 4
    thumbs = []
    for path, label in tiles[:24]:
        im = Image.open(path).convert('RGB')
        im = im.resize((w, max(1, int(im.height * w / im.width))))
        thumbs.append((im, label))
    h = max(t.height for t, _ in thumbs) + 18
    sheet = Image.new('RGB', (w * min(cols, len(thumbs)), h * ((len(thumbs) + cols - 1) // cols)), 'white')
    draw = ImageDraw.Draw(sheet)
    for i, (im, label) in enumerate(thumbs):
        x, y = (i % cols) * w, (i // cols) * h
        sheet.paste(im, (x, y + 18))
        draw.text((x + 4, y + 3), label, fill='black')
    sheet.save(out, quality=80)
    return str(out)


def gate(video, out, expect=(), absent=(), ban=(), every=0.5, freeze_s=8.0, max_repeats=0, hold=1.0,
         ocr_cmd=None):
    out.mkdir(parents=True, exist_ok=True)
    dur = duration(video)
    black, freeze = detect(video, freeze_s, dur)
    with tempfile.TemporaryDirectory() as tmp:
        frames = sample(video, every, Path(tmp))
        samples = [(i * every,) + image_hash(f) for i, f in enumerate(frames)]
        scr = screens(samples, every, hold)
        texts, tiles = [], []
        for n, s in enumerate(scr, 1):
            times = s['times']
            picks = sorted({times[len(times) // 2], times[len(times) // 5], times[-1 - len(times) // 5]})
            keep = out / ('screen-%02d.png' % n)
            shutil.copy(frames[int(round(times[len(times) // 2] / every))], keep)
            # up to three frames per screen, so a cursor or a toast over the text in one frame doesn't hide it
            text = '' if s['blank'] else '\n'.join(ocr(frames[int(round(t / every))], ocr_cmd) for t in picks)
            texts.append((s['start'], text))
            tiles.append((keep, '%d  %.1f-%.1fs' % (n, s['start'], s['end'])))
    reps = repeats(scr)
    blank = blank_runs(samples, every)
    problems, found = check_text(texts, expect, absent, ban)
    reasons = verdict(black, blank, freeze, reps, problems, max_repeats)
    report = {
        'video': str(video), 'seconds': round(dur, 2), 'pass': not reasons, 'reasons': reasons,
        'screens': [{'start': round(s['start'], 2), 'end': round(s['end'], 2), 'blank': s['blank'],
                     'text': ' '.join(t.split())[:160]} for s, (_t, t) in zip(scr, texts)],
        'found': found, 'repeats': reps, 'black': black, 'blank': blank, 'frozen': freeze,
        'sheet': contact_sheet(tiles, out / 'sheet.jpg'),
    }
    (out / 'gate.json').write_text(json.dumps(report, indent=1))
    return report


def side_by_side(before, after, out, dur_b, dur_a, labels=('Before', 'After')):
    font = next((f for f in FONTS if Path(f).exists()), None)
    pad = max(dur_b, dur_a)
    parts = []
    for i, (label, d) in enumerate(zip(labels, (dur_b, dur_a))):
        f = '[%d:v]scale=-2:720,setsar=1,tpad=stop_mode=clone:stop_duration=%.3f' % (i, pad - d + 0.05)
        if font:
            f += (",drawtext=fontfile='%s':text='%s':x=20:y=20:fontsize=36:fontcolor=white:"
                  'box=1:boxcolor=black@0.6:boxborderw=10' % (font, label))
        parts.append(f + '[v%d]' % i)
    graph = ';'.join(parts) + ';[v0][v1]hstack=inputs=2:shortest=1,scale=trunc(iw/2)*2:trunc(ih/2)*2[v]'
    run(['ffmpeg', '-v', 'error', '-y', '-i', str(before), '-i', str(after), '-filter_complex', graph,
         '-map', '[v]', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(out)],
        check=True)
    return str(out)


def pair(spec_path, out, ocr_cmd=None):
    spec = json.loads(spec_path.read_text())
    base, ban = spec_path.parent, spec.get('ban', [])
    takes = {}
    for side in ('before', 'after'):
        t = spec[side]
        takes[side] = gate(base / t['video'], out / side, t.get('expect', []), t.get('absent', []), ban,
                           spec.get('every', 0.5), spec.get('freeze', 8.0), spec.get('max_repeats', 0),
                           ocr_cmd=ocr_cmd)
    clip = side_by_side(base / spec['before']['video'], base / spec['after']['video'], out / 'side-by-side.mp4',
                        takes['before']['seconds'], takes['after']['seconds'])
    report = {'name': spec.get('name', ''), 'pass': takes['before']['pass'] and takes['after']['pass'],
              'before': {k: takes['before'][k] for k in ('pass', 'reasons', 'found', 'seconds')},
              'after': {k: takes['after'][k] for k in ('pass', 'reasons', 'found', 'seconds')},
              'clip': clip, 'sheets': [takes['before']['sheet'], takes['after']['sheet']]}
    (out / 'evidence.json').write_text(json.dumps(report, indent=1))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    g = sub.add_parser('gate')
    g.add_argument('video', type=Path)
    g.add_argument('--expect', action='append', default=[])
    g.add_argument('--absent', action='append', default=[])
    g.add_argument('--ban', action='append', default=[])
    g.add_argument('--every', type=float, default=0.5)
    g.add_argument('--freeze', type=float, default=8.0)
    g.add_argument('--max-repeats', type=int, default=0)
    g.add_argument('--out', type=Path)
    p = sub.add_parser('pair')
    p.add_argument('spec', type=Path)
    p.add_argument('--out', type=Path)
    for x in (g, p):
        x.add_argument('--ocr', help='OCR command that takes an image path and prints text')
    a = ap.parse_args(argv)
    for tool in ('ffmpeg', 'ffprobe'):
        if not shutil.which(tool):
            print('%s is not installed' % tool, file=sys.stderr)
            return 2
    ocr_cmd = a.ocr.split() if a.ocr else None
    if a.cmd == 'gate':
        r = gate(a.video, a.out or a.video.with_name(a.video.stem + '-gate'), a.expect, a.absent, a.ban,
                 a.every, a.freeze, a.max_repeats, ocr_cmd=ocr_cmd)
        print(json.dumps({k: r[k] for k in ('pass', 'reasons', 'seconds', 'sheet')}))
    else:
        r = pair(a.spec, a.out or a.spec.with_name('evidence'), ocr_cmd)
        print(json.dumps({k: r[k] for k in ('name', 'pass', 'clip')} | {
            'before': r['before']['reasons'], 'after': r['after']['reasons']}))
    return 0 if r['pass'] else 1


if __name__ == '__main__':
    sys.exit(main())

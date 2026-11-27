#!/usr/bin/env python3
"""Turn a demo-engine recording (frames/*.jpg + frames.json) into a constant-frame-rate H.264 MP4.

Usage: python3 assemble.py RECORD_DIR OUT.mp4 [--fps 30] [--size 1920x1080] [--crf 20]
Prints JSON with the expected and actual duration; exits 1 when they differ by more than two frames.
Uses the system ffmpeg/ffprobe. Python 3.9 compatible, standard library only.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path


def concat_list(index):
    """frames.json rows [[name, t], ..., ['end', t]] -> (ffconcat text, span seconds)."""
    if len(index) < 2 or index[-1][0] != 'end':
        raise ValueError('frames.json needs at least one frame and a closing ["end", t] row')
    lines = ['ffconcat version 1.0']
    for (name, ts), (_, nxt) in zip(index, index[1:]):
        lines += ["file '%s'" % name, 'duration %.4f' % max(0.001, nxt - ts)]
    # The demuxer wants the last file listed again; current ffmpeg plays it for its full duration,
    # so the encoder is capped at the span with -t.
    lines.append("file '%s'" % index[-2][0])
    return '\n'.join(lines) + '\n', index[-1][1] - index[0][1]


def probe_duration(path):
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(path)],
                         capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('record_dir', type=Path)
    ap.add_argument('out', type=Path)
    ap.add_argument('--fps', type=int, default=30)
    ap.add_argument('--size', default='1920x1080')
    ap.add_argument('--crf', type=int, default=20)
    a = ap.parse_args(argv)
    w, h = (int(x) for x in a.size.split('x'))
    index = json.loads((a.record_dir / 'frames.json').read_text())
    text, span = concat_list(index)
    lst = a.record_dir / 'frames.ffconcat'
    lst.write_text(text)
    vf = ('fps={f},scale={w}:{h}:force_original_aspect_ratio=decrease,'
          'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,format=yuv420p').format(f=a.fps, w=w, h=h)
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', str(lst),
                    '-vf', vf, '-t', '%.3f' % span, '-c:v', 'libx264', '-preset', 'medium', '-crf', str(a.crf),
                    '-movflags', '+faststart', str(a.out)], check=True)
    actual = probe_duration(a.out)
    ok = abs(actual - span) <= 2.0 / a.fps
    print(json.dumps({'out': str(a.out), 'frames': len(index) - 1, 'expected_s': round(span, 3),
                      'actual_s': round(actual, 3), 'ok': ok}))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())

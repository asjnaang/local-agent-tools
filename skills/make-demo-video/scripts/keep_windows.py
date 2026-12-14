#!/usr/bin/env python3
"""Cut a recorded take down to chosen windows, optionally join a second take, all with the system ffmpeg.

Windows come from --keep ("a-b,c-d" seconds in the take) and/or from a run log (--log): one window per screen
change, at log time + --offset, held --hold seconds. --once keeps only the first time each screen appears
(no repeats). Find --offset from one anchor: a screen change seen in the video (ffmpeg scene detect on the
device crop) minus the same change's log time.

  keep_windows.py take/demo.mp4 out.mp4 --keep 0-27.2 --log run.log --offset 29.9 --once \\
      --until 719 --keep 719-735 --join takeB/demo.mp4 --join-trim 3
  keep_windows.py ... --print     # print the windows only
"""
import argparse, re, subprocess, sys

LINE = re.compile(r"\[(\d+):([\d.]+)\] (?:SCREEN [^\n]*?title='([^']*)'|(GESTURE \w+))")


def log_windows(path, offset, hold, once, pattern, start, until):
    seen, prev, out = set(), None, []
    for line in open(path, encoding='utf-8', errors='replace'):
        m = LINE.match(line)
        if not m:
            continue
        name = m[3] if m[3] is not None else m[4]
        if pattern and not re.search(pattern, name):
            continue
        t = int(m[1]) * 60 + float(m[2]) + offset
        if name == prev or (once and name in seen) or t < start or (until is not None and t >= until):
            prev = name
            continue
        seen.add(name); prev = name
        out.append((t - 0.1, t + hold))
    return out


def merge(wins):
    out = []
    for a, b in sorted(wins):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr[-800:])
    return r.stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('take'); ap.add_argument('out')
    ap.add_argument('--keep', action='append', default=[], help='a-b[,c-d] seconds to keep')
    ap.add_argument('--log'); ap.add_argument('--offset', type=float, default=0.0)
    ap.add_argument('--hold', type=float, default=1.8); ap.add_argument('--once', action='store_true')
    ap.add_argument('--match', help='only log names matching this regex')
    ap.add_argument('--start', type=float, default=0.0, help='ignore log windows before this video time')
    ap.add_argument('--until', type=float, help='ignore log windows from this video time on')
    ap.add_argument('--join', help='second take appended with a crossfade')
    ap.add_argument('--join-trim', type=float, default=0.0); ap.add_argument('--fade', type=float, default=0.6)
    ap.add_argument('--fps', type=int, default=30); ap.add_argument('--crf', type=int, default=22)
    ap.add_argument('--print', action='store_true')
    a = ap.parse_args()
    wins = [tuple(map(float, w.split('-'))) for k in a.keep for w in k.split(',') if w]
    if a.log:
        wins += log_windows(a.log, a.offset, a.hold, a.once, a.match, a.start, a.until)
    wins = merge(wins)
    if not wins:
        sys.exit('no windows')
    if a.print:
        for x, y in wins:
            print(f'{x:8.2f} {y:8.2f}')
        print(f'kept {sum(y - x for x, y in wins):.1f} s in {len(wins)} windows', file=sys.stderr)
        return
    sel = '+'.join(f'between(t,{x:.2f},{y:.2f})' for x, y in wins)
    cut = f"select='{sel}',setpts=N/{a.fps}/TB"
    enc = ['-c:v', 'libx264', '-crf', str(a.crf), '-preset', 'slow', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an']
    if not a.join:
        run(['ffmpeg', '-v', 'error', '-y', '-i', a.take, '-vf', cut] + enc + [a.out])
    else:
        part = sum(y - x for x, y in wins)
        fc = (f"[0:v]{cut}[a];[1:v]trim={a.join_trim},setpts=PTS-STARTPTS[b];"
              f"[a][b]xfade=transition=fade:duration={a.fade}:offset={max(0, part - a.fade):.3f},format=yuv420p[v]")
        run(['ffmpeg', '-v', 'error', '-y', '-i', a.take, '-i', a.join, '-filter_complex', fc, '-map', '[v]'] + enc + [a.out])
    dur = run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', a.out]).strip()
    print(f'{a.out}: {float(dur):.1f} s from {len(wins)} windows')


if __name__ == '__main__':
    main()

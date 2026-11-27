"""Turn a screencast folder (frames/*.jpg + frames.json timestamps) into an H.264 MP4 at constant 30 fps.
Usage: python3 assemble.py DIR OUT.mp4"""
import json, subprocess, sys
from pathlib import Path
d, out = Path(sys.argv[1]), sys.argv[2]
idx = json.loads((d / 'frames.json').read_text())
lines = ['ffconcat version 1.0']
for (name, ts), (_, nxt) in zip(idx, idx[1:]):
    if name == 'end':
        break
    lines += [f"file '{name}'", f'duration {max(0.001, nxt - ts):.4f}']
lines.append(f"file '{idx[-2][0]}'")  # the concat demuxer needs the last file repeated
(d / 'frames.ffconcat').write_text('\n'.join(lines) + '\n')
subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', str(d / 'frames.ffconcat'),
                '-vf', 'fps=30,scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,format=yuv420p',
                '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-movflags', '+faststart', out], check=True)

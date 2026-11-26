"""One-call on-device check: optional install and launch, screenshots, motion diff, small preview.

Android uses adb (a connected device or emulator); iOS uses the booted Simulator via simctl.
Full-size screenshots stay on disk; the agent gets JSON plus one small preview to Read.
"""
from io import BytesIO
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from PIL import Image, ImageChops
from media_common import bounded


def adb_path():
    found = shutil.which('adb')
    if found:
        return found
    for root in (os.environ.get('ANDROID_HOME'), os.environ.get('ANDROID_SDK_ROOT'),
                 str(Path.home() / 'Library/Android/sdk')):
        candidate = Path(root or '') / 'platform-tools/adb'
        if root and candidate.is_file():
            return str(candidate)
    raise ValueError('adb not found; install Android platform-tools or set ANDROID_HOME')


def run(argv, binary=False):
    result = subprocess.run(argv, capture_output=True, timeout=120)
    if result.returncode:
        err = result.stderr.decode(errors='replace')
        if 'daemon not running' in err or 'daemon still not running' in err or 'cannot connect to daemon' in err:
            # Seen 21 times in real agent runs: a sandboxed shell cannot reach adb's loopback server.
            raise ValueError('adb cannot reach its server: a sandboxed shell blocks loopback (Codex/Claude Code '
                             'sandbox). Re-run outside the sandbox; do not restart emulators for it.')
        raise ValueError(f"{' '.join(argv[:4])} failed: {err[-400:]}")
    return result.stdout if binary else result.stdout.decode(errors='replace')


def android(serial):
    adb = adb_path()
    if not serial:
        devices = [l.split()[0] for l in run([adb, 'devices']).splitlines()[1:] if l.endswith('device')]
        if len(devices) != 1:
            raise ValueError(f'Pass --serial; connected devices: {devices or "none"}')
        serial = devices[0]
    base = [adb, '-s', serial]
    return {'name': f'android:{serial}',
            'install': lambda app: run(base + ['install', '-r', app]),
            'launch': lambda ident: run(base + ['shell', 'monkey', '-p', ident,
                                                '-c', 'android.intent.category.LAUNCHER', '1']),
            'shot': lambda path: path.write_bytes(run(base + ['exec-out', 'screencap', '-p'], binary=True)),
            'foreground': lambda: foreground_android(base)}


def foreground_android(base):
    """'package/activity' on top, or None when it cannot be read."""
    text = run(base + ['shell', 'dumpsys', 'activity', 'activities'])
    match = re.search(r'(?:topResumedActivity|ResumedActivity)[=:].*? (\S+/\S+)', text)
    return match.group(1) if match else None


def ios(serial):
    target = serial or 'booted'
    return {'name': f'ios-simulator:{target}',
            'install': lambda app: run(['xcrun', 'simctl', 'install', target, app]),
            'launch': lambda ident: run(['xcrun', 'simctl', 'launch', target, ident]),
            'shot': lambda path: run(['xcrun', 'simctl', 'io', target, 'screenshot', str(path)]),
            'foreground': lambda: None}  # simctl cannot report the frontmost app


def wait_for_app(dev, package, timeout):
    """Poll until PACKAGE is on top and past any splash activity; return what is on top."""
    deadline, top = time.monotonic() + timeout, None
    while time.monotonic() < deadline:
        top = dev['foreground']()
        if top is None or (top.split('/')[0] == package and 'splash' not in top.lower()):
            return top
        time.sleep(0.5)
    return top


def motion_between(first, second, ignore_top, ignore_bottom, min_change):
    """Pixel change outside the status and navigation bars; tiny changes are not motion."""
    with Image.open(first) as a, Image.open(second) as b:
        if a.size != b.size:
            return {'moving': None, 'note': 'Screenshots differ in size (rotation?)'}
        w, h = a.size
        box = (0, round(h * ignore_top), w, round(h * (1 - ignore_bottom)))
        delta = ImageChops.difference(a.convert('RGB').crop(box), b.convert('RGB').crop(box))
        mask = delta.convert('L').point(lambda x: 255 if x > 8 else 0)
        fraction = mask.histogram()[255] / ((box[2] - box[0]) * (box[3] - box[1]))
        bounds = mask.getbbox()
        if bounds:
            bounds = [bounds[0], bounds[1] + box[1], bounds[2], bounds[3] + box[1]]
        return {'moving': fraction >= min_change, 'changed_fraction': round(fraction, 5),
                'min_change': min_change, 'bounds': bounds, 'ignored_rows': [0, box[1], box[3], h]}


def device_check(outdir, platform='android', serial=None, install=None, launch=None,
                 settle=3.0, motion=0.0, width=360, wait=20.0, ignore_top=0.05,
                 ignore_bottom=0.04, min_change=0.005):
    bounded(width, minimum=120, maximum=800)
    out = Path(outdir).expanduser().absolute()
    if out.exists() and any(out.iterdir()):
        raise ValueError(f'Output folder is not empty; choose a new one: {out}')
    out.mkdir(parents=True, exist_ok=True)
    dev = (android if platform == 'android' else ios)(serial)
    if install:
        dev['install'](str(Path(install).expanduser().resolve(strict=True)))
    warnings = []
    if launch:
        dev['launch'](launch)
        top = wait_for_app(dev, launch, wait)
        if top and top.split('/')[0] != launch:
            warnings.append(f'{launch} not on screen after {wait:g}s; showing {top} (crashed or still loading?)')
        elif top and 'splash' in top.lower():
            warnings.append(f'still on a splash screen after {wait:g}s: {top}')
    time.sleep(max(0.0, settle))
    first = out / 'shot-1.png'
    before = dev['foreground']()
    dev['shot'](first)
    result = {'device': dev['name'], 'foreground': before, 'shots': [str(first)],
              'installed': bool(install), 'launched': launch}
    if motion > 0:
        time.sleep(motion)
        second = out / 'shot-2.png'
        dev['shot'](second)
        after = dev['foreground']()
        result['shots'].append(str(second))
        if after != before:
            warnings.append(f'foreground changed between shots: {before} -> {after}')
        result['motion'] = {'seconds_apart': motion,
                            **motion_between(first, second, ignore_top, ignore_bottom, min_change)}
    with Image.open(first) as im:
        result['size'] = list(im.size)
        preview = im.convert('RGB').resize((width, max(1, round(im.height * width / im.width))))
        buffer = BytesIO()
        preview.save(buffer, format='PNG', optimize=True)
    (out / 'preview.png').write_bytes(buffer.getvalue())
    result['preview'] = str(out / 'preview.png')
    result['warnings'] = warnings
    result['note'] = ('Read only the preview, or crop a full shot. Motion ignores the status and '
                      'navigation bars and is pixel change, not a judgment.')
    return result

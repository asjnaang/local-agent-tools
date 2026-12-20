#!/usr/bin/env python3
"""What this machine can run locally, detected without starting, downloading or prompting anything.

    machine_profile.py             print one line per capability (cached up to 6 hours)
    machine_profile.py --refresh   detect again now
    machine_profile.py --json      the profile as JSON

install.sh and agentic-ready refresh it; tools read it to pick a backend this machine has.
Profile: ~/.local/state/agentic-tools/machine.json. Stdlib only; runs on Python 3.9.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

PROFILE = Path.home() / '.local/state/agentic-tools/machine.json'
MAX_AGE = 6 * 3600
_ANSI = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
_FM_ROW = re.compile(r'^\s*([✓✗])\s*(\S+)\s*(?:\((.*)\))?\s*$')


def _run(cmd, timeout=10):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                             env={**os.environ, 'NO_COLOR': '1'})
        return out.returncode, _ANSI.sub('', out.stdout + out.stderr)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)


def ram_gb():
    code, out = _run(['sysctl', '-n', 'hw.memsize'], timeout=5)
    try:
        if code == 0:
            return round(int(out.strip()) / 1024 ** 3)
    except ValueError:
        pass
    try:  # sandboxed agents cannot run sysctl
        return round(os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1024 ** 3)
    except (OSError, ValueError, AttributeError):
        return 0


def ram_tier(gb):
    return 'unknown' if not gb else '<16 GB' if gb < 16 else '16-23 GB' if gb < 24 else \
        '24-47 GB' if gb < 48 else '48-63 GB' if gb < 64 else '64+ GB'


def os_build():
    if sys.platform == 'darwin':
        code, out = _run(['sw_vers', '-buildVersion'], timeout=5)
        if code == 0 and out.strip():
            return 'macOS ' + platform.mac_ver()[0] + ' ' + out.strip()
    return f'{platform.system()} {platform.release()}'


def apple_models():
    """Apple Foundation Models from `fm models`: {'cli', 'system', 'pcc'}, each model with
    ready and detail. Presence of the binary or accepted terms is not readiness."""
    if not shutil.which('fm'):
        return {'cli': False, 'detail': 'fm not found (needs a recent macOS with Apple Intelligence)'}
    code, out = _run(['fm', 'models'])
    models = {}
    for line in out.splitlines():
        row = _FM_ROW.match(line.replace('*', ''))
        if row:
            models[row.group(2)] = {'ready': row.group(1) == '✓', 'detail': (row.group(3) or '').strip()}
    if not models:
        return {'cli': True, 'detail': 'fm models gave no model list: ' + out.strip()[-200:]}
    return {'cli': True, **models}


def model_servers():
    """Loopback model servers that answer now, with the models they list. Starts nothing."""
    try:
        from llm_client import servers
    except ImportError:
        return []
    return servers()


def native_vision():
    home = os.environ.get('AGENTIC_MEDIA_HOME')
    runtime = Path(home) if home else Path.home() / '.local/share/agentic-media'
    return os.access(runtime / 'bin/native-vision', os.X_OK)


def detect():
    gb = ram_gb()
    return {'checked': time.time(), 'os': os_build(), 'arch': platform.machine(),
            'apple_silicon': sys.platform == 'darwin' and platform.machine() == 'arm64',
            'ram_gb': gb, 'ram_tier': ram_tier(gb), 'native_vision': native_vision(),
            'apple_models': apple_models(), 'servers': model_servers()}


def save(profile, path=None):
    path = Path(path or PROFILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(profile, indent=1))
    return profile


def load(refresh=False, path=None):
    """The saved profile when under 6 hours old and the OS build is unchanged; else detect and save."""
    path = Path(path or PROFILE)
    if not refresh and path.is_file():
        try:
            saved = json.loads(path.read_text())
            if time.time() - saved['checked'] < MAX_AGE and saved.get('os') == os_build():
                return saved
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return save(detect(), path)


def apple_ready(profile, model='system'):
    return bool(profile.get('apple_models', {}).get(model, {}).get('ready'))


def apple_line(profile):
    apple = profile.get('apple_models', {})
    if not apple.get('cli'):
        return False, apple.get('detail', 'not detected')
    system = apple.get('system')
    if not system:
        return False, apple.get('detail', 'no on-device model listed by fm models')
    if system['ready']:
        return True, f"on-device ({system['detail'] or 'system'}) ready; image questions can use it"
    return False, f"on-device not ready: {system['detail'] or 'see fm models'}; Apple Intelligence " \
                  'settings and model download are managed by the user'


def servers_line(profile):
    found = profile.get('servers') or []
    if not found:
        return False, 'none running; core tools need none (start one only when a task needs it)'
    return True, '; '.join(f"{s['label']} on {s['url'].split('//')[1].split('/')[0]}: "
                           f"{len(s['models'])} model(s)" for s in found)


def summary(profile):
    apple_ok, apple_text = apple_line(profile)
    servers_ok, servers_text = servers_line(profile)
    return [('memory', True, profile['ram_tier']),
            ('native OCR', profile['native_vision'],
             'ready' if profile['native_vision'] else 'unavailable (embedded PDF text still works)'),
            ('Apple model', apple_ok, apple_text),
            ('model servers', servers_ok, servers_text)]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--refresh', action='store_true', help='detect again instead of reusing the saved profile')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    profile = load(refresh=args.refresh)
    if args.json:
        print(json.dumps(profile))
        return 0
    for item, ok, text in summary(profile):
        print(f"{'ok  ' if ok else 'note'} {item}: {text}")
    return 0


if __name__ == '__main__':
    sys.exit(main())

#!/usr/bin/env python3
"""Install an isolated, optional mlx-lm runtime without downloading weights."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
import harnesses  # noqa: E402
MODULES = ('llm.py', 'llm_client.py', 'llm_common.py', 'llm_compact.py', 'llm_eval.py', 'llm_generate.py', 'llm_roster.py', 'llm_suite.py', 'llm_eyes.py', 'llm_context.py')
SKILLS = ('local-llm', 'local-compact', 'local-compact-test')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def reject_symlinks(path, root):
    for item in (path, *path.parents):
        if item.is_symlink():
            raise SystemExit(f'Conflict: refusing symlink destination {item}')
        if item == root:
            break


def manifest(runtime, filename='installed-files.json'):
    marker = runtime / filename
    reject_symlinks(marker, runtime)
    if not marker.exists():
        return {}
    try:
        value = json.loads(marker.read_text())
        if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
            raise ValueError('expected a hash map')
        return value
    except (OSError, ValueError) as error:
        raise SystemExit(f'Conflict: invalid installation manifest {marker}: {error}') from error


def write_record(path, data):
    fd, staged = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream, indent=2)
            stream.write('\n')
        os.replace(staged, path)
    finally:
        if os.path.exists(staged):
            os.unlink(staged)


def check_prerequisites():
    if platform.system() != 'Darwin' or platform.machine() != 'arm64':
        raise SystemExit('LLM setup supports Apple Silicon macOS only.')
    if not shutil.which('uv'):
        raise SystemExit('Missing prerequisite uv: run  brew install uv  '
                         '(or see https://docs.astral.sh/uv/getting-started/installation/)')


def build_llm_runtime(runtime):
    venv = runtime / '.venv'
    python = venv / 'bin/python'
    subprocess.run(['uv', 'venv', '--quiet', '--allow-existing', '--python', '3.12', str(venv)], check=True)  # uv fetches 3.12 if needed
    subprocess.run(['uv', 'pip', 'sync', '--quiet', '--require-hashes', '--python', str(python),
                    str(ROOT / 'requirements-llm.lock')], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, help='LLM runtime root')
    parser.add_argument('--bin-dir', type=Path, default=Path.home() / '.local/bin')
    parser.add_argument('--skills-dir', type=Path, default=Path.home() / '.agents/skills',
                        help='Destination for the local LLM and compact skills')
    parser.add_argument('--check', action='store_true', help='Read-only prerequisite and conflict check')
    args = parser.parse_args()
    runtime = (args.runtime or Path(os.environ.get('AGENTIC_LLM_HOME') or
                                    Path.home() / '.local/share/agentic-llm')).expanduser().absolute()
    bindir = args.bin_dir.expanduser().absolute()
    skillsdir = args.skills_dir.expanduser().absolute()
    media_runtime = (Path.home() / '.local/share/agentic-media').absolute()
    if runtime == media_runtime or (runtime / 'bin/media.py').exists():
        raise SystemExit('Conflict: LLM and media require separate runtime directories')
    previous = manifest(runtime)
    pending = manifest(runtime, 'pending-files.json')
    reject_symlinks(runtime / '.venv', runtime)
    if (runtime / '.venv').exists() and not previous:
        raise SystemExit('Conflict: refusing to modify an unowned existing .venv')
    assets = {runtime / 'bin' / name: (ROOT / 'bin' / name).read_bytes() for name in MODULES}
    roster = (ROOT / 'skills/local-agent-tools/references/llm-roster.json').read_bytes()
    assets[runtime / 'bin/llm-roster.json'] = roster
    assets[runtime / 'skills/local-agent-tools/references/llm-roster.json'] = roster
    for name in SKILLS:
        assets[skillsdir / name / 'SKILL.md'] = (ROOT / 'skills' / name / 'SKILL.md').read_bytes()
    suite = ROOT / 'benchmarks/compact/cases'
    for item in suite.rglob('*'):
        if item.is_file():
            relative = item.relative_to(suite)
            content = item.read_bytes()
            assets[runtime / 'benchmarks/compact/cases' / relative] = content
            assets[skillsdir / 'local-compact-test/cases' / relative] = content
    # Keep the harness mirrors made by install_runtime.py in step: a stale mirror is the copy
    # those agents actually load.
    harnesses.mirror(assets, skillsdir, Path.home())
    python = runtime / '.venv/bin/python'
    launcher = bindir / 'agentic-llm'
    # The launcher always selects its managed runtime to match the exec'd venv.
    body = ('#!/usr/bin/env python3\nimport os, sys\n'
            + 'os.environ["AGENTIC_LLM_HOME"] = ' + repr(str(runtime)) + '\n'
            + 'os.execv(' + repr(str(python)) + ', [' + repr(str(python)) + ', '
            + repr(str(runtime / 'bin/llm.py')) + '] + sys.argv[1:])\n').encode()
    assets[launcher] = body
    media_runtime_dir = Path(os.environ.get('AGENTIC_MEDIA_HOME') or Path.home() / '.local/share/agentic-media').expanduser()
    sibling = manifest(media_runtime_dir) if (media_runtime_dir / 'installed-files.json').is_file() else {}
    current, identical_unowned = {}, []
    for target, content in assets.items():
        root = (runtime if target.is_relative_to(runtime) else
                bindir if target.is_relative_to(bindir) else skillsdir)
        reject_symlinks(target, root)
        if target.exists():
            if not target.is_file():
                raise SystemExit(f'Conflict: expected regular file {target}')
            actual = sha(target.read_bytes())
            owned = actual in (previous.get(str(target)), pending.get(str(target)), sibling.get(str(target)))
            if not owned and actual == sha(content) and str(target) not in previous:
                identical_unowned.append(target)  # yours, already identical: leave it and never claim it
                continue
            if not owned and actual != sha(content):
                raise SystemExit(f'Conflict: preserve existing file {target}')
            current[str(target)] = actual
    for target in identical_unowned:
        assets.pop(target)
    check_prerequisites()
    if args.check:
        print(json.dumps({'preflight': 'passed', 'runtime': str(runtime), 'mutated': False}))
        return
    runtime.mkdir(parents=True, exist_ok=True)
    marker = runtime / 'installed-files.json'
    current[str(runtime / '.venv')] = sha(b'managed Python environment')
    write_record(marker, current)
    build_llm_runtime(runtime)
    hashes = {str(path): sha(content) for path, content in assets.items()}
    hashes[str(runtime / '.venv')] = sha(b'managed Python environment')
    journal = runtime / 'pending-files.json'
    write_record(journal, hashes)
    for target, content in assets.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, staged = tempfile.mkstemp(dir=target.parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(content)
            os.chmod(staged, 0o755 if target == launcher else 0o644)
            os.replace(staged, target)
        finally:
            if os.path.exists(staged):
                os.unlink(staged)
    write_record(marker, hashes)
    journal.unlink()
    print(json.dumps({'installed': str(launcher), 'runtime': str(runtime),
                      'skills_dir': str(skillsdir), 'skills': list(SKILLS), 'weights_downloaded': False}))


if __name__ == '__main__':
    import install_lock  # one install, repair or uninstall at a time
    install_lock.run_locked(main, sys.argv[1:])

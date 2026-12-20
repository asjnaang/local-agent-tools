#!/usr/bin/env python3
"""Install local-agent-tools without overwriting unrelated local files."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
import harnesses  # noqa: E402  (one table of where each agent reads rules and skills)
import toolbox  # noqa: E402  (catalog of optional Python packages and their locks)
SKILLS = harnesses.SKILLS


def sha(data):
    return hashlib.sha256(data).hexdigest()


def command_line_tools():
    return shutil.which('xcode-select') and subprocess.run(['xcode-select', '-p'], capture_output=True).returncode == 0


def check_prerequisites():
    """Hard requirements only, each with its fix. Apple Silicon Mac: Apple's Command Line Tools and
    uv. Linux: uv; the core tools are plain Python, and the Mac-only parts (on-device OCR, the MLX
    model runtime) are skipped. Python 3.12 is not a prerequisite: uv provides it if it is missing."""
    system = platform.system()
    mac = system == 'Darwin' and platform.machine() == 'arm64'
    if not mac and system != 'Linux':
        raise SystemExit('Setup supports Apple Silicon Macs and Linux.')
    missing = []
    if mac and not command_line_tools():
        missing.append("Apple Command Line Tools: run  xcode-select --install  (Apple's installer opens)")
    if not shutil.which('uv'):
        fix = 'brew install uv' if mac else 'curl -LsSf https://astral.sh/uv/install.sh | sh'
        missing.append(f'uv: run  {fix}  (or see https://docs.astral.sh/uv/getting-started/installation/)')
    if missing:
        raise SystemExit('Missing prerequisites:\n  ' + '\n  '.join(missing) + '\nInstall them, then run setup again.')


def ocr_support():
    """(True, '') when the on-device OCR adapter can be built: macOS 26+ with its SDK and swiftc."""
    if platform.system() != 'Darwin':
        return False, 'macOS only (Apple Vision); use OCRmyPDF and Tesseract instead'
    if int(platform.mac_ver()[0].split('.')[0] or 0) < 26:
        return False, 'needs macOS 26 or later'
    if not shutil.which('swiftc'):
        return False, 'swiftc not found (Command Line Tools)'
    sdk = subprocess.run(['xcrun', '--sdk', 'macosx', '--show-sdk-version'], capture_output=True, text=True)
    if sdk.returncode or int((sdk.stdout.strip() or '0').split('.')[0]) < 26:
        return False, 'needs the macOS 26 SDK (update Xcode or the Command Line Tools)'
    return True, ''


def installed_extra_locks(python):
    """Locks of optional Python profiles already installed in `python`: syncing only the base lock would remove them."""
    catalog = toolbox.load_catalog()
    return [toolbox.lock_path(t['python_lock']) for t in catalog['tools']
            if t.get('python_lock') and toolbox.module_present(python, t['python_module'])]


def build_runtime(runtime):
    """Python environment (uv fetches Python 3.12 if needed) plus the OCR adapter when supported.
    Returns (native bytes or None, OCR note)."""
    native, note = None, ''
    supported, note = ocr_support()
    if supported:  # compile first: a failed build must not touch an existing environment
        with tempfile.TemporaryDirectory(dir=runtime) as temp:
            built = Path(temp) / 'native-vision'
            result = subprocess.run(['swiftc', '-O', str(ROOT / 'native/vision.swift'), '-o', str(built)],
                                    capture_output=True, text=True)
            if result.returncode:
                note = 'OCR adapter failed to compile: ' + result.stderr.strip()[-300:]
            else:
                native = built.read_bytes()
    python = runtime / '.venv/bin/python'
    subprocess.run(['uv', 'venv', '--quiet', '--allow-existing', '--python', '3.12', str(runtime / '.venv')], check=True)
    locks = [ROOT / 'requirements.lock', *installed_extra_locks(python)]
    subprocess.run(['uv', 'pip', 'sync', '--quiet', '--require-hashes', '--python', str(python), *map(str, locks)], check=True)
    return native, note


def reject_symlinks(path, root=None):
    for item in (path, *path.parents):
        if item.is_symlink():
            raise SystemExit(f'Conflict: refusing symlink destination {item}')
        # Check selected roots and their descendants, not OS aliases above them
        # such as macOS /var -> /private/var.
        if item == (root or path):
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
    except (ValueError, OSError) as error:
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


def linked_skill(target, roots):
    """The skill folder holding target when the user replaced it with a link (their own copy), else None."""
    for root in roots:
        if target.is_relative_to(root) and len(target.relative_to(root).parts) > 1:
            top = root / target.relative_to(root).parts[0]
            if top.is_symlink():
                return top
    return None


def skill_roots(skillsdir):
    return {skillsdir, *(d for entry in harnesses.HARNESSES for d in harnesses.skill_dirs(entry, Path.home()))}


def prune_mirrors(previous, hashes):
    """Delete skill copies this installer made earlier but no longer needs (a harness now covered
    by another folder). Only unchanged files inside a known harness skill folder are removed."""
    home = Path.home()
    folders = {d for entry in harnesses.HARNESSES for d in harnesses.skill_dirs(entry, home)}
    for name, digest in previous.items():
        path = Path(name)
        if name in hashes or not any(path.is_relative_to(d) for d in folders) or linked_skill(path, folders):
            continue  # a linked skill folder is the user's copy: never delete through it
        if path.is_file() and not path.is_symlink() and sha(path.read_bytes()) == digest:
            path.unlink()
            for parent in path.parents:
                if parent in folders or any(parent.iterdir()):
                    break
                parent.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, help='Runtime/cache root (default ~/.local/share/agentic-media)')
    parser.add_argument('--bin-dir', type=Path, default=Path.home() / '.local/bin')
    parser.add_argument('--skills-dir', type=Path, default=Path.home() / '.agents/skills')
    parser.add_argument('--check', action='store_true', help='Read-only prerequisite and destination conflict check')
    args = parser.parse_args()
    runtime = (args.runtime or Path.home() / '.local/share/agentic-media').expanduser().absolute()
    bindir = args.bin_dir.expanduser().absolute()
    skillsdir = args.skills_dir.expanduser().absolute()
    previous = manifest(runtime)
    pending = manifest(runtime, 'pending-files.json')
    reject_symlinks(runtime / '.venv')
    if (runtime / '.venv').exists() and not previous:
        raise SystemExit('Conflict: refusing to modify an unowned existing .venv')
    assets = {runtime / 'bin' / p.name: p.read_bytes() for p in (ROOT / 'bin').glob('media*.py')}
    assets[runtime / 'bin/toolbox.py'] = (ROOT / 'bin/toolbox.py').read_bytes()
    assets[runtime / 'README.md'] = (ROOT / 'README.md').read_bytes()
    native = runtime / 'bin/native-vision'
    launcher = bindir / 'agentic-media'
    python = runtime / '.venv/bin/python'
    # Use Python literals and argv arrays: paths never become shell commands.
    body = ('#!/usr/bin/env python3\nimport os, sys\n'
            + 'if not os.environ.get("AGENTIC_MEDIA_HOME"):\n'
            + '    os.environ["AGENTIC_MEDIA_HOME"] = ' + repr(str(runtime)) + '\n'
            + 'os.execv(' + repr(str(python)) + ', [' + repr(str(python)) + ', '
            + repr(str(runtime / 'bin/media.py')) + '] + sys.argv[1:])\n').encode()
    assets[launcher] = body
    tools_launcher = bindir / 'agentic-tools'
    tools_body = ('#!/usr/bin/env python3\nimport os, sys\n'
                  + 'os.execv(' + repr(str(python)) + ', [' + repr(str(python)) + ', '
                  + repr(str(runtime / 'bin/toolbox.py')) + ', "--data-dir", '
                  + repr(str(skillsdir / 'local-agent-tools/references'))
                  + '] + sys.argv[1:])\n').encode()
    assets[tools_launcher] = tools_body
    changelog_launcher = bindir / 'agentic-changelog'
    changelog_script = skillsdir / 'changelog' / 'changelog.py'
    # Stdlib only. Do not route this through the media virtual environment.
    changelog_body = ('#!/usr/bin/env python3\nimport os, sys\n'
                      + 'os.execv(sys.executable, [sys.executable, '
                      + repr(str(changelog_script)) + '] + sys.argv[1:])\n').encode()
    assets[changelog_launcher] = changelog_body
    # Stdlib context tools: system Python, so they work without the media venv.
    context_launchers = []
    for command, module in (('agentic-run', 'agentic_run.py'), ('agentic-code', 'agentic_code.py'),
                            ('agentic-usage', 'agentic_usage.py'), ('agent-usage', 'agentic_usage.py'),
                            ('agent-setup', 'agent_setup.py'), ('agentic-guard', 'agentic_guard.py'),
                            ('agentic-ready', 'agentic_ready.py'), ('agentic-leaks', 'agentic_leaks.py'),
                            ('agentic-rules-bench', 'agentic_rules_bench.py'),
                            ('agentic-scout', 'model_scout.py')):
        assets[runtime / 'bin' / module] = (ROOT / 'bin' / module).read_bytes()
        context_launcher = bindir / command
        readiness_paths = (
            'os.environ.setdefault("AGENTIC_MEDIA_HOME", ' + repr(str(runtime)) + ')\n'
            'os.environ["AGENTIC_READY_BIN_DIR"] = ' + repr(str(bindir)) + '\n'
            'os.environ["AGENTIC_READY_SKILLS_DIR"] = ' + repr(str(skillsdir)) + '\n'
        ) if command == 'agentic-ready' else ''
        assets[context_launcher] = ('#!/usr/bin/env python3\nimport os, sys\n'
                                    + readiness_paths
                                    + 'os.execv(sys.executable, [sys.executable, '
                                    + repr(str(runtime / 'bin' / module)) + '] + sys.argv[1:])\n').encode()
        context_launchers.append(context_launcher)
    # The checkup runs the benchmarks, which live in this checkout (fixtures included), and writes its
    # report to the checkout's gitignored temp/benchmarks/: the launcher points back here.
    checkup = bindir / 'agentic-checkup'
    assets[checkup] = ('#!/usr/bin/env python3\nimport os, sys\n'
                       + 'script = ' + repr(str(ROOT / 'benchmarks/checkup.py')) + '\n'
                       + 'if not os.path.isfile(script):\n'
                       + '    sys.exit("agentic-checkup: the local-agent-tools checkout moved; run ./install.sh from it again")\n'
                       + 'os.execv(sys.executable, [sys.executable, script] + sys.argv[1:])\n').encode()
    context_launchers.append(checkup)
    assets[runtime / 'bin/harnesses.py'] = (ROOT / 'bin/harnesses.py').read_bytes()  # agent-setup check
    assets[runtime / 'bin/folder_inspect.py'] = (ROOT / 'bin/folder_inspect.py').read_bytes()  # agentic-guard inspect
    assets[runtime / 'bin/machine_profile.py'] = (ROOT / 'bin/machine_profile.py').read_bytes()  # agentic-ready
    assets[runtime / 'source-repo'] = (str(ROOT) + '\n').encode()  # agentic-ready repairs from here
    # agent-setup init reads templates relative to its runtime copy (runtime/templates/project).
    for item in sorted((ROOT / 'templates/project').glob('*.md')):
        assets[runtime / 'templates/project' / item.name] = item.read_bytes()
    assets[runtime / 'bin/uninstall.py'] = (ROOT / 'bin/uninstall.py').read_bytes()
    assets[runtime / 'rules/local-agent-tools.md'] = (ROOT / 'rules/local-agent-tools.md').read_bytes()  # agent-setup rules
    assets[runtime / 'bin/computer_use.py'] = (ROOT / 'computer-use/cli.py').read_bytes()
    cu_launcher = bindir / 'computer-use'
    cu_body = ('#!/usr/bin/env python3\nimport os, sys\n'
               + 'os.execv(' + repr(str(python)) + ', [' + repr(str(python)) + ', '
               + repr(str(runtime / 'bin/computer_use.py')) + '] + sys.argv[1:])\n').encode()
    assets[cu_launcher] = cu_body
    # UI agents and the option sweep: recipes call these by command name from any project. They run
    # in the media Python with the loopback-only local-model client they import (bin/ next to scripts/).
    for module in ('llm_client.py', 'llm_roster.py', 'llm_common.py', 'install_lock.py', 'eyes_client.py', 'panel_client.py'):
        assets[runtime / 'bin' / module] = (ROOT / 'bin' / module).read_bytes()
    assets[runtime / 'bin/llm-roster.json'] = \
        (ROOT / 'skills/local-agent-tools/references/llm-roster.json').read_bytes()
    assets[runtime / 'scripts/ask-local.sh'] = (ROOT / 'scripts/ask-local.sh').read_bytes()  # web-sweep --triage
    executables = [runtime / 'scripts/ask-local.sh']
    for command, script in (('agentic-ask', 'ask-local.py'), ('agentic-web-sweep', 'web-sweep.py'), ('agentic-web-agent', 'local-web-agent.py'),
                            ('agentic-ui-agent', 'local-ui-agent.py'), ('agentic-long', 'local-long-agent.py')):
        assets[runtime / 'scripts' / script] = (ROOT / 'scripts' / script).read_bytes()
        assets[bindir / command] = ('#!/usr/bin/env python3\nimport os, sys\n'
                                    + 'os.execv(' + repr(str(python)) + ', [' + repr(str(python)) + ', '
                                    + repr(str(runtime / 'scripts' / script)) + '] + sys.argv[1:])\n').encode()
        executables.append(bindir / command)
    for name in SKILLS:
        workflow = (ROOT / 'skills' / name / 'SKILL.md').read_text()
        if bindir != Path.home() / '.local/bin':
            workflow = workflow.replace('~/.local/bin/agentic-media', shlex.quote(str(launcher)))
            workflow = workflow.replace('~/.local/bin/agentic-tools', shlex.quote(str(tools_launcher)))
        assets[skillsdir / name / 'SKILL.md'] = workflow.encode()
    for item in sorted((ROOT / 'skills' / 'changelog').glob('*.py')):
        assets[skillsdir / 'changelog' / item.name] = item.read_bytes()
    demo = ROOT / 'skills/make-demo-video'  # engine, assembler, QA, references and the example tours
    for folder in ('scripts', 'references', 'examples'):
        for item in sorted((demo / folder).rglob('*')):
            if item.is_file() and '__pycache__' not in item.parts:
                assets[skillsdir / 'make-demo-video' / item.relative_to(demo)] = item.read_bytes()
    suite = ROOT / 'benchmarks/compact/cases'
    for item in suite.rglob('*'):
        if item.is_file():
            assets[skillsdir / 'local-compact-test/cases' / item.relative_to(suite)] = item.read_bytes()
    references = ROOT / 'skills/local-agent-tools/references'
    # Only distributable references/locks, never node_modules or generated data.
    files = [*references.glob('*.md'), references / 'catalog.json', references / 'llm-roster.json']
    files += [references / profile / name for profile in ('browser', 'mcp', 'diagrams')
              for name in ('package.json', 'package-lock.json')]
    files += [ROOT / t['python_lock'] for t in toolbox.load_catalog()['tools'] if t.get('python_lock')]
    for item in files:
        content = item.read_text()
        if bindir != Path.home() / '.local/bin':
            content = content.replace('~/.local/bin/agentic-media', shlex.quote(str(launcher)))
            content = content.replace('~/.local/bin/agentic-tools', shlex.quote(str(tools_launcher)))
        assets[skillsdir / 'local-agent-tools/references' / (item.name if item.parent == ROOT else str(item.relative_to(references)))] = content.encode()
    # Harnesses that never read skillsdir get a full copy in a folder they do read; see harnesses.py.
    harnesses.mirror(assets, skillsdir, Path.home())
    # A skill can be owned by the LLM installer too; its manifest proves ownership as well.
    llm_runtime = Path(os.environ.get('AGENTIC_LLM_HOME') or Path.home() / '.local/share/agentic-llm').expanduser()
    sibling = manifest(llm_runtime) if (llm_runtime / 'installed-files.json').is_file() else {}
    # A skill folder the user replaced with a link is theirs: skip it, say so, and install the rest.
    roots = skill_roots(skillsdir)
    linked = sorted({str(top) for top in (linked_skill(t, roots) for t in assets) if top})
    for target in [t for t in assets if linked_skill(t, roots)]:
        assets.pop(target)
    for top in linked:
        print(f'note: {top} links to your own copy; left as is (remove the link to get the managed copy)',
              file=sys.stderr)
    current, identical_unowned = {}, []
    for target in list(assets) + [native]:
        # Check for symlinks only up to the folder we write into (or home, for skill mirrors).
        root = next((r for r in (runtime, bindir, skillsdir) if target.is_relative_to(r)), Path.home())
        reject_symlinks(target, root)
        if target.exists():
            if not target.is_file():
                raise SystemExit(f'Conflict: expected regular file {target}')
            actual = sha(target.read_bytes())
            owned = actual in (previous.get(str(target)), pending.get(str(target)), sibling.get(str(target)))
            if not owned and target in assets and actual == sha(assets[target]) and str(target) not in previous:
                identical_unowned.append(target)  # yours, already identical: leave it and never claim it
                continue
            if not owned and actual != (sha(assets[target]) if target in assets else None):
                raise SystemExit(f'Conflict: preserve existing file {target}')
            current[str(target)] = actual
    for target in identical_unowned:
        assets.pop(target)
    check_prerequisites()
    if args.check:
        ocr, why = ocr_support()
        print(json.dumps({'preflight': 'passed', 'runtime': str(runtime), 'bin_dir': str(bindir), 'skills_dir': str(skillsdir),
                          'ocr': ocr or f'not available: {why}', 'mutated': False}))
        return
    runtime.mkdir(parents=True, exist_ok=True)
    marker = runtime / 'installed-files.json'
    # Checkpoint validated on-disk hashes before superseding any pending journal.
    # Repeated interruptions/rebuilds cannot strand the prior native binary.
    # Record environment intent before a fresh build, making failed sync retryable.
    current[str(runtime / '.venv')] = sha(b'managed Python environment')
    write_record(marker, current)
    built, ocr_note = build_runtime(runtime)
    if built is not None:
        assets[native] = built
    elif str(native) in previous and native.is_file():
        assets[native] = native.read_bytes()  # keep an adapter built earlier on this Mac
    if ocr_note:
        print(f'note: on-device OCR not installed ({ocr_note}); everything else works.', file=sys.stderr)
    hashes = {str(p): sha(data) for p, data in assets.items()}
    # Journal expected hashes before replacing files. Interrupted upgrades accept
    # old or journaled bytes; arbitrary edits still fail the next preflight.
    journal = runtime / 'pending-files.json'
    write_record(journal, hashes)
    for target, content in assets.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, staged = tempfile.mkstemp(dir=target.parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(content)
            os.chmod(staged, 0o755 if target in (launcher, tools_launcher, changelog_launcher,
                                                 cu_launcher, native, *context_launchers, *executables) else 0o644)
            os.replace(staged, target)
        finally:
            if os.path.exists(staged):
                os.unlink(staged)
    prune_mirrors(previous, hashes)
    write_record(marker, hashes)
    journal.unlink()
    print(json.dumps({'installed': str(launcher), 'installed_tools': str(tools_launcher),
                      'runtime': str(runtime), 'skills_dir': str(skillsdir),
                      'skills': list(SKILLS), 'ocr': native in assets}))


if __name__ == '__main__':
    import install_lock  # one install, repair or uninstall at a time
    install_lock.run_locked(main, sys.argv[1:])

"""Where each agent harness reads shared rules and skills. One table for every installer and check.

`reads` lists the user-level skill folders a harness loads, native folder first. Entries were
checked against the installed binaries (strings in codex 0.171, gemini-cli 0.58, grok 1.0.91,
opencode, claude 2.1) on 2026-11-22; re-check when a harness changes its skill discovery.
A harness listed with `reads=None` has unverified skill discovery: it gets the AGENTS.md pointer
only, and `agent-setup check` says so. To support a new agent, add one row here.
"""
import os
from pathlib import Path

SHARED = '~/.agents/skills'  # canonical install location (Agent Skills convention)
# Skills this pack installs; every harness must see all of them.
SKILLS = ('local-agent-tools', 'pdf-efficient', 'image-efficient', 'local-llm',
          'local-compact', 'local-compact-test', 'changelog', 'computer-use', 'token-retro',
          'make-demo-video', 'leak-check', 'model-scout', 'privacy-cleanup')

HARNESSES = (
    # name, home (env override), rules file under home, skill folders it reads
    {'name': 'codex', 'home': '~/.codex', 'env': 'CODEX_HOME', 'rules': 'AGENTS.md',
     'reads': [SHARED]},
    {'name': 'claude', 'home': '~/.claude', 'rules': 'CLAUDE.md',
     'reads': ['~/.claude/skills']},  # only imports ~/.agents/skills on request, never loads it
    {'name': 'grok', 'home': '~/.grok', 'env': 'GROK_HOME', 'rules': 'rules/global-agents.md',
     'reads': ['~/.grok/skills', '~/.claude/skills'],  # Claude compatibility is on by default
     'off_when': {'GROK_CLAUDE_SKILLS_ENABLED': '~/.claude/skills'}},
    {'name': 'gemini', 'home': '~/.gemini', 'rules': 'GEMINI.md',
     'reads': ['~/.gemini/skills', SHARED]},
    {'name': 'opencode', 'home': '~/.config/opencode', 'rules': 'AGENTS.md',
     'reads': ['~/.config/opencode/skills', '~/.claude/skills', SHARED]},
    {'name': 'copilot', 'home': '~/.copilot', 'rules': 'copilot-instructions.md', 'reads': None},
    {'name': 'cursor', 'home': '~/.cursor', 'reads': None},
    {'name': 'windsurf', 'home': '~/.codeium/windsurf', 'reads': None},
)


def _path(text, home):
    return home / text[2:] if text.startswith('~/') else Path(text)


def harness_home(entry, home):
    override = entry.get('env') and os.environ.get(entry['env'])
    return Path(override).expanduser() if override else _path(entry['home'], home)


def present(home):
    """Harness rows whose home folder exists on this machine."""
    return [entry for entry in HARNESSES if harness_home(entry, home).is_dir()]


def skill_dirs(entry, home):
    off = {text for env, text in entry.get('off_when', {}).items()
           if os.environ.get(env, '').lower() in ('0', 'false', 'no')}
    return [_path(text, home) for text in entry['reads'] or () if text not in off]


def mirror_dirs(home, skillsdir):
    """Smallest set of extra skill folders so every present, verified harness sees each skill.

    A harness already reading the canonical folder, or a folder chosen for an earlier harness,
    needs no copy; otherwise its native folder gets one. Fewer copies mean fewer duplicate
    skill listings (and tokens) in harnesses that read several folders.
    """
    covered, chosen = {skillsdir}, []
    for entry in present(home):
        dirs = skill_dirs(entry, home)
        if dirs and not covered.intersection(dirs):
            chosen.append(dirs[0])
            covered.add(dirs[0])
    return chosen


def mirror(assets, skillsdir, home):
    """Add a copy of every asset under skillsdir to each folder from mirror_dirs."""
    sources = [target for target in assets if target.is_relative_to(skillsdir)]
    for folder in mirror_dirs(home, skillsdir):
        for target in sources:
            assets[folder / target.relative_to(skillsdir)] = assets[target]


def report(home):
    """One line per present harness: which pack skills it can load, or why it cannot be checked."""
    lines, failures = [], []
    for entry in present(home):
        dirs = skill_dirs(entry, home)
        if not dirs:
            lines.append(f"skills {entry['name']}: discovery unverified; relies on the AGENTS.md pointer")
            continue
        missing = [name for name in SKILLS if not any((d / name / 'SKILL.md').is_file() for d in dirs)]
        if missing:
            failures.append(f"skills {entry['name']}: cannot load {', '.join(missing)}; rerun install.sh")
        else:
            lines.append(f"skills {entry['name']}: all {len(SKILLS)} pack skills visible")
    return lines, failures

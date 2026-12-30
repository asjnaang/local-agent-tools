#!/usr/bin/env python3
"""Connect agents to local-agent-tools without overwriting their rules, and initialize projects.

`rules` adds one marked, versioned block to each agent's existing global rules file (preview by
default). `install --source DIR` is the alternative for people who keep their own rules folder:
it links that folder's AGENTS.md into every harness. Standard library only.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = Path("templates/project")
SOURCE_RECORD = Path(".config/agent-setup/source")
PROJECT_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")
SHARED_CONNECTION = """## Shared personal rules

If the rules titled "Shared agent instructions" are not already in context and
`~/AGENTS.md` exists, read it once. Otherwise continue with this file and the
harness defaults. Rules in this file take precedence for this repository.
"""


def resolve_source(explicit, home, environ=os.environ):
    """Find the personal rules folder: --source, $AGENT_SETUP_SOURCE, then the record."""
    record = home / SOURCE_RECORD
    if explicit is not None:
        source, origin = Path(explicit), "--source"
    elif environ.get("AGENT_SETUP_SOURCE"):
        source, origin = Path(environ["AGENT_SETUP_SOURCE"]), "AGENT_SETUP_SOURCE"
    elif record.is_file():
        source, origin = Path(record.read_text().splitlines()[0].strip()), str(record)
    else:
        raise ValueError("no rules source; run `agent-setup install --source DIR` with the folder "
                         "holding your shared AGENTS.md")
    source = source.expanduser().resolve()
    if not (source / "AGENTS.md").is_file():
        raise ValueError(f"missing source: {source / 'AGENTS.md'} (from {origin})")
    return source


def recorded_link_dirs(home):
    """Extra folders linked into home, listed after the source path in the record."""
    record = home / SOURCE_RECORD
    return record.read_text().split("\n")[1:] if record.is_file() else []


def record_source(home, source, link_dirs=()):
    record = home / SOURCE_RECORD
    text = "\n".join([str(source), *[d for d in link_dirs if d]]) + "\n"
    if record.is_file() and record.read_text() == text:
        return
    record.parent.mkdir(parents=True, exist_ok=True)
    temporary = record.with_name(record.name + ".agent-setup-" + uuid.uuid4().hex)
    try:
        temporary.write_text(text)
        temporary.replace(record)
    finally:
        if temporary.exists():
            temporary.unlink()
    print(f"recorded source {source} in {record}")


def links(source, home, codex_home=None, grok_home=None, link_dirs=()):
    core = source / "AGENTS.md"
    targets = {
        home / "AGENTS.md": core,
        (codex_home or home / ".codex") / "AGENTS.md": core,
        home / ".claude/CLAUDE.md": core,
        (grok_home or home / ".grok") / "rules/global-agents.md": core,
        home / ".gemini/GEMINI.md": core,
    }
    for name in link_dirs:  # optional folders the rules refer to, e.g. ~/my-notes -> source/my-notes
        if name and "/" not in name and (source / name).is_dir():
            targets[home / name] = source / name
    return targets


def install(source, home, codex_home=None, grok_home=None, link_dirs=(), skip_conflicts=False):
    targets = links(source, home, codex_home, grok_home, link_dirs)
    if skip_conflicts:  # setup: link what is free and name the rest; never touch a file that is there
        for alias in [a for a, t in targets.items() if (a.exists() or a.is_symlink())
                      and not (a.is_symlink() and a.resolve() == t.resolve())]:
            print(f"kept {alias}: a file is already there; move it aside and run again to link it", file=sys.stderr)
            del targets[alias]
    # Detect conflicts for the whole operation before creating any files.
    for alias, target in targets.items():
        for parent in alias.parents:
            if (parent.exists() or parent.is_symlink()) and not parent.is_dir():
                raise ValueError(f"conflict: parent path is not a directory: {parent}")
        if not target.exists():
            raise ValueError(f"missing source: {target}")
        if alias.is_symlink():
            resolved = alias.resolve()
            if resolved == target.resolve():
                continue
        if alias.exists() or alias.is_symlink():
            raise ValueError(f"conflict: {alias}; inspect and reconcile it manually")
    failures = []
    for alias, target in targets.items():
        if alias.is_symlink() and alias.resolve() == target.resolve():
            continue
        try:
            alias.parent.mkdir(parents=True, exist_ok=True)
            # Resolve macOS /var aliases before computing relative links.
            alias.symlink_to(os.path.relpath(target.resolve(), alias.parent.resolve()))
            print(f"linked {alias}")
        except OSError as error:
            message = f"cannot install {alias}: {error}"
            failures.append(message)
            print(message, file=sys.stderr)
    return failures


def active_markdown(text):
    """Ignore examples and comments when detecting existing connections."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    lines = []
    fence = None
    for line in text.splitlines():
        match = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if match:
            token = match.group(1)
            if fence is None:
                fence = token
            elif (token[0] == fence[0] and len(token) >= len(fence)
                  and not line[match.end():].strip()):
                fence = None
            continue
        if fence is None:
            lines.append(line)
    if fence is not None:
        raise ValueError("conflict: unclosed Markdown fence; review instruction file before connecting")
    active = "\n".join(lines)
    if "<!--" in active:
        raise ValueError("conflict: unclosed Markdown comment; review instruction file before connecting")
    return active


def existing_routing(text):
    active = active_markdown(text)
    if ROUTER in active:
        return "already points at the router skill"
    if all(re.search(rf"(?<![\w-]){command}(?![\w-])", active)
           for command in ("agentic-run", "agentic-media")):
        return "already routes to local tools"
    return None


def connect_existing(name, content):
    text = content.decode("utf-8-sig")
    newline = "\r\n" if b"\r\n" in content else "\n"
    active = active_markdown(text)
    if name == "AGENTS.md":
        for paragraph in re.split(r"\n\s*\n", active):
            if (re.search(r"(?:~/|\$HOME/)AGENTS\.md", paragraph) and
                    re.search(r"\b(read|follow|load|apply|consult|import)\b", paragraph, re.I)):
                if re.search(r"\b(?:never|do not|don't|must not)\s+"
                             r"(?:read|follow|load|apply|consult|import)\b", paragraph, re.I):
                    raise ValueError("conflict: existing global-rule prohibition requires manual review")
                return content
        separator = newline if content.endswith(newline.encode()) else newline * 2
        return content + separator.encode() + SHARED_CONNECTION.replace("\n", newline).encode()
    if re.search(r"^\s*@(?:\./)?AGENTS\.md\s*$", active, re.M):
        return content
    directive = "@AGENTS.md" if name == "CLAUDE.md" else "@./AGENTS.md"
    prefix = (directive + newline * 2).encode()
    if content.startswith(b"\xef\xbb\xbf"):
        return content[:3] + prefix + content[3:]
    return prefix + content


def init_project(root, project):
    if not project.is_dir():
        raise ValueError(f"project directory does not exist: {project}")
    sources = {name: (root / TEMPLATES / name).read_bytes()
               for name in PROJECT_FILES}
    planned = []
    for name, content in sources.items():
        destination = project / name
        if destination.is_symlink() or (destination.exists() and not destination.is_file()):
            raise ValueError(f"conflict: {destination}; inspect non-regular instruction file manually")
        original = destination.read_bytes() if destination.exists() else None
        updated = connect_existing(name, original) if original is not None else content
        if original != updated and original is not None and not destination.stat().st_mode & 0o222:
            raise ValueError(f"conflict: instruction file is read-only: {destination}")
        planned.append((destination, original, updated))
    for destination, original, content in planned:
        if original == content:
            print(f"unchanged {destination}")
        elif original is None:
            with destination.open("xb") as stream:
                stream.write(content)
            print(f"created {destination}")
        else:
            # Preserve permission bits and replace complete contents atomically.
            temporary = destination.with_name(destination.name + ".agent-setup-" + uuid.uuid4().hex)
            try:
                with temporary.open("xb") as stream:
                    stream.write(content)
                    os.fchmod(stream.fileno(), destination.stat().st_mode & 0o777)
                if destination.is_symlink() or destination.read_bytes() != original:
                    raise ValueError(f"conflict: {destination} changed during initialization; retry after review")
                temporary.replace(destination)
            finally:
                if temporary.exists():
                    temporary.unlink()
            print(f"connected {destination}")


# ---- rules: one marked block in each agent's global rules file ------------------------------
BLOCK_VERSION = 1
BEGIN = re.compile(r"<!-- local-agent-tools:begin v(\d+) sha=([0-9a-f]{12})(?: gap=(\d))? -->\r?\n")
END = "<!-- local-agent-tools:end -->"
ROUTER = "local-agent-tools/SKILL.md"


def block_text(root=ROOT, gap=0):
    """The block; gap = blank-line separators added before it, so removal restores exact bytes."""
    body = (root / "rules/local-agent-tools.md").read_text().strip() + "\n"
    digest = hashlib.sha256(body.encode()).hexdigest()[:12]
    mark = f" gap={gap}" if gap else ""
    return f"<!-- local-agent-tools:begin v{BLOCK_VERSION} sha={digest}{mark} -->\n{body}{END}\n"


def find_block(text):
    """(start, end, version, edited) of our block, or None. start includes the recorded gap."""
    match = BEGIN.search(text)
    if not match:
        return None
    end = text.find(END, match.end())
    if end < 0:
        raise ValueError("conflict: unterminated local-agent-tools block; fix it by hand")
    end += len(END)
    if text[end:end + 2] == "\r\n":
        end += 2
    elif text[end:end + 1] == "\n":
        end += 1
    body = text[match.end():text.find(END, match.end())].replace("\r\n", "\n")
    edited = hashlib.sha256(body.encode()).hexdigest()[:12] != match.group(2)
    start = match.start()
    for _ in range(int(match.group(3) or 0)):
        for nl in ("\r\n", "\n"):
            if text[:start].endswith(nl):
                start -= len(nl)
                break
    return start, end, int(match.group(1)), edited


def in_git_checkout(path):
    # A .git folder above the file settles it without git; git covers worktrees and GIT_DIR setups.
    # Checking the folders first means a git error or timeout cannot quietly unprotect a file.
    if any((parent / ".git").exists() for parent in path.parents):
        return True
    try:
        out = subprocess.run(["git", "-C", str(path.parent), "rev-parse", "--is-inside-work-tree"],
                             capture_output=True, text=True, timeout=10)
        return out.returncode == 0 and out.stdout.strip() == "true"
    except subprocess.TimeoutExpired:
        return True  # cannot tell: treat it as shared, which only means preview-only
    except OSError:
        return False  # no git at all, and no .git folder above it


def rules_targets(home, names=None):
    """Global rules files of present harnesses, deduplicated by their real path."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import harnesses
    seen, targets = {}, []
    for entry in harnesses.present(home):
        if not entry.get("rules") or (names and entry["name"] not in names):
            continue
        path = harnesses.harness_home(entry, home) / entry["rules"]
        real = path.resolve() if path.exists() or path.is_symlink() else path
        if real in seen:
            seen[real]["harnesses"].append(entry["name"])
            continue
        seen[real] = {"path": path, "real": real, "harnesses": [entry["name"]]}
        targets.append(seen[real])
    return targets


def plan_rules(home, names=None, include_linked=False, remove=False, root=ROOT):
    wanted = block_text(root)
    plans = []
    for target in rules_targets(home, names):
        path, real = target["path"], target["real"]
        item = {"file": str(path), "harnesses": target["harnesses"]}
        if real != path:
            item["resolves_to"] = str(real)
        exists = real.is_file()
        raw = real.read_bytes() if exists else None
        item["digest"] = hashlib.sha256(raw).hexdigest() if exists else None  # apply refuses if this changes
        text = raw.decode("utf-8-sig") if exists else ""
        newline = "\r\n" if "\r\n" in text else "\n"
        found = find_block(text) if exists else None
        guarded = path.is_symlink() or (exists and in_git_checkout(real))
        item["guarded"] = guarded
        if remove:
            if not found:
                item["action"] = "none"
            elif found[3]:
                item["action"], item["reason"] = "skip", "block edited by hand; remove it yourself"
            else:
                item["action"], item["new"] = "remove", text[:found[0]] + text[found[1]:]
        elif found and found[2] == BLOCK_VERSION and not found[3] and \
                text[found[0]:found[1]].replace("\r\n", "\n").strip("\n") == \
                block_text(root, int(BEGIN.search(text).group(3) or 0)).strip("\n"):
            item["action"] = "unchanged"
        elif found and found[3]:
            item["action"], item["reason"] = "skip", "block edited by hand; left as is"
        elif found:
            gap = BEGIN.search(text).group(3) or "0"
            block = block_text(root, int(gap))
            sep = newline * int(gap)
            item["action"] = "update"
            item["new"] = text[:found[0]] + sep + block.replace("\n", newline) + text[found[1]:]
        elif reason := existing_routing(text):
            item["action"], item["reason"] = "skip", reason
        elif not exists:
            item["action"], item["new"] = "create", wanted
        else:
            sep = "" if not text or text.endswith(newline * 2) else newline if text.endswith(newline) else newline * 2
            block = block_text(root, sep.count("\n"))
            item["action"], item["new"] = "append", text + sep + block.replace("\n", newline)
        if item["action"] in ("append", "update", "remove", "create") and guarded and not include_linked:
            item["reason"] = ("symlink or file in a git checkout: preview only; rerun with "
                              "--include-linked to change it (review the diff in that repo)")
            item["action"] = "preview-" + item["action"]
        plans.append(item)
    return plans


def backup_root(home=None):
    """Private folder for rules-file backups, never beside the file: a backup next to a rules file
    in a git checkout is one `git add -A` away from being committed."""
    return (home or Path.home()) / ".local/state/local-agent-tools/rules-backups"


def apply_rules(plans, stamp=None, home=None):
    """Write planned changes. Every target must still be byte-identical to what was planned (or
    still absent); otherwise nothing is written and the caller is told to preview again."""
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    todo = [i for i in plans if i["action"] in ("append", "update", "remove", "create")]
    for item in todo:
        real = Path(item.get("resolves_to") or item["file"])
        now = hashlib.sha256(real.read_bytes()).hexdigest() if real.is_file() else None
        if now != item.get("digest"):
            raise ValueError(f"conflict: {real} changed since it was previewed; nothing written, run again")
    done = []
    for item in todo:
        real = Path(item.get("resolves_to") or item["file"])
        real.parent.mkdir(parents=True, exist_ok=True)
        data = item["new"].encode()
        if real.exists():
            original = real.read_bytes()
            if hashlib.sha256(original).hexdigest() != item.get("digest"):
                raise ValueError(f"conflict: {real} changed while updating; it was left as is, run again")
            # Mirror the file's absolute path under one folder per run: .../<stamp>/<home without leading slash>/.claude/CLAUDE.md
            base, n = backup_root(home) / stamp, 1
            while (base / real.relative_to(real.anchor)).exists():
                n += 1
                base = backup_root(home) / f"{stamp}-{n}"
            backup = base / real.relative_to(real.anchor)
            backup_root(home).parent.mkdir(parents=True, exist_ok=True)
            for folder in reversed([backup.parent, *backup.parent.parents]):  # new folders: owner only
                if not folder.exists() and folder.is_relative_to(backup_root(home).parent):
                    folder.mkdir(mode=0o700)
            # Private from the first byte: the umask can only narrow 0o600, never widen it.
            fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(original)
            item["backup"] = str(backup)
            if original.startswith(b"\xef\xbb\xbf"):
                data = b"\xef\xbb\xbf" + data
            temporary = real.with_name(real.name + ".agent-setup-" + uuid.uuid4().hex)
            try:
                # Private while it is being written; it takes the original's mode only when complete.
                fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    stream.write(data)
                    stream.flush()
                    os.fchmod(stream.fileno(), real.stat().st_mode & 0o777)
                if real.read_bytes() != original:
                    raise ValueError(f"conflict: {real} changed while updating; retry")
                temporary.replace(real)
            finally:
                if temporary.exists():
                    temporary.unlink()
        else:
            with real.open("xb") as stream:
                stream.write(data)
        done.append(item)
    return done


def plan_id(plans):
    """Fingerprint of what a preview showed: every file, its target, the agents using it, whether it
    is shared (symlink or git checkout), its bytes and the proposed text. A shared file the user then
    opts into (preview-append -> append) keeps the same id; a file that stops being shared does not."""
    rows = sorted((i["file"], i.get("resolves_to"), sorted(i.get("harnesses", [])), bool(i.get("guarded")),
                   i["action"][len("preview-"):] if i["action"].startswith("preview-") else i["action"],
                   i.get("digest"), hashlib.sha256(i["new"].encode()).hexdigest() if "new" in i else None)
                  for i in plans)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]


def rules_command(args, home):
    plans = plan_rules(home, args.harness, args.include_linked, args.remove)
    current = plan_id(plans)
    if args.apply and args.expect_plan and args.expect_plan != current:
        raise ValueError("the agent instructions files changed after you reviewed them (a file was edited, "
                         "added or now points elsewhere); nothing was written. Run setup again to see the new list.")
    if args.apply:
        apply_rules(plans, home=home)
    for item in plans:
        item.pop("new", None)
        item.pop("digest", None)
    if args.json:
        print(json.dumps({"applied": bool(args.apply), "plan_id": current, "files": plans}, indent=2))
    else:
        if not plans:
            print("No agent rules files found (no supported agent folder in your home).")
        for item in plans:
            where = f" -> {item['resolves_to']}" if "resolves_to" in item else ""
            note = f" ({item['reason']})" if "reason" in item else ""
            saved = f" backup {item['backup']}" if "backup" in item else ""
            print(f"{item['action']:>16}  {item['file']}{where} [{', '.join(item['harnesses'])}]{note}{saved}")
        pending = [i["action"] for i in plans if i["action"].removeprefix("preview-") in ("append", "update", "remove", "create")]
        if pending and not args.apply:
            linked = " --include-linked" if any(a.startswith("preview-") for a in pending) else ""
            print("Preview only. Apply with: agent-setup rules" + (" --remove" if args.remove else "")
                  + linked + " --apply")
        if args.apply and not args.remove:
            print("Undo with: agent-setup rules --remove --apply (backups are in ~/.local/state/local-agent-tools/rules-backups).")
    return 0


def links_plan(home, codex_home=None, grok_home=None, environ=os.environ):
    """What `install` would link from the recorded rules folder, for setup to show and apply.
    No configured source is not an error: most people use the rules block instead."""
    try:
        source = resolve_source(None, home, environ)
    except ValueError as error:
        configured = bool(environ.get("AGENT_SETUP_SOURCE")) or (home / SOURCE_RECORD).is_file()
        return {"source": None, "error": str(error) if configured else None, "missing": [], "conflicts": [], "linked": 0}
    plan = {"source": str(source), "error": None, "missing": [], "conflicts": [], "linked": 0}
    for alias, target in links(source, home, codex_home, grok_home, recorded_link_dirs(home)).items():
        if alias.is_symlink() and alias.resolve() == target.resolve():
            plan["linked"] += 1
        elif alias.exists() or alias.is_symlink():
            plan["conflicts"].append(str(alias))
        elif target.exists():
            plan["missing"].append(str(alias))
    return plan


def check(source, home, codex_home=None, grok_home=None, link_dirs=()):
    failures = []
    for alias, target in links(source, home, codex_home, grok_home, link_dirs).items():
        if not alias.is_symlink() or not target.exists() or alias.resolve() != target.resolve():
            failures.append(f"missing or conflicting link: {alias}")
    for name in ("rg", "jq", "git", "python3"):
        executable = shutil.which(name)
        if executable:
            print(f"tool {name}: {executable}")
        else:
            failures.append(f"missing tool on this process's PATH: {name}")
    # Claude Code also loads ~/CLAUDE.md for sessions under home, duplicating the core.
    duplicate = home / "CLAUDE.md"
    if duplicate.exists() or duplicate.is_symlink():
        try:
            duplicate.read_bytes().decode("utf-8")
            print(f"warning: {duplicate} duplicates ~/.claude/CLAUDE.md for sessions under home; "
                  "remove it unless intended", file=sys.stderr)
        except (OSError, UnicodeDecodeError):
            failures.append(f"not a readable text file (Finder alias?): {duplicate}; "
                            "Claude Code cannot follow it, remove it")
    # Rules reach every agent through these links; skills must also sit in a folder each harness reads.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import harnesses
    except ImportError:
        print("warning: harnesses.py missing next to agent_setup.py; skill visibility not checked", file=sys.stderr)
    else:
        lines, missing = harnesses.report(home)
        for line in lines:
            print(line)
        failures += missing
    # Claude Code loads ~/AGENTS.md for sessions under home as well as ~/.claude/CLAUDE.md.
    settings = home / ".claude/settings.json"
    if (home / "AGENTS.md").exists() and (home / ".claude/CLAUDE.md").exists() and settings.is_file():
        try:
            excludes = json.loads(settings.read_text()).get("claudeMdExcludes") or []
        except (OSError, ValueError):
            excludes = []
        if str(home / "AGENTS.md") not in excludes:
            print(f"warning: Claude Code loads the shared rules twice; add {home / 'AGENTS.md'} "
                  f"to claudeMdExcludes in {settings}", file=sys.stderr)
    for directory in (codex_home or home / ".codex",):
        if (directory / "AGENTS.override.md").exists():
            failures.append(f"override may shadow shared rules: {directory / 'AGENTS.override.md'}")
    for failure in failures:
        print(failure, file=sys.stderr)
    print("Configuration check failed." if failures else
          "Global links and required tools verified; runtime instruction loading is not tested.")
    return 1 if failures else 0


GUARD_MATCHER = "^Read$"


def _guard_entries(data):
    return (data.get("hooks") or {}).get("PreToolUse") or []


def guard_plan(home, command, remove=False):
    """Whether Claude Code's user settings run agentic-guard before Read, and what setup would do:
    add | remove | unchanged | skip (with a reason). Linked or invalid settings files are left alone."""
    settings = home / ".claude/settings.json"
    plan = {"file": str(settings), "command": str(command), "action": "remove" if remove else "add", "reason": None}
    if not (home / ".claude").is_dir():
        return {**plan, "action": "skip" if not remove else "unchanged", "reason": "Claude Code is not set up"}
    if settings.is_symlink():
        return {**plan, "action": "skip", "reason": "shared file (a link), left alone; change the hook there yourself"}
    data = {}
    if settings.exists():
        try:
            data = json.loads(settings.read_text() or "{}")
        except ValueError:
            return {**plan, "action": "skip", "reason": "not valid JSON, left alone"}
    present = any("agentic-guard" in str(h.get("command", "")) for e in _guard_entries(data) for h in e.get("hooks", []))
    if present != remove:
        plan["action"] = "unchanged"
    return plan


def _write_settings(home, settings, original, data, plan, stamp=None):
    """Replace one JSON settings file, keeping a private backup first."""
    if original is not None:  # same private, per-run backup layout as the rules files
        backup = backup_root(home) / (stamp or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]) / settings.relative_to(settings.anchor)
        backup.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(original)
        plan["backup"] = str(backup)
    temporary = settings.with_name(settings.name + ".agent-setup-" + uuid.uuid4().hex)
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    if original is not None:
        os.chmod(temporary, settings.stat().st_mode & 0o777)
    os.replace(temporary, settings)


def apply_guard(home, command, remove=False, stamp=None):
    """Add (or remove) the Read hook in ~/.claude/settings.json, keeping a private backup first."""
    plan = guard_plan(home, command, remove)
    if plan["action"] not in ("add", "remove"):
        return plan
    settings = Path(plan["file"])
    original = settings.read_bytes() if settings.exists() else None
    data = json.loads(original or b"{}")
    if remove:
        kept = []
        for entry in _guard_entries(data):
            hooks = [h for h in entry.get("hooks", []) if "agentic-guard" not in str(h.get("command", ""))]
            if hooks:
                kept.append({**entry, "hooks": hooks})
        data.setdefault("hooks", {})["PreToolUse"] = kept
        if not kept:
            del data["hooks"]["PreToolUse"]
        if not data["hooks"]:
            del data["hooks"]
    else:
        data.setdefault("hooks", {}).setdefault("PreToolUse", []).append(
            {"matcher": GUARD_MATCHER, "hooks": [{"type": "command", "command": str(command)}]})
    _write_settings(home, settings, original, data, plan, stamp)
    plan["action"] = "removed" if remove else "added"
    return plan


HANDOFF = "agentic-handoff"


def handoff_setup(home, command, open_with=None, remove=False, apply=False, stamp=None, codex_home=None):
    """The idle-handoff hooks (bin/agentic_handoff.py) of Claude Code and Codex: what setup would do per file, or did with apply.
    Linked or invalid files are left alone. Codex cannot be woken by a hook, so it gets the prompt hook only."""
    quoted = shlex.quote(str(command))
    timer = {"type": "command", "command": f"{quoted} wait", "timeout": 3600, "asyncRewake": True}
    plans = []
    for settings in (home / ".claude/settings.json", (codex_home or home / ".codex") / "hooks.json"):
        plan = {"file": str(settings), "action": "unchanged", "reason": None}
        plans.append(plan)
        if not settings.parent.is_dir():
            plan["reason"] = "not set up"
            continue
        if settings.is_symlink():
            plan.update(action="skip", reason="shared file (a link), left alone; change the hooks there yourself")
            continue
        original = settings.read_bytes() if settings.exists() else None
        try:
            data = json.loads(original or b"{}")
            before = json.dumps(data)
            hooks = data.setdefault("hooks", {})
            template = open_with
            for entry in hooks.get("UserPromptSubmit") or []:  # a rerun without --open keeps the command chosen earlier
                for old in entry.get("hooks", []):
                    words = shlex.split(str(old.get("command", ""))) if HANDOFF in str(old.get("command", "")) else []
                    if template is None and "--open" in words[:-1]:
                        template = words[words.index("--open") + 1]
            resume = f"{quoted} resume" + (f" --open {shlex.quote(template)}" if template else "")
            wanted = {"UserPromptSubmit": {"type": "command", "command": resume, "timeout": 15}}
            if settings.parent.name == ".claude":
                wanted.update(Stop=timer, SessionEnd={"type": "command", "command": f"{quoted} end", "timeout": 10})
            for event in ("Stop", "UserPromptSubmit", "SessionEnd"):
                kept = []
                for entry in hooks.get(event) or []:
                    others = [h for h in entry.get("hooks", []) if HANDOFF not in str(h.get("command", ""))]
                    if others or not entry.get("hooks"):
                        kept.append({**entry, "hooks": others} if entry.get("hooks") else entry)
                if not remove and event in wanted:
                    kept.append({"hooks": [wanted[event]]})
                if kept:
                    hooks[event] = kept
                else:
                    hooks.pop(event, None)
            if not hooks:
                del data["hooks"]
        except (ValueError, AttributeError, TypeError):
            plan.update(action="skip", reason="not valid settings, left alone")
            continue
        if json.dumps(data) != before:
            plan["action"] = "remove" if remove else "add"
            if apply:
                _write_settings(home, settings, original, data, plan, stamp)
                plan["action"] = "removed" if remove else "added"
    return plans


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("install", "create missing global aliases; preserve unknown content"),
                       ("check", "check aliases, overrides and local tool availability")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--source", type=Path, help="folder with your shared AGENTS.md "
                             "(default: $AGENT_SETUP_SOURCE, then ~/.config/agent-setup/source)")
        if name == "install":
            command.add_argument("--skip-conflicts", action="store_true",
                                 help="link what is free and report files already in the way")
        command.add_argument("--link-dir", action="append", default=None, metavar="NAME",
                             help="also link ~/NAME to DIR/NAME (repeatable; remembered)")
    rules = commands.add_parser("rules", help="add (or with --remove, take out) the local-agent-tools "
                                "block in each agent's global rules file; preview unless --apply")
    rules.add_argument("--apply", action="store_true", help="write the changes (backups kept)")
    rules.add_argument("--remove", action="store_true", help="remove an unedited block")
    rules.add_argument("--harness", action="append", help="limit to these agents (codex, claude, ...)")
    rules.add_argument("--include-linked", action="store_true",
                       help="also change symlinked rules files and files inside git checkouts")
    rules.add_argument("--json", action="store_true")
    rules.add_argument("--expect-plan", metavar="ID",
                       help="with --apply: write only if the plan still matches this plan_id from a preview")
    guard = commands.add_parser("guard", help="run agentic-guard before Claude Code reads a file (stops whole "
                                "PDFs, videos and huge files); preview unless --apply")
    guard.add_argument("--apply", action="store_true", help="write the change (backup kept)")
    guard.add_argument("--remove", action="store_true", help="take the hook out")
    guard.add_argument("--json", action="store_true")
    guard.add_argument("--guard-command", type=Path, default=None, help="default ~/.local/bin/agentic-guard")
    handoff = commands.add_parser("handoff", help="ask large idle sessions for a handoff before their prompt cache expires, and "
                                  "offer a fresh start afterwards (Claude Code, Codex); preview unless --apply")
    handoff.add_argument("--apply", action="store_true", help="write the change (backup kept)")
    handoff.add_argument("--remove", action="store_true", help="take the hooks out")
    handoff.add_argument("--open", metavar="TEMPLATE", help="command that starts the fresh session; see agentic-handoff resume --help")
    plan = commands.add_parser("links-plan", help="JSON: which shared-rules links install would add "
                               "and which files are in the way")
    init = commands.add_parser("init", help="connect existing rules or initialize a project (default: current directory)")
    init.add_argument("project", type=Path, nargs="?", default=Path("."))
    args = parser.parse_args()
    home = Path.home()
    codex_home = Path(os.environ.get("CODEX_HOME", str(home / ".codex"))).expanduser().resolve()
    grok_home = Path(os.environ.get("GROK_HOME", str(home / ".grok"))).expanduser().resolve()
    try:
        if args.command == "rules":
            return rules_command(args, home)
        if args.command == "guard":
            command = args.guard_command or home / ".local/bin/agentic-guard"
            result = (apply_guard if args.apply else guard_plan)(home, command, args.remove)
            print(json.dumps(result) if args.json else f"{result['action']}: {result['file']}"
                  + (f" ({result['reason']})" if result.get("reason") else ""))
            return 0
        if args.command == "handoff":
            for result in handoff_setup(home, home / ".local/bin/agentic-handoff", args.open, args.remove, args.apply,
                                        codex_home=codex_home):
                print(f"{result['action']}: {result['file']}" + (f" ({result['reason']})" if result["reason"] else ""))
            return 0
        if args.command == "links-plan":
            print(json.dumps(links_plan(home, codex_home, grok_home)))
            return 0
        link_dirs = args.link_dir if getattr(args, "link_dir", None) is not None else recorded_link_dirs(home)
        if args.command == "install":
            source = resolve_source(args.source, home)
            failures = install(source, home, codex_home, grok_home, link_dirs, args.skip_conflicts)
            record_source(home, source, link_dirs)
            return 1 if failures else 0
        elif args.command == "check":
            return check(resolve_source(args.source, home), home, codex_home, grok_home, link_dirs)
        else:
            init_project(ROOT, args.project.expanduser().resolve())
    except (OSError, ValueError) as error:
        print(f"agent-setup: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    import python_floor
    python_floor.ensure()
    sys.exit(main())

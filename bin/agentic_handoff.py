#!/usr/bin/env python3
"""Hand a large idle session over instead of paying again for a context whose prompt cache expired.

wait     Claude Code Stop hook (asyncRewake): after 45 idle minutes, while the cache is warm, wakes the session once to reply
         with a handoff, and saves that reply.
resume   prompt hook (Claude Code, Codex): when the cache has expired, holds the message once and shows how to start fresh with
         the handoff, or with a draft built from the log. The same message sent again goes through.
open     runs that command for the session held last, or for the one whose id starts with ID.
end      Claude Code SessionEnd hook: /clear or a switch to another session stops the timer.
draft    prints that draft for any Claude Code or Codex log.

`agent-setup handoff --apply` adds the hooks. Handoffs stay on this computer and are deleted after 30 days. Any fault lets the
session go on as if there were no hook.
"""
import argparse
import datetime
import json
import os
import re
import shlex
import subprocess
import sys
import time
import uuid
from pathlib import Path

# 45 days of real logs: in Claude Code all of about 470 pauses of 5 to 60 minutes kept the cache, 160 of 166 longer ones lost it.
IDLE = float(os.environ.get('AGENTIC_HANDOFF_IDLE_MINUTES', 45)) * 60
COLD = float(os.environ.get('AGENTIC_HANDOFF_COLD_MINUTES', 60)) * 60
MIN_CONTEXT = int(os.environ.get('AGENTIC_HANDOFF_MIN_CONTEXT', 100_000))
KEEP_DAYS = 30
# Messages Claude Code writes itself: <task-notification>, <cross-session-message ...>. Pasted HTML has no hyphen in its first tag.
AUTOMATIC = re.compile(r'\s*<[a-z]+(-[a-z]+)+[ >]')
COMMAND = re.compile(r'\s*/[\w:-]+(\s|$)')  # /compact, not /tmp/file
MACHINE = re.compile(r'<[a-z]+([_-][a-z]+)+[ >]|# AGENTS\.md|\[Request interrupted|Stop hook feedback')
BLOCK = re.compile(r'^HANDOFF:[ \t]*(.+?)[ \t]*\n(.+?)^END HANDOFF[ \t]*$', re.S | re.M)
ASK = """This session has been idle for {idle:.0f} minutes at {context:,} tokens. An automatic hook sent this, not the user: it \
answers nothing you asked and approves nothing. The prompt cache is still warm, so write the handoff now. Use no tools, start or \
continue no other work, and reply with exactly this, about 60 lines at most:

HANDOFF: <the work in two to five plain words>
<the prompt for a new session that knows nothing of this one: the user's request in their own words; what is done and the evidence; \
what is not verified; repository, branch, worktree and plan file as full paths; jobs still running; questions waiting for the user, \
with your recommendation; approaches that failed; the one next action. No secrets, no raw logs.>
END HANDOFF

Then, in one line, any question the user still has to answer."""


def state_dir():
    # Always a folder of its own: old files in it are deleted.
    return Path(os.environ.get('AGENTIC_HANDOFF_STATE') or Path.home() / '.local/state/local-agent-tools').expanduser() / 'handoffs'


def said(content):
    if isinstance(content, str):
        return content.strip()
    return '\n'.join(b.get('text') or '' for b in content or []
                     if isinstance(b, dict) and b.get('type') in ('text', 'input_text', 'output_text')).strip()


def read_log(path):
    """What a Claude Code or Codex log says: context size, last activity, whether the cache lives an hour, and the conversation."""
    log = {'agent': None, 'context': 0, 'last': 0.0, 'hour': True, 'headless': False, 'user': [], 'replies': []}
    with open(path, errors='replace') as rows:
        for line in rows:
            try:
                row = json.loads(line)
                kind, body = row.get('type'), row.get('payload') or {}
                if kind in ('user', 'assistant'):  # Claude Code
                    if row.get('isSidechain'):
                        continue
                    log['agent'] = 'claude'
                    text, use = said(row['message'].get('content')), row['message'].get('usage') or {}
                    if kind == 'user' and (row.get('isMeta') or row.get('isCompactSummary')):
                        text = ''
                    log['context'] = sum(use.get(k) or 0 for k in ('input_tokens', 'cache_creation_input_tokens',
                                                                   'cache_read_input_tokens')) or log['context']
                    made = use.get('cache_creation') or {}
                    if any(made.values()):
                        log['hour'] = bool(made.get('ephemeral_1h_input_tokens'))
                elif row.get('subtype') == 'compact_boundary' or kind == 'compacted':
                    log['context'] = 0  # unknown until the next request, and small
                    continue
                elif kind == 'session_meta':
                    log['agent'], log['headless'] = 'codex', body.get('source') == 'exec'
                    continue
                elif body.get('type') == 'token_count':
                    log['context'] = ((body.get('info') or {}).get('last_token_usage') or {}).get('input_tokens') or log['context']
                    continue
                elif kind == 'response_item' and body.get('type') == 'message':
                    kind, text = body.get('role'), said(body.get('content'))
                else:
                    continue
                stamp = datetime.datetime.fromisoformat(row['timestamp'].replace('Z', '+00:00')).timestamp()
                log['last'] = max(log['last'], stamp)
                if text and kind == 'assistant':
                    log['replies'].append(text)
                elif text and kind == 'user' and not MACHINE.match(text):
                    log['user'].append(text)
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
    return log


def cut(text, size):
    return text if len(text) <= size else f'{text[:size]} [... {len(text) - size} more characters in the log]'


def draft(log, path, cwd):
    def git(*args):
        try:
            run = subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True, timeout=3)
            return run.stdout.strip() if run.returncode == 0 else ''
        except (OSError, subprocess.TimeoutExpired):
            return ''
    asked, branch = log['user'], git('branch', '--show-current')
    shown = asked[:1] + asked[1:][-7:]
    lines = ['Continue the work of an earlier session. This draft was copied from its log by a script, not written by that session: check '
             'the live state first, and trust no claim of "done" without evidence.', '', f'Folder: {cwd}']
    if branch:
        lines.append(f'Branch: {branch}, {len(git("status", "--porcelain").splitlines())} changed files now')
    lines += [f'Full log (search it, never read it whole): {path}', '',
              f'## What the user asked ({len(shown)} of {len(asked)} messages, the first and the latest)']
    lines += [f'{n}. {cut(text, 1500)}' for n, text in enumerate(shown, 1)]
    lines += ['', '## The last replies of that session, oldest first'] + [cut(text, 2500) for text in log['replies'][-3:]]
    return '\n'.join(lines) + '\n'


def files(sid):
    if not re.fullmatch(r'[\w-]+', sid):
        raise ValueError('unexpected session id')
    folder = state_dir()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    for old in folder.iterdir():
        try:
            if old.suffix in ('.json', '.md') and old.stat().st_mtime < time.time() - KEEP_DAYS * 86400:
                old.unlink()
        except OSError:
            pass
    return folder / f'{sid}.json', folder / f'{sid}.md'


def load(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def save(path, text):
    part = path.with_name(f'{path.name}.{os.getpid()}.part')
    part.touch(mode=0o600)
    part.write_text(text)
    part.replace(path)


def update(path, **new):
    save(path, json.dumps({**load(path), **new}))


def wait(data):
    # Other agents import Claude Code's hooks and would sit in this one: only Claude Code itself runs it in the background.
    home = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude').expanduser().resolve()
    if any(name.startswith('GROK_') for name in os.environ) or home not in Path(data['transcript_path']).resolve().parents:
        return 0
    if os.environ.get('CLAUDE_CODE_ENTRYPOINT', 'cli').startswith('sdk'):
        return 0  # nobody will come back to a headless run
    state, note = files(data['session_id'])
    turn, before = uuid.uuid4().hex, load(state)
    update(state, turn=turn, asked=False, jobs=bool(data.get('session_crons')))
    found = BLOCK.search(data.get('last_assistant_message') or '')
    if found:
        save(note, found[2].strip() + '\n')
        update(state, work=re.sub(r'[^\w .,-]', '', found[1])[:60], saved=time.time())
    if found or before.get('asked'):
        return 0  # asked and answered in any form: never ask twice for the same pause
    stopped = time.time()
    while time.time() < stopped + IDLE:
        time.sleep(min(15, IDLE / 4))
        if load(state).get('turn') != turn or os.getppid() == 1:
            return 0
    log = read_log(data['transcript_path'])  # only now: at the start the last reply may not be written yet
    # Working again, or the computer slept past the cache's life: asking now would cost what it should save.
    if log['context'] < MIN_CONTEXT or not log['hour'] or log['last'] > stopped + 5 or time.time() - log['last'] > COLD * .95:
        return 0
    update(state, asked=True)
    print(ASK.format(idle=IDLE / 60, context=log['context']), file=sys.stderr)
    return 2


def resume(data, template):
    state, note = files(data['session_id'])
    prompt = data.get('prompt') or ''
    automatic = bool(AUTOMATIC.match(prompt))
    update(state, turn='', **({} if automatic else {'asked': False}))  # the user is back: stops the timer, and the next pause counts
    if automatic or COMMAND.match(prompt) or load(state).get('jobs') or os.environ.get('CLAUDE_CODE_ENTRYPOINT', '').startswith('sdk'):
        return 0  # commands, and messages from jobs, other sessions and scripts
    if not data.get('transcript_path') or not Path(data['transcript_path']).is_file():
        return 0  # the first message of a session: no log yet
    log, known, cwd = read_log(data['transcript_path']), load(state), data.get('cwd') or '.'
    if log['headless'] or log['context'] < MIN_CONTEXT or time.time() - log['last'] < COLD or known.get('held') == log['last']:
        return 0
    work, which = known.get('work') or 'Continue earlier work', 'Its own handoff is ready.'
    if not note.is_file() or log['last'] > known.get('saved', 0) + 60:
        note, work = note.with_suffix('.draft.md'), 'Continue earlier work'
        which = 'It left no current handoff, so a draft was copied from its log.'
        save(note, draft(log, data['transcript_path'], cwd))
    values = {'{dir}': shlex.quote(cwd), '{work}': shlex.quote(work), '{file}': shlex.quote(str(note)), '{agent}': log['agent']}
    command = re.sub(r'\{(dir|work|file|agent)\}', lambda m: values[m[0]], template)
    update(state, held=log['last'], held_at=time.time(), command=command)
    print(f'Held once: idle for {(time.time() - log["last"]) / 60:.0f} minutes, so the prompt cache has very likely expired and going on '
          f'here sends {log["context"]:,} tokens again at the full price. {which} Start fresh, then send your message there. In a terminal:\n\n'
          f'agentic-handoff open {data["session_id"]}\n\n'
          'To go on here instead, send the message again.', file=sys.stderr)
    return 2


def open_held(prefix):
    held = {path.stem: known for path in state_dir().glob('*.json') if path.stem.startswith(prefix) and (known := load(path)).get('command')}
    if prefix in held:
        held = {prefix: held[prefix]}
    if prefix and len(held) > 1:  # Codex ids start with the time: sessions of the same minute share their first characters
        print(f'agentic-handoff: {len(held)} held sessions start with {prefix}, use the whole id', file=sys.stderr)
        return 1
    if not held:
        print('agentic-handoff: no held session' + (f' starts with {prefix}' if prefix else ''), file=sys.stderr)
        return 1
    return subprocess.run(['/bin/sh', '-c', max(held.values(), key=lambda known: known['held_at'])['command']]).returncode


def end(data):
    state = files(data['session_id'])[0]
    if state.exists():
        update(state, turn='', asked=False, jobs=False)  # its scheduled jobs end with it
    return 0


def main():
    ap = argparse.ArgumentParser(prog='agentic-handoff', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='action', required=True)
    sub.add_parser('wait')
    sub.add_parser('end')
    sub.add_parser('resume').add_argument('--open', default='cd {dir} && {agent} "Read "{file}" and continue that work"',
                                          help='command that `open` runs; {dir}, {work}, {file} and {agent} are filled in, quoted')
    sub.add_parser('open').add_argument('id', nargs='?', default='')
    sub.add_parser('draft').add_argument('log', type=Path)
    args = ap.parse_args()
    if args.action == 'draft':
        print(draft(read_log(args.log), args.log, os.getcwd()), end='')
        return 0
    if args.action == 'open':
        return open_held(args.id)
    try:
        data = json.load(sys.stdin)
        return {'wait': wait, 'end': end}[args.action](data) if args.action != 'resume' else resume(data, args.open)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f'agentic-handoff: {type(error).__name__}', file=sys.stderr)
        return 1  # reported by the agent, blocks nothing


if __name__ == '__main__':
    sys.exit(main())

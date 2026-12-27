"""The mistakes agents on this machine keep making, each written once.

One JSON file in the folder `agentic-usage state` prints, shared by every agent. A lesson is added only when an agent
confirms a finding (`retro --learn`) or names a mistake itself (`lessons --add`). Seeing it again in another session
raises its count instead of adding a second note. When that session started after the note was written, the note did not
work, so a hook, a script or a test has to stop it.
"""
import contextlib
import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile

HOLDING_AFTER = 3   # sessions in a row without the mistake before its lesson leaves the short list
CLEAN_REQUESTS = 20  # a shorter session says nothing about a habit
SHORT_LIST = 7
SAME_WORDS = 0.5    # share of words in common before a new lesson is questioned as a copy


def load(path):
    """{key: lesson}. A damaged file is an error: writing over it would lose every lesson."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError as error:
        raise ValueError(f"{path} is not readable JSON ({error}); fix or move it, nothing was changed") from None
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not hold lessons; fix or move it, nothing was changed")
    return data


@contextlib.contextmanager
def changing(path):
    """The lessons, saved when the block ends. A lock keeps two sessions from losing each other's change."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # The folder itself is locked: every agent sees the same one, whatever its temporary folder is, and no file is left.
    held = None
    try:
        try:
            import fcntl  # not on Windows, where a folder cannot be opened either: saved without the lock there
            held = os.open(path.parent, os.O_RDONLY)
            fcntl.flock(held, fcntl.LOCK_EX)
        except (ImportError, OSError):
            pass
        lessons = load(path)
        before = copy.deepcopy(lessons)
        yield lessons
        if lessons == before:
            return
        with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=".lessons-", delete=False, encoding="utf-8") as new:
            new.write(json.dumps(lessons, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        os.replace(new.name, path)
    finally:
        if held is not None:
            os.close(held)


def words(text):
    return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 3}


def same_lesson(lessons, text):
    """The key of a lesson in much the same words, else None. Only the agent can tell whether it means the same:
    "never run X" and "run X" share their words."""
    mine = words(text)
    for key, lesson in lessons.items():
        theirs = words(lesson["do"])
        if mine and theirs and len(mine & theirs) / min(len(mine), len(theirs)) >= SAME_WORDS \
                and min(len(mine), len(theirs)) >= 3:
            return key
    return None


def record(lessons, key, text, session, harness, started=""):
    """Add one sighting, in a session that started at STARTED ("" when unknown). Returns new, known (this session
    has it already) or repeated."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    lesson = lessons.setdefault(key, {"do": text, "noted": now, "sessions": {}, "harnesses": [], "clean": [], "guard": ""})
    known, first = session in lesson["sessions"], not lesson["sessions"]
    lesson["sessions"].setdefault(session, (started or "")[:19])
    lesson["harnesses"] = sorted({*lesson["harnesses"], harness} - {""})
    if not known:
        lesson["clean"] = []
    return "known" if known else "new" if first else "repeated"


def note_clean(lessons, session, started, requests, found, checked):
    """A reviewed session without the mistake: one that ran after the note, of findings its log can show."""
    for key, lesson in lessons.items() if requests >= CLEAN_REQUESTS else ():
        if key in checked and key not in found and session not in lesson["sessions"] and session not in lesson["clean"] \
                and (started or "")[:19] > lesson["noted"][:19]:
            lesson["clean"] = (lesson["clean"] + [session])[-HOLDING_AFTER:]


def holding(lesson):
    return len(lesson["clean"]) >= HOLDING_AFTER


def next_step(lesson):
    seen = len(lesson["sessions"])
    if seen < 2:
        return ""
    if lesson["guard"]:
        return f"seen in {seen} sessions, guard: {lesson['guard']}"
    after = sum(start > lesson["noted"][:19] for start in lesson["sessions"].values())
    if after:
        return f"seen in {seen} sessions, {after} after it was noted: the note does not stop it, it needs a guard"
    return f"seen in {seen} sessions"


def short_list(lessons, limit=SHORT_LIST):
    """The lessons to follow now: most repeated first, without those that have held."""
    active = [(k, v) for k, v in lessons.items() if not holding(v)]
    active.sort(key=lambda kv: (len(kv[1]["sessions"]), max(kv[1]["sessions"].values(), default="")), reverse=True)
    return active[:limit]


def lines(lessons, limit=SHORT_LIST):
    shown = short_list(lessons, limit)
    if not shown:
        return ["No lessons to follow yet."]
    out = ["Mistakes agents made on this machine. Do this instead:"]
    for key, lesson in shown:
        step = next_step(lesson)
        out.append(f"- {key}: {lesson['do']}" + (f" ({step})" if step else ""))
    held = sum(holding(v) for v in lessons.values())
    more = len(lessons) - held - len(shown)
    if more > 0 or held:
        out.append(f"({more} more, {held} no longer happening; --json shows all)")
    return out

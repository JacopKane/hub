"""Which prompts Claude Code sends by itself on a schedule, such as a reminder or the next round of /loop.

The hook input of such a prompt looks the same as that of a typed one. But at every reply end Claude Code lists
the chat's scheduled prompts in session_crons. So the dispatcher notes that list at Stop, and at UserPromptSubmit
it marks a prompt that is on it (prompts.SCHEDULED), so no part takes it for the user's words.

A prompt that fires once leaves the list when it fires. When two fire together, the second reaches the chat only
after the reply to the first, so a prompt that left the list stays noted until it arrives, or for KEEP seconds.
A line the user types that equals a prompt still noted counts as scheduled too, since the two cannot be told apart.
A one-time prompt that arrived is done, so the same words in a later prompt are the user's, even when the reply to
the first was stopped and no Stop came.

A transcript does not say which of its prompts came from the schedule, and it keeps them for long. So each prompt that
arrived also gets an entry of its own with "came", one for the same words, and user_words.py does not read those words
there as the user's. It goes OLD seconds after the prompt last arrived.

The files are <state>/scheduled_prompts/<session id>.json. They hold a digest of each prompt and its schedule, never
its text, and its shape, a digest of the words the exit dialog shows for it, so a row there can be matched to its
entry. The schedule and the shape are not in FIELDS, so a file from an older hub without them is still read.
"""
import contextlib
import hashlib
import itertools
import os
import re
import time
import unicodedata

from . import clock, files
from .prompts import LOOP_ROUNDS

FOLDER = "scheduled_prompts"
FIELDS = {"digest", "start", "whole", "once", "arrived", "left"}
SAFE_ID = re.compile(r"[^A-Za-z0-9_-]")
KEEP = 24 * 3600  # a prompt that left the list and never came, such as a deleted one, is dropped after this
OLD = 40 * 24 * 3600  # a chat's file that no hook changed for so long goes, since a schedule ends after 30 days
LISTED_CHARS = 1000  # Claude Code cuts a longer prompt in the list, and says how many characters are left
CUT = re.compile(r"… \[\+(\d+) chars\]\Z")
SHOWN_COLUMNS = 49  # the exit dialog shows a longer prompt's words up to this many screen columns, then "…"
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
ONCE_WHEN = re.compile(r"runs once in \d+[smhd]")


def path_for(session):
    session = SAFE_ID.sub("", str(session or ""))
    return files.state_path(os.path.join(FOLDER, session + ".json")) if session else None


def encoded(text):
    """Two bytes for each character as Claude Code counts them, where an emoji is two."""
    return text.encode("utf-16-le", "surrogatepass")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(listed):
    """What identifies a prompt from the list: the digest of its start, and the sizes in bytes of start and whole.
    The whole size is None for a prompt that is listed in full."""
    cut = CUT.search(listed)
    start = encoded(listed[:cut.start()]) if cut else b""
    if len(start) < 2 * LISTED_CHARS:
        whole = encoded(listed.strip())
        return {"digest": digest(whole), "start": len(whole), "whole": None}
    start_kept = start[:-2]  # the cut can split an emoji, so its last character does not count
    return {"digest": digest(start_kept), "start": len(start_kept), "whole": len(start) + 2 * int(cut.group(1))}


def columns(character):
    """The screen columns of a character: two for a wide one, else one, a combining mark too."""
    return 2 if unicodedata.east_asian_width(character) in ("W", "F") else 1


def shown_words(prompt):
    """The words the exit dialog shows for a listed prompt: all of it when it is SHOWN_COLUMNS + 1 columns wide or
    less, else its whole characters up to SHOWN_COLUMNS columns and "…". None when those words hold a control
    character, such as a line break, or the prompt is a /loop round."""
    cut = CUT.search(prompt)
    text = (prompt[:cut.start()] if cut else prompt).strip()
    if text.startswith(("<<", *LOOP_ROUNDS)):
        return None
    if sum(map(columns, text)) > SHOWN_COLUMNS + 1:
        widths = itertools.accumulate(map(columns, text))
        text = "".join(character for character, _width in
                       itertools.takewhile(lambda pair: pair[1] <= SHOWN_COLUMNS, zip(text, widths))) + "…"
    return None if CONTROL.search(text) else text


def shape_of(prompt):
    shown = shown_words(prompt)
    return None if shown is None else digest(encoded(shown))


def is_prompt(noted, prompt):
    data = encoded(prompt.strip() if noted["whole"] is None else prompt)
    size = noted["start"] if noted["whole"] is None else noted["whole"]
    return len(data) == size and digest(data[:noted["start"]]) == noted["digest"]


def read(path):
    """{schedule id: its fingerprint, with "once", "arrived" and "left"}, or {} for a missing or broken file.
    arrived is the id of the prompt that brought it, and left is when it went off the list. Both start as None."""
    try:
        noted = files.read_json(path, {})
        return {key: entry for key, entry in noted.items() if FIELDS <= set(entry)}
    except (ValueError, TypeError, AttributeError):
        return {}


def save(path, noted):
    if noted:
        files.write_json(path, noted)
    else:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)


def note(hook_input):
    """Keep the chat's scheduled prompts at a reply end."""
    path, listed = path_for(hook_input.get("session_id")), hook_input.get("session_crons")
    if path is None or not isinstance(listed, list):
        return
    before, now = read(path), clock.epoch()
    noted = {str(cron["id"]): dict(fingerprint(cron["prompt"]), once=cron.get("recurring") is False, arrived=None,
                                   left=None,
                                   schedule=cron["schedule"] if isinstance(cron.get("schedule"), str) else None,
                                   shape=shape_of(cron["prompt"]))
             for cron in listed
             if isinstance(cron, dict) and cron.get("id") and isinstance(cron.get("prompt"), str)}
    for key, entry in before.items():
        left = entry["left"] or now
        if entry.get("came"):
            if now - left < OLD:
                noted.setdefault(key, entry)
        elif entry["arrived"] is not None:
            noted[f"came {entry['digest']} {entry['whole']}"] = dict(entry, came=True, left=now)
        elif key not in noted and now - left < KEEP:
            noted[key] = dict(entry, left=left)
    if noted != before:
        save(path, noted)
        remove_old(os.path.dirname(path))


def noted_for(session):
    """The entries of a chat's note that are on its schedule, that arrived less than OLD seconds ago, or that left the
    list without arriving less than KEEP seconds ago."""
    path, now = path_for(session), clock.epoch()
    return [entry for entry in (read(path) if path else {}).values()
            if entry["left"] is None or now - entry["left"] < (KEEP if entry["arrived"] is None else OLD)]


def matches(session, items):
    """(note id, once, schedule) of the live entry each exit dialog row (kind, when, words) shows, in the rows' order.
    None when a row is not a scheduled task, its when does not fit its entry, no entry or two have its words' shape,
    or two rows take one entry."""
    path = path_for(session)
    if path is None:
        return None
    with contextlib.suppress(OSError):
        live = [(key, entry) for key, entry in read(path).items()
                if entry["left"] is None and not entry.get("came") and isinstance(entry.get("shape"), str)]
        found = [entry_shown(live, row) for row in items]
        if None in found or len({key for key, _once, _schedule in found}) < len(found):
            return None
        return found
    return None


def entry_shown(live, row):
    """(note id, once, schedule) of the one live entry an exit dialog row shows, or None."""
    kind, when, words = row
    same = [(key, entry) for key, entry in live if entry["shape"] == digest(encoded(words))]
    if kind != "scheduled task" or len(same) != 1:
        return None
    key, entry = same[0]
    fits = ONCE_WHEN.fullmatch(when) if entry["once"] else when.startswith("every ")
    return (key, entry["once"], entry.get("schedule")) if fits else None


def live_timers(session):
    """(note id, once, schedule) for each prompt still on the chat's schedule at its last reply end, in the order of
    their ids. The schedule is None in an entry an older hub wrote. A file that can not be read gives []."""
    path = path_for(session)
    with contextlib.suppress(OSError):
        return [(key, entry["once"], entry.get("schedule") if isinstance(entry.get("schedule"), str) else None)
                for key, entry in (read(path) if path else {}).items()
                if entry["left"] is None and not entry.get("came")]
    return []


def prompts_of(session, prompts):
    """{note id: prompt} for each timer live_timers names whose fingerprint fits one of the prompts, such as the
    prompts the chat's own calls set. The note keeps no text, so the text comes from them. When two fit, the last
    one counts, as a newer call set it. A file that can not be read gives {}."""
    path = path_for(session)
    with contextlib.suppress(OSError):
        live = {key: entry for key, entry in (read(path) if path else {}).items()
                if entry["left"] is None and not entry.get("came")}
        return {key: prompt for key, entry in live.items()
                for prompt in [next((each for each in reversed(prompts) if is_prompt(entry, each)), None)]
                if prompt is not None}
    return {}


def timers(session):
    """(once, schedule) for each timer live_timers names."""
    return [(once, schedule) for _key, once, schedule in live_timers(session)]


def is_any(noted, prompt):
    return any(is_prompt(entry, prompt) for entry in noted)


def arrives(hook_input):
    """Whether this prompt is a scheduled one. It is marked as arrived, so it goes once it is off the list. A second
    run of the hook for the same prompt gets the same answer."""
    path, prompt = path_for(hook_input.get("session_id")), hook_input.get("prompt")
    if path is None or not isinstance(prompt, str):
        return False
    noted, now, prompt_id = read(path), clock.epoch(), str(hook_input.get("prompt_id") or "")
    same = [entry for entry in noted.values() if is_prompt(entry, prompt) and not entry.get("came")
            and (entry["left"] is None or now - entry["left"] < KEEP)]
    if any(entry["arrived"] == prompt_id for entry in same):
        return True
    waiting = next((entry for entry in same if entry["arrived"] is None or not entry["once"]), None)
    if waiting is None:
        return False
    waiting["arrived"] = prompt_id
    save(path, noted)
    return True


def remove_old(folder):
    with contextlib.suppress(OSError):
        for item in os.scandir(folder):
            if time.time() - item.stat().st_mtime > OLD:
                os.unlink(item.path)

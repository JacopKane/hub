"""Read-only copies of hub's text files in a notes folder, so a notes app and its sync can show them on a phone.

notes_folder.folder names the notes folder, the one a notes app opens, and the copies go in its hub/texts folder.
hub writes only inside a notes folder that already exists and never makes one, so a computer with no notes folder
gets nothing. Each kind of text has its own switch: rules (CLAUDE.md, the rules and the output styles), skills,
ledgers and memory.

The copies keep one layout. setup/ holds CLAUDE.md, the rules, the skills and the output styles, projects/<name>/
holds each project's ledger and memory notes, and each folder named in notes_folder.files goes under its own name,
one level deep. Files whose name ends in .work.md never go, nor Claude Code's synced skills, nor a file that a link
leads to from outside its folder. A file that can not be read as UTF-8 text is skipped, and its copy stays as it was.
Each copy opens with a mark line, after the front matter when the file has one, and the folder gets a README.
Only the default Claude folder ~/.claude is copied, so a chat on a second one (CLAUDE_CONFIG_DIR) changes nothing.
The folder setting is read from the user's own settings file only (resolve.USER_ONLY) and must be a full path.

The state keeps, for each copy, its real file and a hash of the text hub last wrote there. A copy is written again
only while it is missing or still holds that text, so an edit made in a copy is never lost. A copy whose real file is
gone, or that the folder setting no longer names, moves to notes_folder/removed/ in the state folder under a name no
earlier one has, and a copy the user edited stays where it is. While the folder of the last run is missing, such as
on a drive that is not mounted or after a rename, the state stays as it was. hub then still knows its own copies when
the folder is back or the setting names its new place. hub never writes or moves through a link inside the
notes folder. One run at a time: a run that finds another going ends at
once, and the next run picks up what it missed.
"""
import glob
import hashlib
import itertools
import os
import re
import shutil
import subprocess
import sys

from . import files, links

PART = "notes_folder"
FOLDER_FLAG = "notes_folder.folder"
FILES_FLAG = "notes_folder.files"
LEAVE_OUT_FLAG = "notes_folder.leave_out"
KIND_FLAGS = {kind: PART + "." + kind for kind in ("rules", "skills", "ledgers", "memory")}
LEDGER_FLAG = "context_budget.store_size.ledger"  # the ledger file's name, as ledger_cli.LEDGER_NAME_FLAG
STATE = os.path.join("notes_folder", "state.json")
REMOVED = os.path.join("notes_folder", "removed")
LOCK = "notes_folder.lock"
TEXTS = os.path.join("hub", "texts")
README = "README.md"
COMPANY_RULES = ".work.md"
SYNCED_SKILLS = "synced"  # Claude Code's own folder of skills it syncs from claude.ai
UNREADABLE = object()  # what text_of gives for a file that can not be read as UTF-8 text
NOTES_CLI = os.path.join(files.PARTS_DIR, "notes_folder", "notes_cli.py")
FRONT_MATTER = re.compile(r"\A---\n.*?\n---\n", re.S)


# what goes, and where its copy lives

def md_files(folder, depth=None):
    """The md files in folder as paths relative to it, every level down, or only depth levels below it."""
    if not os.path.isdir(folder):
        return []
    patterns = [os.path.join(glob.escape(folder), "**", "*.md")] if depth is None else \
        [os.path.join(glob.escape(folder), *["*"] * level, "*.md") for level in range(depth + 1)]
    found = {path for pattern in patterns for path in glob.glob(pattern, recursive=True)
             if os.path.isfile(path) and inside(path, folder)}
    return sorted(os.path.relpath(path, folder) for path in found)


def inside(path, folder):
    """Whether path, with its links followed, is still inside folder."""
    return os.path.realpath(path).startswith(os.path.realpath(folder) + os.sep)


def under(folder, prefix, depth=None, keep=lambda name: True):
    return {os.path.join(prefix, name): os.path.join(folder, name) for name in md_files(folder, depth) if keep(name)}


def as_folder_name(path):
    """A path in the shape Claude Code names a project's folder."""
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def project_name(folder_name):
    """A project's short name: its folder name without the home folder's part, and home for the home folder."""
    home = as_folder_name(files.home())
    rest = folder_name[len(home):] if as_folder_name(folder_name).startswith(home) else folder_name
    return rest.strip("-") or "home"


def setup_sources(claude, kinds):
    top = os.path.join(claude, "CLAUDE.md")
    rules = {**({os.path.join("setup", "CLAUDE.md"): top} if os.path.isfile(top) else {}),
             **under(os.path.join(claude, "rules"), os.path.join("setup", "rules")),
             **under(os.path.join(claude, "output-styles"), os.path.join("setup", "output-styles"), depth=0)}
    return {**(rules if "rules" in kinds else {}),
            **(under(os.path.join(claude, "skills"), os.path.join("setup", "skills"),
                     keep=lambda name: not name.startswith(SYNCED_SKILLS + os.sep)) if "skills" in kinds else {})}


def project_sources(claude, ledger_name, kinds):
    folders = sorted(path for path in glob.glob(os.path.join(glob.escape(claude), "projects", "*"))
                     if os.path.isdir(path))
    found = {}
    for folder in folders:
        name = os.path.join("projects", project_name(os.path.basename(folder)))
        ledger = os.path.join(folder, ledger_name)
        if "ledgers" in kinds and os.path.isfile(ledger):
            found[os.path.join(name, ledger_name)] = ledger
        if "memory" in kinds:
            found.update(under(os.path.join(folder, "memory"), os.path.join(name, "memory"), depth=0))
    return found


def named_sources(named):
    found = {}
    for entry in named:
        path = os.path.abspath(os.path.expanduser(entry))
        if os.path.isdir(path):
            found.update(under(path, os.path.basename(path), depth=1))
        elif os.path.isfile(path) and path.endswith(".md"):
            found[os.path.basename(path)] = path
    return found


def left_out(path, leave_out):
    real = os.path.realpath(path)
    lefts = [os.path.realpath(os.path.expanduser(entry)) for entry in leave_out]
    return any(real == left or real.startswith(left + os.sep) for left in lefts)


def hubs_own(path, own):
    """Whether path is one of the files hub put in the Claude folder itself, such as its own skills, or inside one."""
    return any(path == entry or path.startswith(entry.rstrip(os.sep) + os.sep) for entry in own)


def company(copy, path):
    return copy.endswith(COMPANY_RULES) or os.path.basename(os.path.realpath(path)).endswith(COMPANY_RULES)


def sources(claude, ledger_name, named, leave_out, kinds=frozenset(KIND_FLAGS), own=()):
    """{copy path inside the texts folder: real file} for every file that goes, of the kinds in kinds. Setup wins a
    clash of names. Paths in own are hub's install, not the user's texts, so they stay out."""
    every = {**named_sources(named), **project_sources(claude, ledger_name, kinds), **setup_sources(claude, kinds)}
    return {copy: path for copy, path in sorted(every.items())
            if copy != README and not company(copy, path) and not left_out(path, leave_out)
            and not hubs_own(path, own)}


def listed(value, runs):
    """sources() for the settings that value(flag_id) and runs(flag_id) give."""
    ledger_name = os.path.basename(str(value(LEDGER_FLAG) or "ledger.md"))
    kinds = {kind for kind, flag_id in KIND_FLAGS.items() if runs(flag_id)}
    own = [entry["path"] for entry in links.read_record()]
    return sources(links.claude_dir(), ledger_name, list(value(FILES_FLAG) or []), list(value(LEAVE_OUT_FLAG) or []),
                   kinds, own)


def default_claude():
    """Whether this chat uses the default Claude folder ~/.claude, the only one whose texts are copied."""
    return os.path.realpath(links.claude_dir()) == os.path.realpath(os.path.join(files.home(), ".claude"))


def named_folder(value):
    return str(value(FOLDER_FLAG) or "").strip()


def folder_from(value):
    """The notes folder that notes_folder.folder names, or None when it is empty or not a full path."""
    full = os.path.expanduser(named_folder(value))
    return os.path.abspath(full) if os.path.isabs(full) else None


def texts_folder(notes):
    """The folder of the copies inside the notes folder notes, or None while that notes folder does not exist."""
    return os.path.join(notes, TEXTS) if notes is not None and os.path.isdir(notes) else None


# one copy

def shown(path):
    """A path as the mark line shows it, with ~ for the home folder."""
    home = files.home()
    return "~" + path[len(home):] if path.startswith(home + os.sep) else path


def marked(text, mark):
    """The copy's text: the real text with the mark line first, or right after the front matter."""
    front = FRONT_MATTER.match(text)
    cut = front.end() if front else 0
    return text[:cut] + mark + "\n\n" + text[cut:]


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def text_of(path):
    """A file's text, None when it is missing, or UNREADABLE when it can not be read as UTF-8 text."""
    try:
        return files.read_text(path)
    except (OSError, UnicodeDecodeError):
        return UNREADABLE


def hubs_text(record, copy_now):
    """Whether the copy still holds the text hub last wrote there."""
    return isinstance(copy_now, str) and (record or {}).get("written") == digest(copy_now)


def step_for(record, copy_now, wanted):
    """write, same or kept: kept when the copy holds text hub never wrote there, which is the user's edit."""
    if copy_now is None or (copy_now != wanted and hubs_text(record, copy_now)):
        return "write"
    return "same" if copy_now == wanted else "kept"


def through_link(folder, copy):
    """Whether the copy's path, from hub/ inside the notes folder down, goes through a link."""
    notes = os.path.dirname(os.path.dirname(folder))
    parts = os.path.join(TEXTS, copy).split(os.sep)
    return any(os.path.islink(os.path.join(notes, *parts[:count])) for count in range(1, len(parts) + 1))


def free_place(path):
    """path, or the first name after it, such as "ui (2).md", that no file has yet."""
    stem, end = os.path.splitext(path)
    return next(place for place in itertools.chain([path], (f"{stem} ({number}){end}" for number in itertools.count(2)))
                if not os.path.lexists(place))


def moved_out(folder, copy):
    """Move a copy into the state folder, next to any that moved out before. Returns where it went."""
    place = free_place(files.state_path(os.path.join(REMOVED, copy)))
    os.makedirs(os.path.dirname(place), exist_ok=True)
    shutil.move(os.path.join(folder, copy), place)
    return place


def leaving(folder, records, staying):
    """Move out the copies in records that are not in staying: ([(copy, where it went)], [copies left in place]).
    A copy the user edited stays where it is."""
    present = [copy for copy in sorted(set(records) - set(staying))
               if not through_link(folder, copy) and os.path.isfile(os.path.join(folder, copy))]
    unedited = [copy for copy in present if hubs_text(records[copy], text_of(os.path.join(folder, copy)))]
    return [(copy, moved_out(folder, copy)) for copy in unedited], [copy for copy in present if copy not in unedited]


# a run

def saved(state):
    path = files.state_path(STATE)
    files.write_json(path, state)
    os.chmod(path, 0o600)


def all_records(state):
    """The state's copies with the README among them, as leaving() takes them."""
    return {**state.get("copies", {}), README: {"written": state.get("readme")}}


def copied(folder, wanted, mark_for, readme, now):
    state = files.read_json(files.state_path(STATE), None) or {}
    old = state.get("folder")
    same = old == folder
    old_gone = old is not None and not same and not os.path.isdir(old)  # such as a drive that is not mounted
    moved, left = leaving(old, all_records(state), staying=()) if old and not same and not old_gone else ([], [])
    if folder is None:
        if old is not None and not old_gone:
            saved({"folder": None, "copies": {}, "kept": [], "last_run": now, "stamps": {}})
        return {"folder": None, "total": 0, "written": 0, "kept": [], "moved": moved, "left": left}
    known = same or old_gone  # the records still tell hub's own text from an edit, wherever the copies are now
    before = state.get("copies", {}) if known else {}
    texts = {copy: text_of(path) for copy, path in wanted.items() if not through_link(folder, copy)}
    wants = {copy: marked(text, mark_for(shown(wanted[copy]))) for copy, text in texts.items()
             if isinstance(text, str)}
    steps = {copy: step_for(before.get(copy), text_of(os.path.join(folder, copy)), text)
             for copy, text in wants.items()}
    written = [copy for copy, step in steps.items() if step == "write"]
    for copy in written:
        files.write_text(os.path.join(folder, copy), wants[copy])
    readme_record = {"written": state.get("readme")} if known else None
    readme_step = step_for(readme_record, text_of(os.path.join(folder, README)), readme) \
        if wants and not through_link(folder, README) else "none"  # no files to copy, no README
    if readme_step == "write":
        files.write_text(os.path.join(folder, README), readme)
    gone_moved, gone_left = leaving(folder, before, staying=wanted)  # a file hub could not read keeps its copy
    kept = sorted(copy for copy, step in steps.items() if step == "kept")
    copies = {**{copy: before[copy] for copy in wanted if copy in before and copy not in wants},
              **{copy: {"source": wanted[copy],
                        "written": before.get(copy, {}).get("written") if copy in kept else digest(text)}
                 for copy, text in wants.items()}}
    saved({"folder": folder, "copies": copies, "kept": kept, "last_run": now, "stamps": stamps(wanted),
           "readme": digest(readme) if readme_step in ("write", "same") else (readme_record or {}).get("written")})
    return {"folder": folder, "total": len(wants), "written": len(written), "kept": kept,
            "moved": moved + gone_moved, "left": left + gone_left}


def run(folder, wanted, mark_for, readme, now):
    """One run: move hub's copies out of a folder the setting no longer names, copy each file in wanted into folder,
    move out the copies of gone files, and keep the README. folder None only moves out. Returns a summary, or None
    when another run holds the lock."""
    try:
        with files.locked(LOCK, wait=0):
            return copied(folder, wanted, mark_for, readme, now)
    except TimeoutError:
        return None


def stamps(wanted):
    return {path: files.stamp(path) for path in wanted.values()}


def changed(folder, wanted):
    """Whether a file that goes, or the folder, changed since the last run."""
    state = files.read_json(files.state_path(STATE), None) or {}
    return state.get("folder") != folder or state.get("stamps") != stamps(wanted)


def start_run():
    """Start `notes run` as its own process, which nothing waits for."""
    subprocess.Popen([sys.executable, "-I", NOTES_CLI, "run"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def status():
    return files.read_json(files.state_path(STATE), None) or {}

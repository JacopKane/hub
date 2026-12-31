"""Read-only copies of hub's text files in a notes folder, so a notes app and its sync can show them on a phone.

notes_folder.folder names the notes folder, the one a notes app opens, and the copies go in its hub/texts folder.
hub writes only inside a notes folder that already exists and never makes one, so a computer with no notes folder
gets nothing. Each kind of text has its own switch: rules (CLAUDE.md, the rules and the output styles), skills,
ledgers and memory.

The copies keep one layout. setup/ holds CLAUDE.md, the rules, the skills and the output styles, projects/<name>/
holds each project's ledger and memory notes, and each folder named in notes_folder.files goes under its own name,
one level deep. Rules whose name ends in .work.md never go. Each copy opens with a mark line, after the front matter
when the file has one, and the folder gets a README.

The state keeps, for each copy, its real file and a hash of the text hub last wrote there. A copy is written again
only while it is missing or still holds that text, so an edit made in a copy is never lost. A copy whose real file is
gone moves to notes_folder/removed/ in the state folder. One run at a time: a run that finds another going ends at
once, and the next run picks up what it missed.
"""
import glob
import hashlib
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
NOTES_CLI = os.path.join(files.PARTS_DIR, "notes_folder", "notes_cli.py")
FRONT_MATTER = re.compile(r"\A---\n.*?\n---\n", re.S)


# what goes, and where its copy lives

def md_files(folder, depth=None):
    """The md files in folder as paths relative to it, every level down, or only depth levels below it."""
    if not os.path.isdir(folder):
        return []
    patterns = [os.path.join(glob.escape(folder), "**", "*.md")] if depth is None else \
        [os.path.join(glob.escape(folder), *["*"] * level, "*.md") for level in range(depth + 1)]
    found = {path for pattern in patterns for path in glob.glob(pattern, recursive=True) if os.path.isfile(path)}
    return sorted(os.path.relpath(path, folder) for path in found)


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
             **under(os.path.join(claude, "rules"), os.path.join("setup", "rules"),
                     keep=lambda name: not name.endswith(COMPANY_RULES)),
             **under(os.path.join(claude, "output-styles"), os.path.join("setup", "output-styles"), depth=0)}
    return {**(rules if "rules" in kinds else {}),
            **(under(os.path.join(claude, "skills"), os.path.join("setup", "skills")) if "skills" in kinds else {})}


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


def sources(claude, ledger_name, named, leave_out, kinds=frozenset(KIND_FLAGS), own=()):
    """{copy path inside the texts folder: real file} for every file that goes, of the kinds in kinds. Setup wins a
    clash of names. Paths in own are hub's install, not the user's texts, so they stay out."""
    every = {**named_sources(named), **project_sources(claude, ledger_name, kinds), **setup_sources(claude, kinds)}
    return {copy: path for copy, path in sorted(every.items())
            if copy != README and not left_out(path, leave_out) and not hubs_own(path, own)}


def listed(value, runs):
    """sources() for the settings that value(flag_id) and runs(flag_id) give."""
    ledger_name = os.path.basename(str(value(LEDGER_FLAG) or "ledger.md"))
    kinds = {kind for kind, flag_id in KIND_FLAGS.items() if runs(flag_id)}
    own = [entry["path"] for entry in links.read_record()]
    return sources(links.claude_dir(), ledger_name, list(value(FILES_FLAG) or []), list(value(LEAVE_OUT_FLAG) or []),
                   kinds, own)


def folder_from(value):
    """The notes folder that notes_folder.folder names, or None when it is empty."""
    named = str(value(FOLDER_FLAG) or "").strip()
    return os.path.abspath(os.path.expanduser(named)) if named else None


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


def step_for(record, copy_now, wanted):
    """write, same or kept: kept when the copy holds text hub never wrote there, which is the user's edit."""
    if copy_now is None or (copy_now != wanted and (record or {}).get("written") == digest(copy_now)):
        return "write"
    return "same" if copy_now == wanted else "kept"


def moved_out(folder, copy):
    """Move a copy whose real file is gone into the state folder. Returns where it went, or None."""
    path = os.path.join(folder, copy)
    if not os.path.isfile(path):
        return None
    place = files.state_path(os.path.join(REMOVED, copy))
    os.makedirs(os.path.dirname(place), exist_ok=True)
    shutil.move(path, place)
    return place


# a run

def saved(state):
    path = files.state_path(STATE)
    files.write_json(path, state)
    os.chmod(path, 0o600)


def copied(folder, wanted, mark_for, readme, now):
    state = files.read_json(files.state_path(STATE), None) or {}
    before = state.get("copies", {}) if state.get("folder") == folder else {}
    texts = {copy: files.read_text(path) for copy, path in wanted.items()}
    wants = {copy: marked(text, mark_for(shown(wanted[copy]))) for copy, text in texts.items() if text is not None}
    steps = {copy: step_for(before.get(copy), files.read_text(os.path.join(folder, copy)), text)
             for copy, text in wants.items()}
    written = [copy for copy, step in steps.items() if step == "write"]
    for copy in written:
        files.write_text(os.path.join(folder, copy), wants[copy])
    if wants and files.read_text(os.path.join(folder, README)) != readme:  # no files to copy, no folder
        files.write_text(os.path.join(folder, README), readme)
    moved = [(copy, place) for copy in sorted(set(before) - set(wants)) for place in [moved_out(folder, copy)] if place]
    kept = sorted(copy for copy, step in steps.items() if step == "kept")
    copies = {copy: {"source": wanted[copy],
                     "written": before.get(copy, {}).get("written") if copy in kept else digest(text)}
              for copy, text in wants.items()}
    saved({"folder": folder, "copies": copies, "kept": kept, "last_run": now,
           "stamps": stamps(wanted)})
    return {"folder": folder, "total": len(wants), "written": len(written), "kept": kept, "moved": moved}


def run(folder, wanted, mark_for, readme, now):
    """One run: copy each file in wanted into folder, move out the copies of gone files, and keep the README. Returns
    a summary, or None when another run holds the lock."""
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

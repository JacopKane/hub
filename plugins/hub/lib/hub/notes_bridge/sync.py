"""One run of the notes bridge over every allowed file: merge, land the phone's edits, then bring the page up to date.

For each file the state keeps one base, page_base, which is the page's lines as last read or written, with the
page's etag. A run reads the file and the page, merges the page's edits since page_base with the file as it is now,
and then:

1. When one line changed on both sides, or the phone changed a ledger heading or a line above its first section,
   it saves the page as it is to a phone copy page first. Until that page is made, nothing else changes.
2. It lands the phone's edits in the file. A ledger changes only through `ledger append` and `ledger remove`, and a
   changed line is removed only after its new text was appended. When the ledger command refuses a line, the run
   first saves page_base without that line, so a run that is cut tries it again. Then it saves the page as it is to
   a phone copy page, unless step 1 made one. Another file is written through a temp file and a rename, and only
   while its text is still what the merge read.
3. It saves page_base as the page it read, so the phone's edits count as landed even when the page write fails. It
   then writes the page, and saves page_base again once the write has an etag.

A closed notes app ends the run with nothing changed, and the next run starts from the same base, so the file is its
own queue. A stale etag reads the page again and merges again, at most READS_AGAIN times a run. A page that is gone
is made again from the file, and no line it lacked counts as removed.

The target is the seam to the notes app: find, create and write. HUB_TEST_NOTES_TARGET names a JSON file that stands
in for it in tests (FileTarget), and nothing else is connected yet.
"""
import difflib
import glob
import os
import subprocess
import sys

from .. import files, links
from . import check, lines, merge

TEST_TARGET = "HUB_TEST_NOTES_TARGET"
STATE = os.path.join("notes_bridge", "state.json")
LOCK = "notes_bridge.lock"
READS_AGAIN = 3
LEDGER_CLI = os.path.join(files.PARTS_DIR, "coordinator", "ledger_cli.py")


class Closed(Exception):
    """The notes app is closed, refused the connection or gave no reply."""


class Stale(Exception):
    """The notes app refused a write: "stale" for an old etag, "gone" for a page that no longer exists."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class FileTarget:
    """Pages in one JSON file, for tests: {"pages": {id: {"name", "lines", "etag"}}} and three switches.

    closed refuses every call, conflicts holds codes that the next writes get instead of landing, and lose_replies
    counts writes that land and then give no reply."""

    def __init__(self, path):
        self.path = path

    def load(self):
        data = files.read_json(self.path, {"pages": {}})
        if data.get("closed"):
            raise Closed()
        return data

    def landed(self, data):
        lost = data.get("lose_replies", 0)
        files.write_json(self.path, dict(data, lose_replies=max(lost - 1, 0)))
        if lost:
            raise Closed()

    def find(self, page_id, name):
        pages = self.load()["pages"]
        found = pages.get(page_id) or next((page for page in pages.values() if page["name"] == name), None)
        return dict(found, lines=list(found["lines"])) if found else None

    def create(self, name, page_lines):
        data = self.load()
        page_id = str(data.get("next_id", 1))
        page = {"id": page_id, "name": name, "lines": list(page_lines), "etag": 1}
        self.landed(dict(data, next_id=int(page_id) + 1, pages=dict(data["pages"], **{page_id: page})))
        return page

    def write(self, page_id, page_lines, etag):
        data = self.load()
        conflicts = data.get("conflicts") or []
        if conflicts:
            files.write_json(self.path, dict(data, conflicts=conflicts[1:]))
            raise Stale(conflicts[0])
        page = data["pages"].get(page_id)
        if page is None:
            raise Stale("gone")
        if page["etag"] != etag:
            raise Stale("stale")
        new = dict(page, lines=list(page_lines), etag=etag + 1)
        self.landed(dict(data, writes=data.get("writes", 0) + 1, pages=dict(data["pages"], **{page_id: new})))
        return new["etag"]


def connected_target():
    path = os.environ.get(TEST_TARGET)
    return FileTarget(path) if path else None


# what goes across

def project_files(ledger_name):
    """Each project's ledger and memory notes, the default list."""
    projects = os.path.join(glob.escape(links.claude_dir()), "projects", "*")
    return sorted(glob.glob(os.path.join(projects, glob.escape(ledger_name)))
                  + glob.glob(os.path.join(projects, "memory", "*.md")))


def named_files(entries):
    found = []
    for entry in entries:
        path = os.path.realpath(os.path.expanduser(entry))
        found += sorted(glob.glob(os.path.join(glob.escape(path), "**", "*.md"), recursive=True)) \
            if os.path.isdir(path) else [path] if os.path.isfile(path) else []
    return found


def allowed(ledger_name, named, leave_out):
    """(the files that go, the "## " sections that stay off every page)."""
    left_files = [os.path.realpath(os.path.expanduser(entry)) for entry in leave_out if not entry.startswith("## ")]
    sections = {entry[3:].strip() for entry in leave_out if entry.startswith("## ")}
    every = dict.fromkeys(os.path.realpath(path) for path in project_files(ledger_name) + named_files(named))
    return [path for path in every
            if not any(path == left or path.startswith(left + os.sep) for left in left_files)], sections


def page_name(path, name_text):
    projects = os.path.realpath(os.path.join(links.claude_dir(), "projects"))
    if path.startswith(projects + os.sep):
        project, _, rest = os.path.relpath(path, projects).partition(os.sep)
        return name_text(project=project.lstrip("-"), file=rest)
    return name_text(project=os.path.basename(os.path.dirname(path)), file=os.path.basename(path))


# the phone's edits, as changes to file lines

def file_changes(file_lines, index, shown, merged):
    """Each run of shown lines the merge changed, as {"old": file indexes, "at": file index, "new": lines for the file,
    "shown": the old lines as the page showed them, "lines": the new lines as the page shows them}."""
    found = []
    matcher = difflib.SequenceMatcher(None, shown, merged, autojunk=False)
    for tag, start, end, new_start, new_end in matcher.get_opcodes():
        if tag == "equal":
            continue
        old = index[start:end]
        at = old[0] if old else index[start - 1] + 1 if start else index[0] if index else len(file_lines)
        old_lines = [file_lines[place] for place in old]
        page_lines = merged[new_start:new_end]
        found.append({"old": old, "at": at, "new": [lines.restore(line, old_lines) for line in page_lines],
                      "shown": shown[start:end], "lines": page_lines})
    return found


def applied(file_lines, changes):
    removed = {place for change in changes for place in change["old"]}
    inserts = {}
    for change in changes:
        inserts[change["at"]] = inserts.get(change["at"], []) + change["new"]
    return [line for place in range(len(file_lines) + 1)
            for line in inserts.get(place, []) + ([file_lines[place]] if place < len(file_lines)
                                                  and place not in removed else [])]


def is_heading_change(file_lines, change, where, levels):
    """Whether the ledger command can not make the change: it touches a heading or a line above the first section."""
    above = change["at"] - 1 if not change["old"] else change["old"][0]
    return (any(levels[place] for place in change["old"]) or any(lines.headings(change["new"]))
            or above < 0 or where[above] is None)


def ledger_step(*words):
    return subprocess.run([sys.executable, LEDGER_CLI, *words], capture_output=True, text=True, timeout=120,
                          stdin=subprocess.DEVNULL).returncode == 0


def land_in_ledger(path, file_lines, changes):
    """Land each change through the ledger command. Returns (lines landed, their sections, what did not land). For
    each change with a refused line, the last holds (its old lines as the page showed them, the refused page lines),
    and the file keeps those old lines."""
    where, landed, sections, missed = lines.places(file_lines), 0, [], []
    for change in changes:
        above = change["old"][0] if change["old"] else change["at"] - 1
        section, list_name = where[above]
        new = [place for place, line in enumerate(change["new"]) if line.strip()]
        refused = [place for place in new if not ledger_step("append", path, section, change["new"][place],
                                                             *(["--list", list_name] if list_name else []))]
        got = len(new) - len(refused)
        if refused:
            missed.append((change["shown"], [change["lines"][place] for place in refused]))
        else:
            removed = [file_lines[place] for place in change["old"] if file_lines[place].strip()
                       and ledger_step("remove", path, file_lines[place])]
            got = got or len(removed)
        landed += got
        sections += [section] if got else []
    return landed, sections, missed


def without_missed(page_lines, missed):
    """The page's lines as if the refused lines were never typed. Each one is taken out, and the old lines it was to
    replace go back where the first of them was."""
    kept = list(page_lines)
    for old, refused in missed:
        at = kept.index(refused[0])
        for line in refused:
            kept.remove(line)
        kept[at:at] = old
    return kept


# one file

def save(state):
    path = files.state_path(STATE)
    files.write_json(path, state)
    os.chmod(path, 0o600)


def sync_file(path, state, target, context):
    """Bring one file and its page together. Returns what the run says about it."""
    record = state["files"].get(path, {})
    text = files.read_text(path)
    if text is None:
        return {}
    file_lines = lines.split(text)
    shown, index, held = lines.view(file_lines, context["sections"], check.holds_back)
    name = page_name(path, context["page_name"])
    page = target.find(record.get("page_id"), name)
    outcome = {"path": path, "name": name, "held": held, "copies": [], "landed": 0, "sections": []}
    if page is None:
        made = target.create(name, shown)
        state["files"][path] = {"page_id": made["id"], "etag": made["etag"], "page_base": shown}
        save(state)
        return outcome
    base = record.get("page_base")
    merged, conflicts = merge.merge3(base, shown, page["lines"]) if base is not None else (shown, int(page["lines"] != shown))
    changes = file_changes(file_lines, index, shown, merged) if base is not None else []
    is_ledger = os.path.basename(path) == context["ledger_name"]
    levels, where = lines.headings(file_lines), lines.places(file_lines)
    heading = [change for change in changes if is_ledger and is_heading_change(file_lines, change, where, levels)]
    if conflicts or heading:
        copy = target.create(context["copy_name"](name), page["lines"])
        outcome["copies"].append((copy["name"], "heading" if heading and not conflicts else "line"))
    changes = [change for change in changes if change not in heading]
    if changes and is_ledger:
        outcome["landed"], outcome["sections"], missed = land_in_ledger(path, file_lines, changes)
        if missed:
            state["files"][path] = dict(record, page_id=page["id"], etag=page["etag"],
                                        page_base=without_missed(page["lines"], missed))
            save(state)
            if not outcome["copies"]:
                copy = target.create(context["copy_name"](name), page["lines"])
                outcome["copies"].append((copy["name"], "refused"))
    elif changes:
        if files.read_text(path) != text:
            return outcome  # hub wrote the file meanwhile, so the next run merges again
        files.write_text(path, lines.joined(applied(file_lines, changes)))
        outcome["landed"] = sum(len(change["new"]) or len(change["old"]) for change in changes)
    final = files.read_text(path)
    state["files"][path] = dict(record, page_id=page["id"], etag=page["etag"], page_base=page["lines"])
    save(state)
    final_shown = lines.view(lines.split(final), context["sections"], check.holds_back)[0]
    if final_shown != page["lines"]:
        try:
            etag = target.write(page["id"], final_shown, page["etag"])
        except Stale as refusal:
            return dict(outcome, refused=refusal.code)
        state["files"][path] = dict(state["files"][path], etag=etag, page_base=final_shown)
        save(state)
    return dict(outcome, held=lines.view(lines.split(final), context["sections"], check.holds_back)[2])


def joined_outcomes(first, then):
    return dict(then, copies=first.get("copies", []) + then.get("copies", []),
                landed=first.get("landed", 0) + then.get("landed", 0),
                sections=first.get("sections", []) + then.get("sections", []))


def sync_with_reads(path, state, target, context, reads):
    """sync_file, reading again on a stale etag while reads last, and making a gone page again. Returns (what the
    run says about the file, the reads left)."""
    outcome = sync_file(path, state, target, context)
    if outcome.get("refused") == "gone":
        state["files"][path] = {}  # push only: the page is made again, and no line it lacked counts as removed
        return joined_outcomes(outcome, sync_file(path, state, target, context)), reads
    if outcome.get("refused") and reads > 0:
        again, reads = sync_with_reads(path, state, target, context, reads - 1)
        return joined_outcomes(outcome, again), reads
    return outcome, reads


def run(paths, context, now):
    """One run over paths. Returns a summary, or None when another run holds the lock."""
    target = connected_target()
    if target is None:
        return {"connected": False}
    try:
        with files.locked(LOCK, wait=0):
            state = files.read_json(files.state_path(STATE), None) or {"files": {}}
            outcomes, reads = [], READS_AGAIN
            try:
                for path in paths:
                    outcome, reads = sync_with_reads(path, state, target, context, reads)
                    outcomes.append(outcome)
            except Closed:
                save(dict(state, closed_at=now))
                return {"connected": True, "closed": True, "at": now}
            summary = {"connected": True, "closed": False, "at": now, "outcomes": [o for o in outcomes if o]}
            save(dict(state, closed_at=None, last_run=now, held=sum(o.get("held", 0) for o in outcomes),
                      sent=len(summary["outcomes"])))
            return summary
    except TimeoutError:
        return None


def status():
    return files.read_json(files.state_path(STATE), None) or {}

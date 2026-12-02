"""The chat's live notes, in Claude Code.

- brief_names_file: an Agent call from the chat itself must name the chat's
  notes file in its brief, in full or from the home folder with ~. Otherwise
  it is refused, and the reason gives the path. Its child create_file makes
  the file with a header when it is missing, and size_warning says once per
  step when the file grows past 30 KB, then every 20 KB. Neither changes
  what the chat wrote.
- archive: when the notes file is over its limit (above_bytes), an Agent
  call from the chat moves the older dated lines unchanged and in order to
  an archive beside the notes, named after them with -archive added, so
  live_notes.md gets live_notes-archive.md. Rules, facts, undated lines,
  lines under a rules heading and the newest 20 KB stay. A flock lets one
  run move at a time, the notes are swapped with a temporary file and a
  rename, and a pending file lets the next run finish a move a crash cut
  short. Every step keeps each line in the notes, the archive or both, so a
  crash or a race can leave a line twice but never loses one. A line added
  during the swap is carried over, and a rewrite during the swap cancels the
  move. Known limit: a whole-file rename by another writer in the instant
  between the last check and the swap is overwritten. This is the one place
  hub changes the notes file.
- stay_line: a brief that orders background work and never says to stay
  until that work ends gets the stay line added at the end. Its child
  tell_sender tells the chat. A sentence that only says someone else runs a
  job in the background is no order, and neither is a wait for other work,
  such as a review. In auto mode the brief is left as written and no note
  comes, because auto mode judges a call whose input a hook changed on a
  separate path that can end with no verdict. The refusal and the size
  warning change no input, so they work in every mode.
- broadcast: after a SendMessage that carries a rule, the sender is reminded
  to add it to the notes and pass it to every running agent. A message to
  another chat's inbox (uds:) or to a remote session is skipped, because the
  coordinator passes rules between chats.

An Agent call from a subagent carries agent_id and passes, since its own
brief already named the notes. A subagent's messages get the reminder too.
The dispatcher logs any error and lets the call run.
"""
import fcntl
import hashlib
import json
import os
import re
import sys
import time

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import files  # noqa: E402

PART = "live_notes"
DEFAULT_PATH = "{transcript_folder}/{session}/live_notes.md"
SAFE_ID = re.compile(r"[^A-Za-z0-9_-]")
FIRST_WARNING = 30 * 1024
WARNING_STEP = 20 * 1024
WARNED = "live_notes"  # state folder of the size warnings, one small file per notes file
TEXT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "text")
ARCHIVE_ABOVE = 56320  # bytes, the shipped default of archive.above_bytes
KEEP_NEWEST = 20 * 1024
TEST_STEPS = "HUB_TEST_ARCHIVE_STEPS"  # tests stop (exit) or pause (sleep:SECONDS) a move at a named step

# A dated event line starts, after an optional bullet and bracket, with a date or a time: 2026-11-10, 10 Nov,
# 11 Nov., Nov 9, 14:45, 14:4x or ~01:30. Indented lines under it belong to it and move with it.
MONTH = rb"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Okt|Nov|Dec|Dez)"
DATED = re.compile(
    rb"^(?:[-*+]\s+|\d+\.\s+)?[\[(~*]*(?:20\d\d-\d\d-\d\d|\d{1,2}\.? " + MONTH + rb"\b|" + MONTH
    + rb" \d{1,2}\b|\d{1,2}:[0-5x][0-9x]\b)")
# A line that carries one of these words is a standing rule or fact, so it stays even when dated.
KEEP_MARK = re.compile(
    rb"\b(?:RULES?|FACTS?|DECISIONS?|DECIDED|CORRECTIONS?|CORRECTED|STANDING|HIS (?:PICKS?|WORDS|ANSWERS?|ORDERS?)"
    rb"|[Rr]ules?|[Ss]tanding|[Ss]ettled|[Nn]ever reopen|[Dd]o not ask again)\b")
# Every line under a heading with one of these words stays.
KEEP_SECTION = re.compile(
    rb"\b(?:rules?|standing|decisions?|facts?|limits?|settled|corrections?|his (?:picks?|words|answers?)"
    rb"|do not ask)\b", re.I)

# background work

SENTENCES = re.compile(r"[.!?](?=\s|$)|\n")
CLAUSES = re.compile(r"[,;:()\[\]{}]|\s[-\u2013\u2014]+\s|[\u2013\u2014]")
BACKGROUND = re.compile(
    r"\brun_in_background\b|\bin the background\b|\bnohup\b|\bwaiters?\b"
    r"|\bbackground (?:jobs?|runs?|tasks?|tests?|watchers?|loops?|scripts?|commands?|waits?|builds?"
    r"|process(?:es)?)\b", re.I)
START = r"(?:start|run|launch|kick off|spawn|use|set up)"
LEAD = r"(?:(?:and|then|also|first|next|now|please|so|just|finally|or|but)\s+)*"
# An order to the agent: the verb opens the clause, or "you" is its subject.
ORDER = re.compile(
    rf"^[\W_]*{LEAD}{START}\b"
    rf"|\byou(?:['\u2019]ll|\s+(?:will|can|may|should|must|need to|have to))?\s+{LEAD}{START}\b", re.I)
DENIAL = re.compile(
    r"\b(?:no|not|cannot|never|nor|without|stop\w*|kill\w*|end(?:s|ed|ing)?|avoid\w*|leftovers?|alone"
    r"|\w+n['\u2019]t)\b", re.I)
# Stay or wait until "it", "they", "them", or something that names a job or process, ends.
STAY = re.compile(
    r"\b(?:stay|wait)(?:s|ing)?\b.{0,200}?\buntil\s+(?P<until>.{0,80}?)\s+(?:(?:is|are|has|have)\s+)?"
    r"(?:finish(?:es|ed)?|done|complete[sd]?|ends?)\b"
    r"|\bwait(?:s|ing)?\s+for\s+(?P<waited>.{0,80}?)\s+to\s+(?:finish|complete|end|be done)\b"
    r"|\buntil (?:it|they) (?:finish(?:es)?|ends?)\b|\bhand back once\b", re.I)
THE_WORK = re.compile(r"^(?:it|they|them)$|\bbackground\b|\bjobs?\b|\bprocess(?:es)?\b", re.I)

# rules in a message

RULE = re.compile(
    r"\b(?:never|must|rule|stop|do not|don't|from now on|instead|only use|not allowed|always"
    r"|correction|turned out|found that|is actually)\b", re.I)
REMOTE = re.compile(r"Claude session|Remote Control|cloud session")


def orders_background(prompt):
    """Whether one sentence has a background mark and an order to start, each in a clause with no denial."""
    for sentence in SENTENCES.split(prompt):
        clauses = [clause for clause in CLAUSES.split(sentence) if not DENIAL.search(clause)]
        if any(BACKGROUND.search(clause) for clause in clauses) and any(ORDER.search(clause) for clause in clauses):
            return True
    return False


def says_stay(prompt):
    """Whether a sentence says to stay or wait until the background work itself ends."""
    for sentence in SENTENCES.split(prompt):
        for match in STAY.finditer(sentence):
            waited = match.group("until") if match.group("until") is not None else match.group("waited")
            if waited is None or THE_WORK.search(waited.strip()):
                return True
    return False


# the notes file

def notes_path(hook_input, flags):
    """The chat's notes file, or None when its pattern needs a value the hook input lacks."""
    pattern = flags.value(f"{PART}.path") or DEFAULT_PATH
    session = hook_input.get("session_id")
    transcript = hook_input.get("transcript_path")
    if not isinstance(session, str) or not session or SAFE_ID.search(session):
        return None
    if "{transcript_folder}" in pattern:
        if not isinstance(transcript, str) or not os.path.isabs(transcript):
            return None
        pattern = pattern.replace("{transcript_folder}", os.path.dirname(transcript))
    path = pattern.replace("{session}", session)
    if path.startswith("~/"):
        path = os.path.join(files.home(), path[2:])
    return os.path.normpath(path) if os.path.isabs(path) else None


def names_file(prompt, path):
    home = files.home().rstrip(os.sep) + os.sep
    return path in prompt or (path.startswith(home) and "~/" + path[len(home):] in prompt)


def create(path, flags):
    if os.path.exists(path) or not flags.runs(f"{PART}.brief_names_file.create_file"):
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as handle:
            handle.write(flags.text(f"{PART}.brief_names_file.create_file") + "\n\n")
    except FileExistsError:  # another hook made it first
        pass


def size_warning(path, flags):
    """The warning once per step past 30 KB, else ""."""
    flag_id = f"{PART}.brief_names_file.size_warning"
    if not flags.runs(flag_id):
        return ""
    try:
        size = os.path.getsize(path)
    except OSError:
        return ""
    if size < FIRST_WARNING:
        return ""
    step = FIRST_WARNING + WARNING_STEP * ((size - FIRST_WARNING) // WARNING_STEP)
    state = files.state_path(os.path.join(WARNED, hashlib.sha256(path.encode()).hexdigest()[:24] + ".json"))
    warned = (files.read_json(state, {}) or {}).get("warned", 0)
    if step <= warned:
        return ""
    files.write_json(state, {"path": path, "warned": step})
    return flags.text(flag_id).format(kb=step // 1024)


# the archive

def archive_path(path):
    """The archive beside the notes, named after them: live-notes.md gives live-notes-archive.md."""
    base, extension = os.path.splitext(path)
    return base + "-archive" + extension


def test_step(name):
    for item in os.environ.get(TEST_STEPS, "").split(","):
        step, _, action = item.partition("=")
        if step == name and action == "exit":
            os._exit(9)
        if step == name and action.startswith("sleep:"):
            time.sleep(float(action[len("sleep:"):]))


def movable_spans(data):
    """The (start, end) byte spans of the entries that move: dated, unmarked, outside a rules section and older
    than the newest KEEP_NEWEST bytes. An entry is a line at the left edge with the indented lines under it."""
    entries, keep_section, position = [], False, 0
    for line in data.splitlines(keepends=True):
        start, position = position, position + len(line)
        if entries and line[:1] in (b" ", b"\t") and line.strip():
            entries[-1][1] = position
            entries[-1][2] = entries[-1][2] and not KEEP_MARK.search(line)
            continue
        if line.startswith(b"#"):
            keep_section = bool(KEEP_SECTION.search(line))
            entries.append([start, position, False])
            continue
        entries.append([start, position, not keep_section and bool(DATED.match(line)) and not KEEP_MARK.search(line)])
    newest = len(data) - KEEP_NEWEST
    return [(start, end) for start, end, movable in entries if movable and end <= newest]


def read_bytes(path):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def write_atomically(path, content, mode=0o644):
    temporary = f"{path}.{os.getpid()}.tmp"
    try:
        with open(temporary, "wb") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def append_to_archive(archive, added):
    """Append by writing a full copy and renaming it over, so a reader never sees half."""
    write_atomically(archive, (read_bytes(archive) or b"") + added)


def archive_header(path):
    with open(os.path.join(TEXT, "archive_header.md"), encoding="utf-8") as handle:
        return (handle.read().strip().format(notes=os.path.basename(path)) + "\n\n").encode("utf-8")


def archive_prefix(archive, header):
    old = read_bytes(archive)
    if not old:
        return header
    return b"" if old.endswith(b"\n") else b"\n"


def finish_pending(notes, archive, pending, header):
    """Finish a move a crash cut short. The archive step is done when the archive holds the added bytes where the
    pending file says. Else, when the notes no longer hold every moved entry, the notes were swapped, so append."""
    try:
        with open(pending) as handle:
            record = json.load(handle)
        added = record["added"].encode("latin-1")
        moved = [entry.encode("latin-1") for entry in record["moved"]]
        before = int(record["archive_bytes"])
    except (OSError, ValueError, KeyError, TypeError):
        return  # unreadable: keep it for a person to look at, and move nothing while it is there
    current = read_bytes(archive) or b""
    notes_now = read_bytes(notes) or b""
    if current[before:before + len(added)] != added and not all(entry in notes_now for entry in moved):
        if current and added.startswith(header):
            added = added[len(header):]
        append_to_archive(archive, (b"" if not current or current.endswith(b"\n") else b"\n") + added)
    os.remove(pending)


def move_old_lines(notes, archive, pending, header):
    """Move the entries movable_spans finds, or move nothing. Returns (lines, bytes) moved, or None."""
    with open(notes, "rb") as old:
        data = old.read()
        spans = movable_spans(data)
        if not spans:
            return None
        moved = [data[start:end] for start, end in spans]
        kept, position = [], 0
        for start, end in spans:
            kept.append(data[position:start])
            position = end
        kept = b"".join(kept) + data[position:]
        added = archive_prefix(archive, header) + b"".join(moved)
        record = {"archive_bytes": len(read_bytes(archive) or b""), "added": added.decode("latin-1"),
                  "moved": [entry.decode("latin-1") for entry in moved]}
        write_atomically(pending, json.dumps(record).encode())
        test_step("after-pending")
        mode = os.fstat(old.fileno()).st_mode & 0o777
        temporary = f"{notes}.{os.getpid()}.tmp"
        test_step("before-replace")
        # Only lines appended to the same file since the read are taken along; any other change cancels the move.
        current = os.pread(old.fileno(), os.fstat(old.fileno()).st_size, 0)
        if not current.startswith(data) or os.stat(notes).st_ino != os.fstat(old.fileno()).st_ino:
            os.remove(pending)
            return None
        taken = kept + current[len(data):]
        try:
            with open(temporary, "wb") as handle:
                os.fchmod(handle.fileno(), mode)
                handle.write(taken)
                handle.flush()
                os.fsync(handle.fileno())
            if os.pread(old.fileno(), os.fstat(old.fileno()).st_size, 0) != current:
                os.remove(pending)
                return None
            os.replace(temporary, notes)
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)
        test_step("after-replace")
        # A writer that opened the old file before the swap may still write into it. Carry its lines over; if it
        # rewrote the old file instead, put that version back and cancel the move.
        seen = current
        for pause in (0, 0.02):
            time.sleep(pause)
            old_now = os.pread(old.fileno(), os.fstat(old.fileno()).st_size, 0)
            if old_now == seen:
                continue
            if old_now.startswith(seen):
                with open(notes, "ab") as handle:
                    handle.write(old_now[len(seen):])
                taken += old_now[len(seen):]
                seen = old_now
                continue
            notes_now = read_bytes(notes) or b""
            later = notes_now[len(taken):] if notes_now.startswith(taken) else b""
            write_atomically(notes, old_now + later, mode)
            os.remove(pending)
            return None
    test_step("after-notes")
    append_to_archive(archive, added)
    test_step("after-archive")
    os.remove(pending)
    return sum(entry.count(b"\n") for entry in moved), sum(map(len, moved))


def archive_old_lines(path, flags):
    """Move older dated lines to the archive when the notes are over the limit. Returns a note for the chat, or ""."""
    flag_id = f"{PART}.archive"
    if not flags.runs(flag_id):
        return ""
    limit = flags.value(f"{flag_id}.above_bytes")
    limit = limit if isinstance(limit, (int, float)) and not isinstance(limit, bool) else ARCHIVE_ABOVE
    archive, pending = archive_path(path), path + ".archive-pending"
    try:
        if os.path.getsize(path) <= limit and not os.path.exists(pending):
            return ""
        header = archive_header(path)
        with open(path + ".archive-lock", "a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return ""  # another run is moving lines right now
            test_step("after-lock")
            if os.path.exists(pending):
                finish_pending(path, archive, pending, header)
                if os.path.exists(pending):
                    return ""
            if os.path.getsize(path) <= limit:
                return ""
            moved = move_old_lines(path, archive, pending, header)
    except (OSError, ValueError):  # the call runs; the next one tries again
        return ""
    if moved is None:
        return ""
    lines, size = moved
    return flags.text(flag_id).format(lines=lines, kb=max(1, size // 1024), archive=archive)


# the handlers

def before_agent(hook_input, flags, answer):
    tool_input = hook_input.get("tool_input")
    if not isinstance(tool_input, dict):
        return
    prompt = tool_input.get("prompt")
    prompt = prompt if isinstance(prompt, str) else ""
    path = notes_path(hook_input, flags)
    if path is not None:
        answer.add_context(archive_old_lines(path, flags))
    if path is not None and flags.runs(f"{PART}.brief_names_file"):
        create(path, flags)
        if not names_file(prompt, path):
            answer.refuse(flags.text(f"{PART}.brief_names_file").format(path=path))
            return
        answer.add_context(size_warning(path, flags))
    if (flags.runs(f"{PART}.stay_line") and hook_input.get("permission_mode") != "auto"
            and orders_background(prompt) and not says_stay(prompt)):
        line = flags.text(f"{PART}.stay_line")
        answer.rewrite(dict(tool_input, prompt=prompt.rstrip() + "\n\n" + line))
        if flags.runs(f"{PART}.stay_line.tell_sender"):
            answer.add_context(flags.text(f"{PART}.stay_line.tell_sender").format(line=line))


def after_message(hook_input, flags, answer):
    tool_input = hook_input.get("tool_input")
    if not flags.runs(f"{PART}.broadcast") or not isinstance(tool_input, dict):
        return
    message = tool_input.get("message")
    if not isinstance(message, str) or not RULE.search(message):
        return
    if str(tool_input.get("to") or "").startswith("uds:"):
        return
    if REMOTE.search(json.dumps(hook_input.get("tool_response"), ensure_ascii=False)):
        return
    answer.add_context(flags.text(f"{PART}.broadcast"))


def handle(event, hook_input, flags, answer):
    if event == "PreToolUse" and hook_input.get("tool_name") == "Agent" and not hook_input.get("agent_id"):
        before_agent(hook_input, flags, answer)
    elif event == "PostToolUse" and hook_input.get("tool_name") == "SendMessage":
        after_message(hook_input, flags, answer)


def doctor(flags):
    """What the step's doctor says: where the notes are and whether briefs are checked."""
    pattern = flags.value(f"{PART}.path") or DEFAULT_PATH
    if flags.runs(f"{PART}.brief_names_file"):
        return [("note", f"every agent brief must name the chat's notes file, which is {pattern}.")]
    return [("note", f"agent briefs are not checked, because {PART}.brief_names_file is off. The notes file "
                     f"is {pattern}.")]

"""Add or remove ledger lines, so chats that share one ledger never lose a line.

    ledger append <ledger file> <section> <line> [--list <name>]
    ledger remove <ledger file> <line> [<line> ...]
    ledger learned <ledger file> <section> <name> --file <path> --rule <first words> --when <text> --proof <text>
    ledger lessons <ledger file>

Edit and Write take no lock, so two chats that write a few milliseconds apart
can drop a line with no error. This step holds a lock in hub's state folder,
one for each ledger file, while it reads, changes and writes the ledger. It
writes through a temp file and a rename, and starts again when a writer
without the lock changed the ledger meanwhile.

append adds the line at the end of "## <section>", or of its "### <name>"
list. A missing section goes before "## Findings", or at the end of the file.
A missing list goes at the end of its section. A line that does not start
with "- " or "|" gets "- " in front. remove takes out each line that reads
exactly so, and writes nothing unless every line is there exactly once.

A project gets its ledger with its first item. append makes a missing ledger,
under the same lock, only when it is the calling chat's own project ledger:
the ledger name in the folder of that chat's transcript. Any other missing
path is refused, and remove never makes a ledger. Exit 0 when written, 1
when refused, with the reason on stderr. HUB_TEST_LEDGER_GAP (seconds) widens
the time between the read and the write, so a test can show the race the lock
stops.

learned records a rule hub-learn wrote into the user's own file as one
"Learned" line, and replaces an older line of that name in the section with
the correction lines that named it. lessons only reads, and prints each
lesson that needs a look with its verdict (lib/hub/lessons.py).
"""
import argparse
import datetime
import glob
import hashlib
import os
import re
import sys
import time

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import board, clock, files, lessons, links, resolve  # noqa: E402

TEXT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "text")
TRIES = 5  # reads before the step gives up on a ledger that a writer without the lock keeps changing
LOCK_WAIT = 30  # seconds a write waits for another chat's write to the same ledger
TEST_GAP = "HUB_TEST_LEDGER_GAP"  # tests only: seconds between the read and the write
FINDINGS = "Findings"
LEDGER_NAME_FLAG = "context_budget.store_size.ledger"  # the one place hub names the ledger file
SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


class Refused(Exception):
    """A write the step does not make, with the line that says why."""


def text(name, /, **values):
    with open(os.path.join(TEXT_DIR, f"ledger_{name}.md"), encoding="utf-8") as handle:
        line = handle.read().strip()
    return line.format(**values) if values else line


def parser():
    top = argparse.ArgumentParser(prog="ledger", description="Add or remove ledger lines under a lock.")
    commands = top.add_subparsers(dest="command", required=True, metavar="command")
    append = commands.add_parser("append", help="add a line at the end of a section, or of a list in it")
    append.add_argument("ledger", help="the ledger file")
    append.add_argument("section", help='the "## " heading, without the hashes')
    append.add_argument("line")
    append.add_argument("--list", dest="list_name", help='a "### " heading in the section, without the hashes')
    remove = commands.add_parser("remove", help="remove lines that read exactly so")
    remove.add_argument("ledger", help="the ledger file")
    remove.add_argument("lines", nargs="+", metavar="line")
    learned = commands.add_parser("learned", help="record a lesson: a rule hub-learn wrote into a file")
    learned.add_argument("ledger", help="the ledger file")
    learned.add_argument("section", help='the "## " heading, without the hashes')
    learned.add_argument("name", help="a short name of small letters, digits and hyphens")
    learned.add_argument("--file", default="", help="the file that holds the rule")
    learned.add_argument("--rule", default="", help="the rule's first words")
    learned.add_argument("--when", default="", help="when the rule applies")
    learned.add_argument("--proof", action="append", default=[], help="the user's words, once for each correction")
    lessons_command = commands.add_parser("lessons", help="print the lessons that need a look")
    lessons_command.add_argument("ledger", help="the ledger file")
    return top


# finding the place for a line

def section_end(lines, start, level):
    """The index after the last line under lines[start], up to the next heading of this level or higher."""
    for index in range(start + 1, len(lines)):
        stripped = lines[index].lstrip()
        if stripped.startswith("#") and len(stripped) - len(stripped.lstrip("#")) <= level:
            return index
    return len(lines)


def find(lines, title, start=0, end=None):
    end = len(lines) if end is None else end
    return next((index for index in range(start, end) if lines[index].strip() == title), None)


def after_content(lines, start, end):
    """The index after the last line with text in lines[start:end], so the blank lines before a heading stay."""
    while end > start and not lines[end - 1].strip():
        end -= 1
    return end


def added(ledger_text, section, list_name, line):
    lines = ledger_text.split("\n")
    section_at = find(lines, f"## {section}")
    if section_at is None:
        findings_at = find(lines, f"## {FINDINGS}") if section != FINDINGS else None
        block = [f"## {section}"] + ([f"### {list_name}"] if list_name else []) + [line]
        if findings_at is None:
            at = after_content(lines, 0, len(lines))
            return "\n".join(lines[:at] + [""] + block + lines[at:])
        return "\n".join(lines[:findings_at] + block + [""] + lines[findings_at:])
    end = section_end(lines, section_at, 2)
    if list_name:
        list_at = find(lines, f"### {list_name}", section_at + 1, end)
        if list_at is None:
            at = after_content(lines, section_at + 1, end)
            return "\n".join(lines[:at] + [f"### {list_name}", line] + lines[at:])
        at = after_content(lines, list_at + 1, section_end(lines, list_at, 3))
    else:
        first_list = next((index for index in range(section_at + 1, end) if lines[index].lstrip().startswith("###")),
                          end)
        at = after_content(lines, section_at + 1, first_list)
    return "\n".join(lines[:at] + [line] + lines[at:])


def removed(ledger_text, targets):
    lines = ledger_text.split("\n")
    for target in targets:
        hits = [index for index, existing in enumerate(lines) if existing.strip() == target.strip()]
        if len(hits) != 1:
            raise Refused(text("remove_count", count=len(hits), line=target.strip()))
        del lines[hits[0]]
    return "\n".join(lines)


# the chat's own ledger

def own_session():
    """The session of the chat that runs the step: Claude Code's variable in a tool call, else its parent process."""
    found = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    return found if SESSION_ID.fullmatch(found) else board.own_session()


def own_ledger():
    """(the calling chat's own project ledger, or None, and the line that says why a new one is refused)."""
    session = own_session()
    if not session:
        return None, text("no_chat")
    pattern = os.path.join(glob.escape(links.claude_dir()), "projects", "*", glob.escape(session) + ".jsonl")
    transcripts = glob.glob(pattern)
    if len(transcripts) != 1:
        return None, text("no_chat")
    flags = resolve.in_memory(os.getcwd())["claude_code"]["flags"]
    name = os.path.basename(str((flags.get(LEDGER_NAME_FLAG) or {}).get("value") or "ledger.md"))
    path = os.path.join(os.path.realpath(os.path.dirname(transcripts[0])), name)
    return path, text("not_own", path=path)


# the locked write

def lock_name(path):
    return "ledger-" + hashlib.sha256(path.encode("utf-8")).hexdigest()[:16] + ".lock"


def write(path, change, may_create=False):
    """Read, change and write the ledger while holding its lock. A change that raises Refused writes nothing.

    With may_create, a missing ledger starts as the header, so two chats that add the first lines at once
    make one file that holds both.
    """
    gap = float(os.environ.get(TEST_GAP) or 0)
    try:
        with files.locked(lock_name(path), wait=LOCK_WAIT):
            for _ in range(TRIES):
                before = files.read_text(path)
                if before is None and not may_create:
                    raise Refused(text("missing", path=path))
                after = change(text("header") + "\n" if before is None else before)
                time.sleep(gap)
                if files.read_text(path) != before:
                    continue
                files.write_text(path, after)
                return
    except TimeoutError:
        raise Refused(text("locked", seconds=LOCK_WAIT)) from None
    raise Refused(text("kept_changing", tries=TRIES))


def one_line(value):
    return "\n" not in value and "\r" not in value


def may_create(path):
    """Whether a missing ledger may be made: only the calling chat's own project ledger."""
    if os.path.isfile(path):
        return False
    own, why_not = own_ledger()
    if path != own:
        raise Refused(text("missing", path=path) + " " + why_not)
    return True


def append(arguments, path):
    section, line = arguments.section.strip(), arguments.line.strip()
    list_name = arguments.list_name.strip() if arguments.list_name else None
    if not section or not line or arguments.list_name is not None and not list_name:
        raise Refused(text("empty"))
    if not all(one_line(value) for value in (arguments.section, arguments.line, arguments.list_name or "")):
        raise Refused(text("one_line"))
    line = line if line.startswith(("- ", "|")) else "- " + line
    write(path, lambda ledger_text: added(ledger_text, section, list_name, line), may_create(path))
    return text("added", section=section + (f" / {list_name}" if list_name else ""), path=path)


def remove(arguments, path):
    if not all(line.strip() and one_line(line) for line in arguments.lines):
        raise Refused(text("one_line"))
    write(path, lambda ledger_text: removed(ledger_text, arguments.lines))
    return text("removed", count=len(arguments.lines), path=path)


def today():
    return datetime.date.fromtimestamp(clock.epoch())  # in the system's time zone


def lesson_section(ledger_text, section):
    """The heading a lesson goes under: the section as given, or the one heading `ledger lessons` prints that way,
    since the printed form drops hidden characters and runs of spaces, turns " into ' and cuts long titles."""
    titles = [title for title, _ in lessons.sections(ledger_text)[1:]]
    printed = sorted({title for title in titles if lessons.printed(title) == section})
    if section in titles or not printed:
        return section
    if len(printed) > 1:
        raise Refused(text("lesson_two_sections", section=section))
    return printed[0]


def learned(arguments, path):
    section, name, home = arguments.section.strip(), arguments.name.strip(), files.home()
    proofs = [proof for proof in arguments.proof if board.clean(proof)]
    if not (section and one_line(arguments.section) and lessons.NAME.fullmatch(arguments.name)
            and arguments.file.strip() and board.clean(arguments.rule) and board.clean(arguments.when)
            and proofs and len(proofs) == len(arguments.proof)):
        raise Refused(text("lesson_needs"))
    rules = os.path.realpath(os.path.expanduser(arguments.file.strip()))
    shown = lessons.shown_path(rules, os.path.realpath(home))
    if len(shown) > lessons.VALUE_CHARS:
        raise Refused(text("lesson_needs"))
    if not lessons.holds_rule(rules, arguments.rule, home):
        raise Refused(text("lesson_no_rule", rule=lessons.first_words(arguments.rule), file=rules))
    on_day = today()
    line = lessons.learned_line(on_day, name, shown, arguments.rule, arguments.when, proofs)
    if not reads_back(line, home):
        raise Refused(text("lesson_unstored", file=rules))
    replaced, heading = [], [section]

    def change(ledger_text):
        heading[:] = [lesson_section(ledger_text, section)]
        replaced[:] = lessons.lesson_lines(ledger_text, heading[0], name)
        return added(lessons.without(ledger_text, heading[0], name), heading[0], None, line)

    write(path, change, may_create(path))
    day_of_check = on_day + datetime.timedelta(days=lessons.LESSON_DAYS)
    said = text("learned", name=name, section=heading[0], path=path, day=day_of_check.isoformat())
    gone = [board.clean(old, None) for old in replaced]
    return "\n".join([said + " " + text("learned_again"), *gone]) if gone else said


def reads_back(line, home):
    """Whether `ledger lessons` would find the rule from the stored line, the same way lesson_blocks checks it.
    Quoting folds runs of spaces and turns a double quote into ', so a stored path can name another file."""
    match = lessons.LEARNED.match(line)
    real_home = os.path.realpath(home)
    return bool(match) and lessons.holds_rule(lessons.full_path(match.group(3), real_home), match.group(4), home)


def lesson_blocks(path):
    """The blocks `ledger lessons` prints for the ledger at path, also what the start line counts."""
    ledger_text = files.read_text(path)
    if ledger_text is None:
        return None
    home = os.path.realpath(files.home())
    return lessons.to_look_at(ledger_text,
                              lambda shown, rule: lessons.holds_rule(lessons.full_path(shown, home), rule, home),
                              today(), text)


def show_lessons(arguments, path):
    blocks = lesson_blocks(path)
    if blocks is None:
        raise Refused(text("missing", path=path))
    return "\n\n".join([text("lesson_notes"), *(blocks or [text("lesson_none")])])


def main(argv):
    arguments = parser().parse_args(argv)
    path = os.path.realpath(os.path.expanduser(arguments.ledger))
    try:
        if os.path.exists(path) and not os.path.isfile(path):
            raise Refused(text("missing", path=path))
        steps = {"append": append, "remove": remove, "learned": learned, "lessons": show_lessons}
        print(steps[arguments.command](arguments, path))
    except Refused as refusal:
        print(str(refusal), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

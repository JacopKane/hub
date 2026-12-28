"""Lessons in the project ledger: was a learned rule followed by the same correction again?

hub-learn records each rule it writes into the user's own file as one line:

    - Learned 2026-12-20 [water-plan] file "~/.claude/rules/garden.md" rule "Say which bed" when "..." proof "..."

A later correction of the same thing is "- Correction again <date> [<name>] ...", and an objection to the rule
"- Correction against <date> [<name>] ...". Only lines in the lesson's own section, dated from the lesson's date
on, count. The verdict is hurt (an objection), no effect (a correction), unclear (neither after LESSON_DAYS), or
none when the rule's first words are no longer in its file.

The coordinator also keeps the user's own words in a "### What the user wants" list, one line each, such as

    - Wish 2026-12-28 "keep every Seed Planner date in my time zone" said 3 times; lesson time-zone

The kind is Struggle, Wish, Goal or Leaning. The learn hook shows these lines at the coordinator's start
(picture_lines), and they never age, like a live lesson's lines. Everything here is pure except rule_text, which
reads the rules file. The context budget hook imports this module for ageless() only.
"""
import datetime
import itertools
import os
import re
import stat

LESSON_DAYS = 60
NAME = re.compile(r"[a-z0-9-]{1,40}")
HEAD = re.compile(r"^- (Learned|Correction again|Correction against) \S+ \[([^\]]*)\]")
LEARNED = re.compile(r'^- Learned (\d{4}-\d{2}-\d{2}) \[([a-z0-9-]{1,40})\] file "([^"]*)" rule "([^"]+)" '
                     r'when "([^"]*)" proof ("[^"]*"(?:, "[^"]*")*)$')
CORRECTION = re.compile(r"^- Correction (again|against) (\d{4}-\d{2}-\d{2}) \[([a-z0-9-]{1,40})\](?: .*)?$")
PICTURE_LIST = "### What the user wants"
PICTURE_HEAD = re.compile(r"^- (Struggle|Wish|Goal|Leaning) \d{4}-\d{2}-\d{2} ")
VALUE_CHARS = 120
RULE_CHARS = 80
MOST_BYTES = 1_000_000  # of a rules file hub reads


def day(text):
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        return None


def printed(value):
    """A stored value as `ledger lessons` prints it inside quotes."""
    from hub import board
    return board.in_quotes(board.clean(value, VALUE_CHARS))


def quoted(value):
    return '"' + printed(value) + '"'


def first_words(rule):
    from hub import board
    return board.in_quotes(board.clean(rule, None))[:RULE_CHARS].strip()


def squeezed(text):
    """Text as the rule check compares it: one kind of quote, no hidden characters or spaces, and no case."""
    from hub import board
    return "".join(board.in_quotes(board.clean(text, None)).split()).casefold()


def learned_line(on_day, name, file, rule, when, proofs):
    return (f"- Learned {on_day.isoformat()} [{name}] file {quoted(file)} rule {quoted(first_words(rule))} "
            f"when {quoted(when)} proof " + ", ".join(quoted(proof) for proof in proofs))


def sections(ledger_text):
    """[(section title, [lines])] in order, with the lines before the first section under ""."""
    found = [("", [])]
    for line in ledger_text.split("\n"):
        if line.startswith("## "):
            found.append((line[3:].strip(), []))
        else:
            found[-1][1].append(line)
    return found


def names_in(lines):
    return {match.group(2) for match in map(HEAD.match, lines) if match and match.group(1) == "Learned"}


def lesson_marks(ledger_text, section, name):
    """[(line, whether it is the lesson's Learned line or a correction line that names it in that section)]."""
    marks, current = [], ""
    for line in ledger_text.split("\n"):
        current = line[3:].strip() if line.startswith("## ") else current
        match = HEAD.match(line.strip())
        marks.append((line, bool(current == section and match and match.group(2) == name)))
    return marks


def without(ledger_text, section, name):
    """The ledger without the lesson's Learned line and the correction lines that name it in that section."""
    return "\n".join(line for line, of_lesson in lesson_marks(ledger_text, section, name) if not of_lesson)


def lesson_lines(ledger_text, section, name):
    """The lines without() takes out, as they stand."""
    return [line for line, of_lesson in lesson_marks(ledger_text, section, name) if of_lesson]


def ageless(lines):
    """The indexes of the ledger lines that do not age: a live lesson's Learned line and the corrections that name
    it, and the lines of the "What the user wants" list."""
    live = names_in(line.strip() for line in lines)
    return {index for index, line in enumerate(lines)
            if (match := HEAD.match(line.strip())) and match.group(2) in live} | picture_indexes(lines)


def heading_level(line):
    stripped = line.lstrip()
    return len(stripped) - len(stripped.lstrip("#")) if stripped.startswith("#") else 0


def list_after(current, line):
    """The "##" or "###" heading a line sits under, given the one the line before it sat under."""
    return line.strip() if 0 < heading_level(line) <= 3 else current


def picture_indexes(lines):
    """The indexes of the lines in a "What the user wants" list that start with a kind and a day."""
    headings = itertools.accumulate(lines, list_after, initial="")
    return {index for index, (line, heading) in enumerate(zip(lines, itertools.islice(headings, 1, None)))
            if heading == PICTURE_LIST and PICTURE_HEAD.match(line.strip())}


def picture_lines(ledger_text):
    """Each line of the list as the start text shows it: inside double quotes, with no hidden characters, and the
    user's own double quotes made single, so a line can not end hub's quotes. No line is cut."""
    from hub import board
    lines = ledger_text.split("\n")
    return ['- "' + board.in_quotes(board.clean(lines[index].strip()[2:], None)) + '"'
            for index in sorted(picture_indexes(lines))]


def entries(lines):
    """(lessons, corrections, broken heads) of one section."""
    heads = [(line.strip(), HEAD.match(line.strip())) for line in lines]
    learned = [(line, LEARNED.match(line)) for line, head in heads if head and head.group(1) == "Learned"]
    corrections = [(line, CORRECTION.match(line)) for line, head in heads if head and head.group(1) != "Learned"]
    lessons = {match.group(2): match for _, match in learned if match and day(match.group(1))}
    broken = [line for line, match in learned if not (match and day(match.group(1)))]
    broken += [line for line, match in corrections if match and match.group(3) in lessons and not day(match.group(2))]
    broken += [line for line, match in corrections if not match and HEAD.match(line).group(2) in lessons]
    kept = [(match.group(1), day(match.group(2)), match.group(3)) for _, match in corrections
            if match and day(match.group(2)) and match.group(3) in lessons]
    return lessons, kept, broken


def verdict(lesson, corrections, rule_found, today):
    """("gone" | "hurt" | "no effect" | "unclear" | None, count)."""
    since = day(lesson.group(1))
    counted = [kind for kind, on_day, name in corrections if name == lesson.group(2) and on_day >= since]
    if not rule_found:
        return "gone", 0
    if "against" in counted:
        return "hurt", counted.count("against")
    if "again" in counted:
        return "no effect", counted.count("again")
    return ("unclear", LESSON_DAYS) if (today - since).days >= LESSON_DAYS else (None, 0)


def to_look_at(ledger_text, rule_found, today, texts):
    """One printed block for each lesson that needs a look and each entry hub cannot read.

    rule_found(file, rule) says whether the rule's first words are still in its file. texts(name, **values) gives
    a line of the step's texts.
    """
    blocks = []
    for section, lines in sections(ledger_text):
        lessons, corrections, broken = entries(lines)
        for name, lesson in lessons.items():
            kind, count = verdict(lesson, corrections, rule_found(lesson.group(3), lesson.group(4)), today)
            if kind:
                blocks.append(block(section, lesson, kind, count, texts))
        blocks += [texts("lesson_broken", start=start_of(line)) for line in broken]
    return blocks


def start_of(line):
    from hub import board
    end = line.find("]")
    return board.in_quotes(board.clean(line[:end + 1] if 0 < end < 80 else line, 80))


def plural(count, one, many):
    return f"{count} {one if count == 1 else many}"


def block(section, lesson, kind, count, texts):
    """The section is named in the first line, so a keep from another chat records the lesson in the same section."""
    name, since, when = lesson.group(2), lesson.group(1), lesson.group(5)
    file, rule, section = map(printed, (lesson.group(3), lesson.group(4), section))
    proofs = ", ".join(quoted(proof) for proof in re.findall(r'"([^"]*)"', lesson.group(6)))
    first = {"gone": lambda: texts("lesson_gone", name=name, section=section, file=file),
             "hurt": lambda: texts("lesson_hurt", name=name, section=section, date=since,
                                   objections=plural(count, "objection", "objections")),
             "no effect": lambda: texts("lesson_no_effect", name=name, section=section, date=since,
                                        corrections=plural(count, "more correction", "more corrections")),
             "unclear": lambda: texts("lesson_unclear", name=name, section=section, days=count)}[kind]()
    where = texts("lesson_rule", rule=rule, file=file, when=printed(when), proofs=proofs)
    last = {"hurt": "lesson_ask_hurt", "no effect": "lesson_ask"}.get(kind, "lesson_tell")
    return "\n".join((first, where, texts(last)))


# the one place that reads a rules file

def shown_path(path, home):
    return "~" + path[len(home):] if home and (path == home or path.startswith(home + os.sep)) else path


def full_path(shown, home):
    return home + shown[1:] if shown.startswith("~/") or shown == "~" else shown


def rule_text(path, home):
    """The text of a regular file of at most MOST_BYTES under the home folder, or None. Links are followed first,
    so a link out of the home is not read, and a pipe or device is never opened."""
    real, real_home = os.path.realpath(path), os.path.realpath(home)
    if not real.startswith(real_home + os.sep):
        return None
    try:
        found = os.stat(real)
        if not stat.S_ISREG(found.st_mode) or found.st_size > MOST_BYTES:
            return None
        with open(real, "rb") as handle:
            return handle.read(MOST_BYTES).decode("utf-8", "replace")
    except OSError:
        return None


def holds_rule(path, rule, home):
    text = rule_text(path, home)
    return text is not None and squeezed(rule) in squeezed(text)

"""The rules for rows that wait on the user, as pure functions.

A waiting row has a short name the user types to answer it, such as "deck order". The name rules keep that
answer clear. A name is 1 to MAX_NAME_WORDS plain words, never a bare reply such as yes, never only digits, and
never the same as or inside the name of another open row.

match reads one typed message against the waiting rows. A line that starts with a row's name answers that row,
and the lines after it belong to the same answer. When those words hold the name of another waiting row, hub can
not tell where the answer ends, so the message answers none, unless the words are one option's label. Otherwise a
message that names exactly one row answers it, and a message that names several answers none. A row put off with
until is answered only by its name until that time. A bare reply such as yes never picks a row. A short reply that
is the label of one decision's option answers that decision, but an approval's label never does. Words that ask a
question and name none of the row's options ask about the row, so they answer nothing. A line that only copies the
row's board text, such as its name, its question or its answer line, is left out of that check, so a label quoted
from the board never counts as picked. A block the user pasted is never read for row names, options or questions,
so only the words typed around it can answer a row, but an answer keeps the blocks that came with its words.

A step can wait for an answered row. answer_problem says whether that answer lets the step go on. After an approval
only a clear yes does, typed by the user (the row's typed mark) or recorded by the coordinator. After another
question a picked option does. A question that asks for a push, a payment or the like reads as an approval even
without the flag.
"""
import re

from . import prompts

MAX_NAME_WORDS = 6
HEADER_CHARS = 12
SHORT_REPLY_WORDS = 8  # a reply this short or shorter may be an option's label
LINE_START = r"^[\s\"'*>-]*"  # marks a line may start with before a row's name, such as a quote or a list dash
DASHES = chr(0x2013) + chr(0x2014)  # the en and em dash, by code point so the source holds neither
SEPARATOR = re.compile(r"^[\s:,;.\->" + DASHES + "]*")  # what may come between a row's name and its answer
YES = {
    "yes", "y", "yep", "yeah", "yup", "ok", "okay", "k", "go", "go ahead", "do it", "sure", "fine", "sounds good",
    "agreed", "approve", "approved", "recommended", "the recommended one", "recommended one", "first", "the first one",
    "first one", "lgtm", "ship it",
}
NO = {"no", "nope", "n", "hold", "skip", "not now", "later", "wait", "stop"}
HUB_PICKER = "hub"  # who an answer the coordinator picked on its own reads as, never the user
LATER = {"later", "maybe later", "ask me later", "remind me later", "not now"}  # words that put a row off
POLITE = re.compile(r"\s+(?:please|pls|thanks|thank you|thx)$")
NAME_CHARS = re.compile(r"^[\w' -]+$")
# Replies in YES that only point at an option, so they are a clear yes only when that option is the yes option.
POINTS_AT_RECOMMENDED = {"recommended", "the recommended one", "recommended one"}
POINTS_AT_FIRST = {"first", "the first one", "first one"}
YES_LABEL = re.compile(r"(?:yes|approved?)\b")
NO_WORDS = re.compile(r"(?:no|not|hold|don't|do not|wait|stop|later|skip)\b")
APPROVAL_LABEL = re.compile(r"(?:yes|approved?|no|not|hold)\b")
PUBLIC_WORDS = re.compile(
    r"\b(?:push|merge|publish|post|send|delete|pay|buy|deploy|release|ship|submit|transfer|upload|share|invite|tweet|"
    r"remove|cancel|announce|launch|email|reply|comment|purchase|refund|subscribe|revoke|wipe)\b")
RECOMMENDED = re.compile(r"(?<!not )\brecommended\b")
TYPED_BY = "the user's typed message"  # who recorded an answer the user typed in the coordinator chat
THEN_STEP = r'(?:, then "[^"]*" runs)'  # what the board adds to an answer line for each step that waits for it
HELD = 0xF0000  # a pasted block is held as one private use character from here between two NULs, with no word
HELD_MARK = re.compile("\x00([\U000F0000-\U000FFFFD])\x00")


def plain(text):
    """Lower case, curly quotes made straight, one space between words, no punctuation at either end."""
    text = str(text).replace("’", "'").replace("‘", "'").lower()
    return " ".join(text.split()).strip(" .,;:!?\"'")


def held_out(text):
    """(the text with each pasted block on its own line as one held mark, the blocks in order)."""
    blocks = []

    def hold(found):
        blocks.append(found.group(0))
        return f"\n\x00{chr(HELD + len(blocks) - 1)}\x00\n"
    return prompts.PASTE.sub(hold, text), blocks


def without_held(text):
    return HELD_MARK.sub("", text)


def put_back(text, blocks):
    """The text with each held mark replaced by its pasted block again."""
    def block(found):
        index = ord(found.group(1)) - HELD
        return blocks[index] if index < len(blocks) else ""
    return HELD_MARK.sub(block, text)


def without_polite(text):
    return POLITE.sub("", plain(text)).strip(" .,;:!?")


def bare(text):
    """"yes" or "no" when the text is only a bare reply of that kind, else None."""
    text = without_polite(text)
    return "yes" if text in YES else "no" if text in NO else None


def name_pattern(name):
    """A pattern that finds the name as whole words, with any spacing between them."""
    return r"(?<![\w])" + r"\s+".join(re.escape(word) for word in plain(name).split()) + r"(?![\w])"


def same_name(one, other):
    return plain(one) == plain(other)


def overlaps(name, other):
    """Whether one name sits inside the other, so a typed answer could name both."""
    return bool(re.search(name_pattern(name), plain(other)) or re.search(name_pattern(other), plain(name)))


def name_problem(name, open_names):
    """Why the name can not name a waiting row, as a short key, or None when it can."""
    words = plain(name).split()
    if not words:
        return "empty"
    if len(words) > MAX_NAME_WORDS or not NAME_CHARS.match(plain(name)):
        return "words"
    if bare(name):
        return "bare"
    if all(word.isdigit() for word in words):
        return "digits"
    if any(overlaps(name, other) for other in open_names):
        return "taken"
    return None


def option_of(label, leads, preview=None):
    """One option of a waiting row, with what it leads to and an optional preview."""
    option = {"label": " ".join(str(label).split()), "leads": " ".join(str(leads).split())}
    return dict(option, preview=str(preview)) if preview else option


def ask_problem(name, question, options, header, open_names):
    """Why a waiting row can not be added, or None when it can."""
    return name_problem(name, open_names) or (
        "question" if not " ".join(str(question or "").split()) else
        "option" if not options or not all(option["label"] for option in options) else
        "header" if header is not None and not 0 < len(header.strip()) <= HEADER_CHARS else None)


def waiting_row(name, question, options, at, header=None, approval=False, asked=None):
    """A new row that waits on the user."""
    row = {"text": " ".join(str(name).split()), "state": "needs_you", "time": at, "from": "hub",
           "question": " ".join(str(question).split()), "options": options,
           "kind": "approval" if approval else "decision", "asked": asked if asked is not None else at}
    return dict(row, header=header.strip()) if header else row


# answers by name: rows are (session, row) pairs, and at is now

def is_time(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def put_off(task, at):
    """Whether the row waits for a later time it was put off to, or for a step before it."""
    return (is_time(task.get("until")) and task["until"] > at) or bool((task.get("waits") or {}).get("held"))


def counted(rows, at):
    """The waiting rows that count now: those not put off, and those whose time has come."""
    return [(session, task) for session, task in rows if not put_off(task, at)]


def waiting_since(task, at):
    """When the row began to wait: when it was asked, when the steps before it ended, or the time it was put off to
    once that time came."""
    asked = next((task[key] for key in ("asked", "time") if is_time(task.get(key))), at)
    freed = (task.get("waits") or {}).get("since")
    asked = max(asked, min(freed, at)) if is_time(freed) else asked
    return max(asked, min(task["until"], at)) if is_time(task.get("until")) else asked


def picked(task, words):
    """The label of the row's option that the words are, or None."""
    return next((option["label"] for option in task.get("options") or []
                 if plain(option.get("label", "")) == plain(words)), None)


def says_later(task, words):
    """Whether an answer only puts the row off. When an option starts with the same words, it picks that option."""
    words = without_polite(words)
    return words in LATER and not any(plain(option.get("label", "")).startswith(words)
                                      for option in task.get("options") or [])


def named_line(line, rows, taken):
    """(row, the words after its name) when the line starts with the name of a row not taken yet, else None."""
    straight = line.replace("’", "'").replace("‘", "'")  # as plain does, since phones type curly ones
    for row in rows:
        found = re.match(LINE_START + name_pattern(row[1]["text"]), straight, re.I)
        if found and not any(row is other for other in taken):
            return row, SEPARATOR.sub("", line[found.end():])
    return None


def by_lines(text, rows):
    """[(row, its lines)] for each row whose name starts a line. The lines after a named line belong to it, and
    the lines before the first one to none. Longer names are tried first, so one never hides inside another."""
    longest_first = sorted(rows, key=lambda row: -len(plain(row[1]["text"])))
    answers = []
    for line in text.splitlines():
        named = named_line(line, longest_first, [row for row, _ in answers])
        if named:
            answers.append((named[0], [named[1]]))
        elif answers:
            answers[-1][1].append(line)
    return answers


def copies_board(task, line):
    """Whether the line only copies the row's board text: its name with marks around it, or the whole of its
    question or of one option's answer line, which shows the label in quotes, what it leads to and each step that
    waits for it, after the name or alone. A line that holds more, such as "approve now" after the question "Now?",
    is the user's own. A label alone is never a copy, since the user types it to pick that option."""
    words = plain(line)
    rest = re.sub(name_pattern(task["text"]), "", words)
    question = plain(task.get("question") or "")
    shown = [re.escape(question)] if question else []
    for option in task.get("options") or []:
        if option.get("leads"):
            shown.append(re.escape(plain(f'"{option.get("label", "")}" {option["leads"]}')) + THEN_STEP + "*")
        elif option.get("label"):
            shown.append(re.escape(plain(option["label"])) + '"' + THEN_STEP + "+")
    return bool(re.fullmatch(r"[\W_]*(?:\(\w+\))?[\W_]*", rest) and rest != words) or any(
        re.fullmatch(rf"[\W_]*(?:{name_pattern(task['text'])}[\W_]*)?(?:{text})[\W_]*", words) for text in shown)


def asks_back(task, words, text):
    """Whether the user's own words ask a question and name none of the row's options. Own words are the lines
    that hold a letter or digit and copy none of the row's board text, from the words after its name, else from the
    whole message. A message with no such line, such as the name with a question mark, is read as it stands."""
    def own(said):
        return " ".join(line for line in said.splitlines() if re.search(r"\w", line) and not copies_board(task, line))
    said = without_held(own(words) or own(text) or text)
    return said.rstrip().endswith("?") and not any(
        plain(option.get("label", "")) and re.search(name_pattern(option["label"]), plain(said))
        for option in task.get("options") or [])


def answer_of(row, words, text):
    """One answer as (session, row, the user's words, the picked label or None). A name with no words after it
    takes the whole message. Held marks of pasted blocks stay in the words, and the label is picked without them."""
    session, task = row
    said = words.strip() or text.strip()
    return session, task, said, picked(task, without_held(said))


def unsorted_rows(answers, rows):
    """The rows of every answer, plus the other rows that the words of an answer name, when there is such a row, else
    []. An option's label may name another row, so a picked option is always clear."""
    def named_in(words, own):
        return [row for row in rows if not same_name(row[1]["text"], own["text"])
                and re.search(name_pattern(row[1]["text"]), plain(words))]
    others = [row for _, task, words, label in answers if not label for row in named_in(words, task)]
    return [row for row in rows if any(row[1] is task for _, task, _, _ in answers)
            or any(row is other for other in others)] if others else []


def match(text, rows, at):
    """What one typed message does to the waiting rows: ("answers", [answer_of]), ("several", rows),
    ("unclear", rows, why) with why "bare", "label" or "approval", or ("none", None). It reads, and changes nothing.
    Each pasted block is held out while the rows are matched, and put back into the words of each answer."""
    text, blocks = held_out(str(text))
    typed = without_held(text)
    if not rows or not typed.strip():
        return ("none", None)

    def answered(answers):
        return ("answers", [(session, task, put_back(words, blocks), label) for session, task, words, label in answers])
    lines = by_lines(text, rows)
    shared = [row for row in rows if any(same_name(row[1]["text"], named[1]["text"]) for named, _ in lines)
              and sum(same_name(row[1]["text"], other[1]["text"]) for other in rows) > 1]
    if shared:  # a name that two rows share, as an older hub or a hand-written ledger could leave, picks neither
        return ("several", shared)
    if lines:
        answers = [answer for answer in (answer_of(row, "\n".join(said), text) for row, said in lines)
                   if not asks_back(answer[1], answer[2], text)]
        if not answers:
            return ("none", None)
        unsorted = unsorted_rows(answers, rows)
        return ("several", unsorted) if unsorted else answered(answers)
    named = [row for row in rows if re.search(name_pattern(row[1]["text"]), plain(text))]
    if len(named) == 1:
        return ("none", None) if asks_back(named[0][1], text, text) else answered([answer_of(named[0], text, text)])
    if named:
        return ("several", named)
    waiting = counted(rows, at)
    if not waiting:
        return ("none", None)
    if bare(typed):
        return ("unclear", waiting, "bare")
    if len(plain(typed).split()) > SHORT_REPLY_WORDS:
        return ("none", None)
    labelled = [row for row in waiting if picked(row[1], typed)]
    if len(labelled) == 1 and not reads_as_approval(labelled[0][1]):
        return answered([answer_of(labelled[0], text, text)])
    if labelled:
        return ("unclear", labelled, "approval" if any(reads_as_approval(task) for _, task in labelled)
                else "label")
    return ("none", None)


# what an answer means for the step that waits for it

def plainly_yes(text):
    """Whether the text is a plain yes that points at no option."""
    return bare(text) == "yes" and without_polite(text) not in POINTS_AT_RECOMMENDED | POINTS_AT_FIRST


def yes_options(options):
    """The labels that are a plain yes or start with yes or approve."""
    return [option["label"] for option in options or []
            if plainly_yes(option["label"]) or YES_LABEL.match(plain(option["label"]))]


def reads_as_approval(task):
    """Whether the row asks for a yes: it was asked as an approval, or its labels or question sound like one."""
    labels = [option["label"] for option in task.get("options") or []]
    return task.get("kind") == "approval" or any(
        bare(label) or APPROVAL_LABEL.match(plain(label)) or PUBLIC_WORDS.search(plain(label)) for label in labels) \
        or bool(PUBLIC_WORDS.search(plain(task.get("question") or "")))


def pointed_label(words, options):
    """The label that "first" or "recommended" points at, or None when the words are neither."""
    labels = [option["label"] for option in options or []]
    words = without_polite(words)
    if words not in POINTS_AT_RECOMMENDED | POINTS_AT_FIRST or not labels:
        return None
    marked = [label for label in labels if RECOMMENDED.search(plain(label))] if words in POINTS_AT_RECOMMENDED else []
    return (marked or labels)[0]


def chosen_label(task):
    """The label of the option the answer picked, from the pick or from words that are a label."""
    return picked(task, task.get("pick") or "") or picked(task, task.get("answer") or "")


def clear_yes(task):
    """Whether an approval's answer is a plain yes or its one yes option. Two yes options make it unclear."""
    words, yes_labels = task.get("answer") or "", yes_options(task.get("options"))
    if len(yes_labels) > 1:
        return False
    label = chosen_label(task) or pointed_label(words, task.get("options"))
    return [label] == yes_labels and not NO_WORDS.match(plain(words)) if label else plainly_yes(words)


def other_speaker(task, from_user):
    """The chat whose words the answer holds, HUB_PICKER for hub's own pick, "" when hub can not tell, or None when
    they are the user's. Only the typed mark says that the user typed them, since a chat can have any name, TYPED_BY
    too. from_user says whether a chat's name speaks for the user."""
    by = task.get("by") or ""
    if task.get("hub_pick") is True:
        return HUB_PICKER
    if task.get("typed") is True:
        return None
    return "" if not by or same_name(by, TYPED_BY) else None if from_user(by) else by


def answer_problem(task, from_user):
    """Why an answered row does not let the next step go on, as (word, value), or None when it does."""
    approval, words = reads_as_approval(task), task.get("answer") or ""
    goes_on = clear_yes(task) if approval else bool(chosen_label(task))
    if goes_on and not approval:
        return None
    other = other_speaker(task, from_user)
    if other is None:
        return None if goes_on else ("said", words)
    return ("unsure_who", "") if not other else ("recorded_yes", other) if goes_on else ("answered", [other, words])

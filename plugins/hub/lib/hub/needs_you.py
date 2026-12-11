"""The rules for rows that wait on the user, as pure functions.

A waiting row has a short name the user types to answer it, such as "deck order". The name rules keep that
answer clear. A name is 1 to MAX_NAME_WORDS plain words, never a bare reply such as yes, never only digits, and
never the same as or inside the name of another open row.
"""
import re

MAX_NAME_WORDS = 6
HEADER_CHARS = 12
YES = {
    "yes", "y", "yep", "yeah", "yup", "ok", "okay", "k", "go", "go ahead", "do it", "sure", "fine", "sounds good",
    "agreed", "approve", "approved", "recommended", "the recommended one", "recommended one", "first", "the first one",
    "first one", "lgtm", "ship it",
}
NO = {"no", "nope", "n", "hold", "skip", "not now", "later", "wait", "stop"}
POLITE = re.compile(r"\s+(?:please|pls|thanks|thank you|thx)$")
NAME_CHARS = re.compile(r"^[\w' -]+$")


def plain(text):
    """Lower case, curly quotes made straight, one space between words, no punctuation at either end."""
    text = str(text).replace("’", "'").replace("‘", "'").lower()
    return " ".join(text.split()).strip(" .,;:!?\"'")


def bare(text):
    """"yes" or "no" when the text is only a bare reply of that kind, else None."""
    text = POLITE.sub("", plain(text)).strip(" .,;:!?")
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

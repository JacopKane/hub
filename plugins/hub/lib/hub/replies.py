"""The reply watch's rules: what a record may hold, which replies are new and what a note says.

Nothing here reads the state, a clock or the environment. Its lines come from the sweep part's text folder.
replies_state.py holds the store and the steps. Each text of a record comes from outside and may be written by a
stranger, so it is checked, cleaned and only ever shown as data.
"""
import datetime
import functools
import hashlib
import json
import os
import re
import unicodedata

from . import files

TEXT_DIR = os.path.join(files.PARTS_DIR, "sweep", "text")
RECORD_BYTES = 64 * 1024
ROWS_LIMIT = 200
FOLDERS_LIMIT = 20
ROWS_SEEN_LIMIT = 100_000
RAW_NAME_LIMIT = 200
REF_LIMIT = 200
SHOWN_NAME_LIMIT = 40
SHOWN_ABOUT_LIMIT = 40
LABEL_LIMIT = 60
NAMES_IN_NOTE = 10
OLDEST_ROW_DAYS = 15

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}\Z")
FIRE = re.compile(r"[a-z0-9][a-z0-9-]{0,80}-\d{12}\Z", re.ASCII)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z", re.ASCII)
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d\Z", re.ASCII)
# An address, a link, or a bare domain with a common ending. A name such as "dr.sam" stays.
LINK_OR_ADDRESS = re.compile(r"\S*(?:@|://|www\.)\S*|\S*\b[a-z0-9-]+\.(?:com|net|org|info|biz|io|ai|app|dev|co|me|ly|"
                             r"gg|xyz|site|online|link|shop|top)\b\S*", re.IGNORECASE)
QUOTES_AND_MARKS = str.maketrans({'"': "'", "\u201c": "'", "\u201d": "'", "`": "'", "<": " ", ">": " "})

READ, NOT_READ = "read", "not_read"
# The reasons a record may give for a folder it could not read, in the order format.md names them.
RECORD_REASONS = ("refused", "signed_out", "wrong_account", "check_by_hand", "not_reachable", "no_tool", "other")
NOT_CHECKED = "NOT CHECKED"


# the part's texts

def say(name, **values):
    """A text of the sweep part, with the step filled in and the values put in."""
    return _filled(name).format(**values) if values else _filled(name)


@functools.lru_cache(maxsize=None)
def _filled(name):
    with open(os.path.join(TEXT_DIR, name + ".md"), encoding="utf-8") as handle:
        return files.fill_step(handle.read().strip())


def table_row(name, key, **values):
    """One row of a key=text table of the sweep part, filled with values."""
    row = dict(line.split("=", 1) for line in _filled(name).splitlines() if "=" in line)[key]
    return row.format(**values) if values else row


def reason(key):
    return table_row("not_checked_reasons", key)


REASONS = {key: reason(key) for key in RECORD_REASONS}
NO_MARKER = reason("no_marker")
NO_ROWS = reason("no_rows")
ROWS_AND_EMPTY = reason("rows_and_empty")
WAS_CUT = reason("cut")
NOT_NAMED = reason("not_named")


class Invalid(ValueError):
    """A record outside its format. Its line names where, and repeats no text a stranger wrote."""

    def __init__(self, key, **values):
        super().__init__(table_row("record_refused_why", key, **values))


# reading JSON from outside

def _pairs_once(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        names = [name for name, _ in pairs]
        twice = next(name for number, name in enumerate(names) if name in names[:number])
        raise Invalid("twice", field=shown_name(twice))
    return data


def _no_constant(_):
    raise Invalid("not_json")


def parse(raw):
    """The JSON object in these bytes, or Invalid."""
    if len(raw) > RECORD_BYTES:
        raise Invalid("too_large", kb=RECORD_BYTES // 1024)
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs_once, parse_constant=_no_constant)
    except Invalid:
        raise
    except (ValueError, RecursionError):
        raise Invalid("not_json") from None
    if not isinstance(data, dict):
        raise Invalid("not_json")
    return data


def _in(name, where):
    return f"{name} of {where}" if where else name


def _object(data, where):
    if not isinstance(data, dict):
        raise Invalid("not_object", field=where)
    return data


def _fields(data, where, needed, optional=()):
    """Refuses a missing field and each field that is not in the format."""
    _object(data, where)
    missing = [name for name in needed if name not in data]
    if missing:
        raise Invalid("missing", field=_in(missing[0], where))
    unknown = [name for name in data if name not in needed and name not in optional]
    if unknown:
        raise Invalid("unknown", field=_in(shown_name(unknown[0]), where))


def _list(data, field, most, least=0):
    if not isinstance(data, list) or not least <= len(data) <= most:
        raise Invalid("not_list", field=field, least=least, most=most)
    return data


def _whole(value, field, most):
    if type(value) is not int or not 0 <= value <= most:
        raise Invalid("not_count", field=field, most=most)
    return value


def _yes_or_no(value, field):
    if type(value) is not bool:
        raise Invalid("not_yes_no", field=field)
    return value


def _matches(pattern, value, key, field):
    if not isinstance(value, str) or not pattern.match(value):
        raise Invalid(key, field=field)
    return value


def _text(value, field, most):
    if not isinstance(value, str) or not 0 < len(value) <= most:
        raise Invalid("not_text", field=field, most=most)
    return value


# the record

def check_record(data, run_day):
    """The record as hub keeps it, or Invalid. run_day is the day of the run, as YYYY-MM-DD."""
    _fields(data, "", ("format", "fire", "folders", "rows"))
    if type(data["format"]) is not int or data["format"] != 1:
        raise Invalid("format")
    fire = _matches(FIRE, data["fire"], "not_name", "fire")
    folders = _record_folders(data)
    return {"fire": fire, "folders": list(folders.values()), "rows": _record_rows(data, folders, run_day)}


def _record_folders(data):
    if isinstance(data["folders"], list) and not data["folders"]:
        raise Invalid("no_folder")
    folders = {}
    for number, folder in enumerate(_list(data["folders"], "folders", FOLDERS_LIMIT, 1), 1):
        where = f"folder {number}"
        state = _object(folder, where).get("state")
        if state == READ:
            _fields(folder, where, ("place", "folder", "label", "state", "marker_seen", "rows_seen",
                                    "empty_text_seen", "cut"))
            for name in ("marker_seen", "empty_text_seen", "cut"):
                _yes_or_no(folder[name], _in(name, where))
            _whole(folder["rows_seen"], _in("rows_seen", where), ROWS_SEEN_LIMIT)
        elif state == NOT_READ:
            _fields(folder, where, ("place", "folder", "label", "state", "reason"))
            if not isinstance(folder["reason"], str) or folder["reason"] not in REASONS:
                raise Invalid("not_one_of", field=_in("reason", where),
                              choices=", ".join(RECORD_REASONS[:-1]) + " or " + RECORD_REASONS[-1])
        else:
            raise Invalid("not_one_of", field=_in("state", where), choices=f"{READ} or {NOT_READ}")
        label = folder["label"]
        if _text(label, _in("label", where), LABEL_LIMIT) != shown_name(label, LABEL_LIMIT):
            raise Invalid("not_text", field=_in("label", where), most=LABEL_LIMIT)
        key = _place(folder, where)
        if key in folders:
            raise Invalid("folder_twice", place=key[0], folder=key[1])
        folders[key] = folder
    return folders


def _place(data, where):
    return (_matches(NAME, data["place"], "not_name", _in("place", where)),
            _matches(NAME, data["folder"], "not_name", _in("folder", where)))


def _record_rows(data, folders, run_day):
    rows, count = [], {}
    for number, row in enumerate(_list(data["rows"], "rows", ROWS_LIMIT), 1):
        where = f"row {number}"
        _fields(row, where, ("place", "folder", "who", "date", "last_is_mine"), ("time", "ref", "about"))
        key = _place(row, where)
        if folders.get(key, {}).get("state") != READ:
            raise Invalid("row_not_read", row=where)
        count[key] = count.get(key, 0) + 1
        if count[key] > folders[key]["rows_seen"]:
            raise Invalid("more_rows", place=key[0], folder=key[1])
        _text(row["who"], _in("who", where), RAW_NAME_LIMIT)
        if "about" in row:
            _text(row["about"], _in("about", where), RAW_NAME_LIMIT)
        if "ref" in row and (_text(row["ref"], _in("ref", where), REF_LIMIT) != files.one_line(row["ref"])):
            raise Invalid("not_text", field=_in("ref", where), most=REF_LIMIT)
        if "time" in row:
            _matches(TIME, row["time"], "not_time", _in("time", where))
        date = _matches(DATE, row["date"], "not_date", _in("date", where))
        if "ref" not in row and "time" not in row:
            raise Invalid("no_ref_or_time", row=where, who=shown_name(row["who"]), date=date)
        age = (_day(run_day, "date") - _day(date, _in("date", where))).days
        if not -1 <= age <= OLDEST_ROW_DAYS:
            raise Invalid("row_date", row=where, days=OLDEST_ROW_DAYS)
        if not _yes_or_no(row["last_is_mine"], _in("last_is_mine", where)):
            rows.append({"place": key[0], "folder": key[1], "who": row["who"], "about": row.get("about"),
                         "ref": row.get("ref"), "date": date, "time": row.get("time")})
    return rows


def _day(value, field):
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise Invalid("not_date", field=field) from None


def why_not_checked(folder):
    """Empty when the folder proves that it was read: its marker, rows or the known empty text, and nothing cut."""
    if folder["state"] == NOT_READ:
        return REASONS[folder["reason"]]
    if not folder["marker_seen"]:
        return NO_MARKER
    if folder["cut"]:
        return WAS_CUT
    if folder["rows_seen"] and folder["empty_text_seen"]:
        return ROWS_AND_EMPTY
    return "" if folder["rows_seen"] or folder["empty_text_seen"] else NO_ROWS


def folder_results(record_folders, watched):
    """Each folder of the record, then each watched folder it leaves out, with the reason it counts as not checked
    or an empty reason. watched is {(place, folder): label}."""
    named = [(folder["place"], folder["folder"]) for folder in record_folders]
    return ([{"place": folder["place"], "folder": folder["folder"], "label": folder["label"],
              "reason": why_not_checked(folder)} for folder in record_folders]
            + [{"place": key[0], "folder": key[1], "label": label, "reason": NOT_NAMED}
               for key, label in watched.items() if key not in named])


def shown_name(raw, limit=SHOWN_NAME_LIMIT):
    """A name from outside on one line, with no quote, address or link, cut to limit letters.

    A stranger picks this text, so it is cleaned and never a reason to refuse the record. A refusal
    would let one strange name hide all the other replies.
    """
    one_line = files.one_line(unicodedata.normalize("NFKC", raw)).translate(QUOTES_AND_MARKS)
    return " ".join(LINK_OR_ADDRESS.sub("(removed)", one_line).split())[:limit].strip() or "(no name)"


# what is new

def row_key(salt, row):
    """A reply's salted hash: its ref, or its writer, date and time. Never its folder or topic, so a reply that
    moves or is read under another topic stays the same reply."""
    if row.get("ref"):
        parts = (salt, "ref", row["ref"])
    else:
        name = files.one_line(unicodedata.normalize("NFKC", row["who"])).casefold()
        parts = (salt, "name", name, row["date"], row["time"] or "")
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


def new_rows(rows, known, salt):
    """(the rows that are in no note yet, newest first, and the known rows with these added)."""
    known, found = dict(known), {}
    for row in sorted(rows, key=lambda row: (row["date"], row["time"] or ""), reverse=True):
        key = row_key(salt, row)
        if key not in known and key not in found:
            found[key] = row
    for key, row in found.items():
        known[key] = {"date": row["date"]}
    return list(found.values()), known


# what a note says

def headline(new, not_checked):
    """Counts only, since it can show on a locked screen."""
    replies = table_row("note_headline", "none") if not new else (
        table_row("note_headline", "reply") if new == 1 else table_row("note_headline", "replies", count=new))
    if not not_checked:
        return replies
    folders = table_row("note_headline", "folder") if not_checked == 1 else \
        table_row("note_headline", "folders", count=not_checked)
    return f"{replies}, {folders}"


def not_checked_folders(folders):
    return [folder for folder in folders if folder["reason"]]


def row_line(row, labels):
    when = " ".join(filter(None, (row["date"], row.get("time"))))
    label = labels.get((row["place"], row["folder"]), row["folder"])
    if row.get("about"):
        return table_row("note_row", "about", who=shown_name(row["who"]),
                         about=shown_name(row["about"], SHOWN_ABOUT_LIMIT), label=label, when=when)
    return table_row("note_row", "plain", who=shown_name(row["who"]), label=label, when=when)


def not_checked_line(folder):
    return say("not_checked", label=folder["label"], reason=folder["reason"])


def note_body(folders, new, watching=None, job=None, chat=None):
    """folders come from folder_results. watching is the list of watched labels, or None for no Watching line.
    job and chat name the watch job and the chat that ran it, for the closing line."""
    labels = {(folder["place"], folder["folder"]): folder["label"] for folder in folders}
    skipped = not_checked_folders(folders)
    more = len(new) - NAMES_IN_NOTE
    return "\n".join(
        [headline(len(new), len(skipped)), say("note_data"), ""]
        + [row_line(row, labels) for row in new[:NAMES_IN_NOTE]]
        + ([say("note_more", count=more)] if more > 0 else [])
        + ([""] if new else [])
        + [not_checked_line(folder) for folder in skipped]
        + ([say("watching", folders=", ".join(watching))] if watching else [])
        + (["", say("note_word", job=job, chat=chat)] if job and chat else []))

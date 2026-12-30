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
ROWS_SEEN_LIMIT = 100_000
RAW_NAME_LIMIT = 200
REF_LIMIT = 200
SHOWN_NAME_LIMIT = 40
SHOWN_ABOUT_LIMIT = 40
LABEL_LIMIT = 60
SHOWN_TITLE_LIMIT = 60
SITE_LIMIT = 60
SAID_LIMIT = 120  # what settled a row, as the board keeps it
EVENT_CHANGES = ("removed", "updated")  # what an answer may say the date watch did to the event hub made for its row
NAMES_IN_NOTE = 10
OLDEST_ROW_DAYS = 15
DATES_BEFORE_RUN = 1  # a date may be one day before the run, or up to a year after it
FACTS_LIMIT = 20
ORDERS_LIMIT = 100  # all brands of one record together
SITES_LIMIT = 3

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}\Z")
FIRE = re.compile(r"[a-z0-9][a-z0-9-]{0,80}-\d{12}\Z", re.ASCII)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z", re.ASCII)
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d\Z", re.ASCII)
# An address, a link, or a bare domain with a common ending. A name such as "dr.sam" stays.
LINK_OR_ADDRESS = re.compile(r"\S*(?:@|://|www\.)\S*|\S*\b[a-z0-9-]+\.(?:com|net|org|info|biz|io|ai|app|dev|co|me|ly|"
                             r"gg|xyz|site|online|link|shop|top)\b\S*", re.IGNORECASE)
QUOTES_AND_MARKS = str.maketrans({'"': "'", "\u201c": "'", "\u201d": "'", "`": "'", "<": " ", ">": " "})

READ, NOT_READ, NOT_DUE = "read", "not_read", "not_due"
# The reasons a record may give for a folder it could not read, in the order format.md names them, then the one the
# date watch's format adds.
RECORD_REASONS = ("refused", "signed_out", "wrong_account", "check_by_hand", "not_reachable", "no_tool", "other",
                  "locked", "busy", "no_permission", "schema", "not_found")
NOT_CHECKED = "NOT CHECKED"
ADDED, THERE, NOT_ADDED = "added", "there", "not_added"
MOVED, REMOVED = "moved", "removed"  # a later message in the invite's own thread changed an event the watch added
CHANGES = (MOVED, REMOVED)
DATE_STATES = (ADDED, THERE, NOT_ADDED, MOVED, REMOVED)
NOT_OWN = "not_own"  # hub gives this state itself, to a change of an event the watch did not add from that thread
TOLD_ORDER = (ADDED, MOVED, REMOVED, NOT_OWN, NOT_ADDED)  # the order a note tells its dates in
LIVE_STATUS = "live_status"
NOT_PROVEN = "not_proven"  # hub gives this reason itself, to an added date with no event id or no read-back
OUT_OF_WINDOW = "out_of_window"
BEHIND_LINK = "behind_link"
DOMAIN_SHAPE = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+\Z", re.ASCII)


# the part's texts

def say(name, **values):
    """A text of the sweep part, with the step filled in and the values put in."""
    return _filled(name).format(**values) if values else _filled(name)


CHECK_SUFFIX = "_check"  # a text's lines about checking at the source, printed right after the text itself


@functools.lru_cache(maxsize=None)
def _filled(name):
    """The text with the step filled in. A text beside it named with CHECK_SUFFIX follows it, so its lines print
    wherever the text prints, and a table's check rows join the table."""
    with open(os.path.join(TEXT_DIR, name + ".md"), encoding="utf-8") as handle:
        text = handle.read().strip()
    check = os.path.join(TEXT_DIR, name + CHECK_SUFFIX + ".md")
    if not name.endswith(CHECK_SUFFIX) and os.path.exists(check):
        with open(check, encoding="utf-8") as handle:
            text += "\n" + handle.read().strip()
    return files.fill_step(text)


def table_row(name, key, **values):
    """One row of a key=text table of the sweep part, filled with values."""
    row = dict(line.split("=", 1) for line in _filled(name).splitlines() if "=" in line)[key]
    return row.format(**values) if values else row


def table_keys(name):
    return tuple(line.split("=", 1)[0] for line in _filled(name).splitlines() if "=" in line)


def reason(key):
    return table_row("not_checked_reasons", key)


REASONS = {key: reason(key) for key in RECORD_REASONS}
NO_MARKER = reason("no_marker")
NO_ROWS = reason("no_rows")
ROWS_AND_EMPTY = reason("rows_and_empty")
WAS_CUT = reason("cut")
# A not added date with a lasting reason lets its folder's marker move. A retry reason keeps the marker, so the next
# run reads that date again.
LASTING_REASONS = table_keys("date_reasons")
RETRY_REASONS = table_keys("date_retry_reasons")
RECORD_DATE_REASONS = LASTING_REASONS + tuple(key for key in RETRY_REASONS if key != NOT_PROVEN)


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


def _list(data, field, most=None, least=0):
    """data when it is a list with no fewer entries than least, and no more than most when most is given."""
    if not isinstance(data, list) or len(data) < least or (most is not None and len(data) > most):
        raise Invalid("not_list" if most is not None else "not_list_from", field=field, least=least, most=most)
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

def check_record(data, run_day, learn=None):
    """The record as hub keeps it, or Invalid. run_day is the day of the run, as YYYY-MM-DD. learn is the job's
    {source: {"synced": bool}} from its last `sweep learn`."""
    _fields(data, "", ("format", "fire", "folders", "rows"),
            ("dates", "answers", "leaves", "vouchers", "facts", "look_from"))
    if type(data["format"]) is not int or data["format"] != 1:
        raise Invalid("format")
    fire = _matches(FIRE, data["fire"], "not_name", "fire")
    folders = _record_folders(data)
    facts, dropped = _record_facts(data, folders, learn or {})
    return {"fire": fire, "folders": list(folders.values()), "rows": _record_rows(data, folders, run_day),
            "dates": _record_dates(data, folders, run_day), "answers": _record_answers(data, folders),
            "leaves": _record_leaves(data), "vouchers": _record_vouchers(data, folders), "facts": facts,
            "dropped_facts": dropped,
            "look_from": _day(_matches(DATE, data["look_from"], "not_date", "look_from"), "look_from").isoformat()
            if "look_from" in data else None}


def _record_folders(data):
    if isinstance(data["folders"], list) and not data["folders"]:
        raise Invalid("no_folder")
    folders = {}
    for number, folder in enumerate(_list(data["folders"], "folders", least=1), 1):
        where = f"folder {number}"
        state = _object(folder, where).get("state")
        if state == READ:
            _fields(folder, where, ("place", "folder", "label", "state", "marker_seen", "rows_seen",
                                    "empty_text_seen", "cut"), ("marker", "preview_threads", "opened_threads"))
            for name in ("marker_seen", "empty_text_seen", "cut"):
                _yes_or_no(folder[name], _in(name, where))
            _whole(folder["rows_seen"], _in("rows_seen", where), ROWS_SEEN_LIMIT)
            if "marker" in folder:
                _one_line_text(folder["marker"], _in("marker", where), REF_LIMIT)
            _preview_threads(folder.get("preview_threads", []), where)
            _opened_threads(folder.get("opened_threads", []), where)
        elif state == NOT_READ:
            _fields(folder, where, ("place", "folder", "label", "state", "reason"))
            _one_of(folder["reason"], REASONS, _in("reason", where))
        elif state == NOT_DUE:
            _fields(folder, where, ("place", "folder", "label", "state"))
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


def _one_of(value, choices, field):
    if not isinstance(value, str) or value not in choices:
        choices = list(choices)
        raise Invalid("not_one_of", field=field,
                      choices=", ".join(choices[:-1]) + " or " + choices[-1] if len(choices) > 1 else choices[0])
    return value


def _one_line_text(value, field, most):
    if _text(value, field, most) != files.one_line(value):
        raise Invalid("not_text", field=field, most=most)
    return value


def _preview_threads(threads, where):
    """The threads of a folder that were read from their preview only, each with its unread count."""
    field = _in("preview_threads", where)
    for number, thread in enumerate(_list(threads, field, ROWS_LIMIT), 1):
        at = f"thread {number} of {field}"
        _fields(thread, at, ("who", "unread"), ("why",))
        _text(thread["who"], _in("who", at), RAW_NAME_LIMIT)
        _whole(thread["unread"], _in("unread", at), ROWS_SEEN_LIMIT)
        if "why" in thread:
            _one_of(thread["why"], (LIVE_STATUS,), _in("why", at))


def _opened_threads(threads, where):
    """The unread chats of a folder that the watch opened, each with whether it could mark it unread again and
    whether it left an unread voice message unplayed."""
    field = _in("opened_threads", where)
    for number, thread in enumerate(_list(threads, field, ROWS_LIMIT), 1):
        at = f"thread {number} of {field}"
        _fields(thread, at, ("who", "marked_unread", "voice_unheard"))
        _text(thread["who"], _in("who", at), RAW_NAME_LIMIT)
        for name in ("marked_unread", "voice_unheard"):
            _yes_or_no(thread[name], _in(name, at))


def _place(data, where):
    return (_matches(NAME, data["place"], "not_name", _in("place", where)),
            _matches(NAME, data["folder"], "not_name", _in("folder", where)))


def _record_rows(data, folders, run_day):
    rows, count = [], {}
    for number, row in enumerate(_list(data["rows"], "rows", ROWS_LIMIT), 1):
        where = f"row {number}"
        _fields(row, where, ("place", "folder", "who", "date", "last_is_mine"),
                ("time", "ref", "about", "urgent", "why"))
        key = _place(row, where)
        if folders.get(key, {}).get("state") != READ:
            raise Invalid("row_not_read", row=where)
        count[key] = count.get(key, 0) + 1
        if count[key] > folders[key]["rows_seen"]:
            raise Invalid("more_rows", place=key[0], folder=key[1])
        _text(row["who"], _in("who", where), RAW_NAME_LIMIT)
        if "about" in row:
            _text(row["about"], _in("about", where), RAW_NAME_LIMIT)
        urgent = _yes_or_no(row.get("urgent", False), _in("urgent", where))
        if "why" in row:
            _text(row["why"], _in("why", where), RAW_NAME_LIMIT)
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
                         "ref": row.get("ref"), "date": date, "time": row.get("time"), "urgent": urgent})
    return rows


def _record_answers(data, folders):
    """The rows that a folder this record marks read has settled. Each has the row and chat as the record names them,
    and what settled it, on one line. A date watch's answer may also say it removed or updated the row's event, and
    whether it read that change back."""
    answers = []
    for number, found in enumerate(_list(data.get("answers", []), "answers", ROWS_LIMIT), 1):
        where = f"answer {number}"
        _fields(found, where, ("place", "folder", "row", "chat", "said"), ("event", "read_back"))
        key = _place(found, where)
        if folders.get(key, {}).get("state") != READ:
            raise Invalid("row_not_read", row=where)
        row = _one_line_text(found["row"], _in("row", where), RAW_NAME_LIMIT)
        chat = _one_line_text(found["chat"], _in("chat", where), RAW_NAME_LIMIT)
        said = shown_name(_one_line_text(found["said"], _in("said", where), SAID_LIMIT), SAID_LIMIT)
        event = _one_of(found["event"], EVENT_CHANGES, _in("event", where)) if "event" in found else None
        read_back = _yes_or_no(found["read_back"], _in("read_back", where)) if "read_back" in found else False
        answers.append({"place": key[0], "folder": key[1], "row": row, "chat": chat, "said": said, "event": event,
                        "read_back": read_back})
    return answers


def _record_dates(data, folders, run_day):
    """The record's dates, each with the state hub tells it by: a date outside the window, unless it is already
    there, moved or removed, is not added because of the window, and an added, moved or removed date with no event id
    or no read-back is not proven."""
    dates = []
    for number, found in enumerate(_list(data.get("dates", []), "dates", ROWS_LIMIT), 1):
        where = f"date {number}"
        _fields(found, where, ("place", "folder", "who", "title", "date", "state"),
                ("time", "ref", "event_id", "read_back", "reason", "site", "overlaps", "voice_after", "row"))
        key = _place(found, where)
        if folders.get(key, {}).get("state") != READ:
            raise Invalid("row_not_read", row=where)
        _text(found["who"], _in("who", where), RAW_NAME_LIMIT)
        _text(found["title"], _in("title", where), RAW_NAME_LIMIT)
        for name in ("ref", "event_id"):
            if name in found:
                _one_line_text(found[name], _in(name, where), REF_LIMIT)
        if "row" in found:
            _one_line_text(found["row"], _in("row", where), RAW_NAME_LIMIT)
        for name in ("site", "overlaps"):
            if name in found:
                _text(found[name], _in(name, where), RAW_NAME_LIMIT)
        for name in ("read_back", "voice_after"):
            if name in found:
                _yes_or_no(found[name], _in(name, where))
        if "time" in found:
            _matches(TIME, found["time"], "not_time", _in("time", where))
        day = _day(_matches(DATE, found["date"], "not_date", _in("date", where)), _in("date", where))
        state = _one_of(found["state"], DATE_STATES, _in("state", where))
        if state == NOT_ADDED:
            if "reason" not in found:
                raise Invalid("missing", field=_in("reason", where))
            _one_of(found["reason"], RECORD_DATE_REASONS, _in("reason", where))
            if found["reason"] == BEHIND_LINK and "site" not in found:
                raise Invalid("missing", field=_in("site", where))
        kept = {"place": key[0], "folder": key[1], "who": found["who"], "title": found["title"],
                "date": found["date"], "time": found.get("time"), "ref": found.get("ref"), "state": state,
                "event_id": found.get("event_id"), "reason": found.get("reason") if state == NOT_ADDED else None,
                "site": found.get("site"), "overlaps": found.get("overlaps"),
                "voice_after": found.get("voice_after", False), "row": found.get("row")}
        dates.append(dict(kept, **told_state(kept, day, found.get("read_back") is True, _day(run_day, "date"))))
    return dates


# leave times

LEAVE_EVENT, NO_ROUTE, SET_ELSEWHERE = "leave_event", "none", "set_elsewhere"
ROUTES = (LEAVE_EVENT, NO_ROUTE, SET_ELSEWHERE)
STARTS = ("stop", "before", "missing")
PLACE_FROM = ("event", "chat")
PUSHES = ("sent", "not_sent", "none")
CLASHES = ("overlap", "too_far")
LEAVE_TITLES = ("leave now for", "leave for")  # a leave event, never a trip of its own
TRIP_NEEDED = ("event_id", "title", "date", "time", "start", "route")
TRIP_OPTIONAL = ("place", "place_from", "who", "label", "minutes", "estimate", "leave_at", "leave_event_id",
                 "reminders_read_back", "push", "bring", "clash", "gone")


def is_leave_event(title):
    return _plain(title).startswith(LEAVE_TITLES)


def _record_leaves(data):
    """The record's trips, each checked against format_leaves. A leave event given as a trip is left out."""
    trips = [_record_trip(trip, f"trip {number}")
             for number, trip in enumerate(_list(data.get("leaves", []), "leaves", ROWS_LIMIT), 1)]
    return [trip for trip in trips if not is_leave_event(trip["title"])]


def _needs(trip, where, *names):
    missing = [name for name in names if name not in trip]
    if missing:
        raise Invalid("missing", field=_in(missing[0], where))


def _record_trip(trip, where):
    _fields(trip, where, TRIP_NEEDED, TRIP_OPTIONAL)
    _one_line_text(trip["event_id"], _in("event_id", where), REF_LIMIT)
    for name in ("title", "place", "who", "bring"):
        if name in trip:
            _text(trip[name], _in(name, where), RAW_NAME_LIMIT)
    if "label" in trip:
        _text(trip["label"], _in("label", where), LABEL_LIMIT)
    _day(_matches(DATE, trip["date"], "not_date", _in("date", where)), _in("date", where))
    for name in ("time", "leave_at"):
        if name in trip:
            _matches(TIME, trip[name], "not_time", _in(name, where))
    start = _one_of(trip["start"], STARTS, _in("start", where))
    route = _one_of(trip["route"], ROUTES, _in("route", where))
    gone = _yes_or_no(trip.get("gone", False), _in("gone", where))
    if _one_of(trip.get("place_from", "event"), PLACE_FROM, _in("place_from", where)) == "chat":
        _needs(trip, where, "who", "label")
    _one_of(trip.get("push", "none"), PUSHES, _in("push", where))
    estimate = _yes_or_no(trip.get("estimate", True), _in("estimate", where))
    if "minutes" in trip:
        _whole(trip["minutes"], _in("minutes", where), ROWS_SEEN_LIMIT)
    if start != "missing" and route != SET_ELSEWHERE and not gone:
        _needs(trip, where, "minutes", "leave_at")
    if route == LEAVE_EVENT and not gone:
        _needs(trip, where, "leave_event_id", "reminders_read_back")
    if "leave_event_id" in trip:
        _one_line_text(trip["leave_event_id"], _in("leave_event_id", where), REF_LIMIT)
    read_back = _list(trip.get("reminders_read_back", []), _in("reminders_read_back", where), ROWS_LIMIT)
    for minutes in read_back:
        _whole(minutes, _in("reminders_read_back", where), ROWS_SEEN_LIMIT)
    clash = _record_clash(trip["clash"], _in("clash", where)) if "clash" in trip else None
    return {"event_id": trip["event_id"], "title": trip["title"], "date": trip["date"], "time": trip["time"],
            "place": trip.get("place"), "place_from": trip.get("place_from", "event"), "who": trip.get("who"),
            "label": trip.get("label"), "start": start, "minutes": trip.get("minutes"), "estimate": estimate,
            "leave_at": None if start == "missing" else trip.get("leave_at"), "route": route,
            "leave_event_id": trip.get("leave_event_id"), "reminders_read_back": list(read_back),
            "push": trip.get("push", "none"), "bring": trip.get("bring"), "clash": clash, "gone": gone}


def _record_clash(clash, where):
    _fields(clash, where, ("with", "kind"), ("gap",))
    _text(clash["with"], _in("with", where), RAW_NAME_LIMIT)
    if _one_of(clash["kind"], CLASHES, _in("kind", where)) == "too_far":
        _needs(clash, where, "gap")
    if "gap" in clash:
        _whole(clash["gap"], _in("gap", where), ROWS_SEEN_LIMIT)
    return {"with": clash["with"], "kind": clash["kind"], "gap": clash.get("gap")}


# vouchers and the facts for them

VOUCHER_KINDS = ("code", "credit", "gift_balance")
MOMENTS = ("ends_soon", "unfinished_checkout", "order_rhythm", "special_date")
VOUCHER_REASONS = table_keys("voucher_reasons")
HELD_REASONS = ("used", "ended")
VOUCHER_TERMS = ("value", "minimum", "customers", "region", "uses", "conditions")
NEW_VOUCHER = ("place", "folder", "who", "brand", "kind") + VOUCHER_TERMS
NEW_VOUCHER_OPTIONAL = ("ref", "site", "code", "ends", "ends_after_days", "from_picture", "tell", "moment", "why")
FACT_NEEDED = ("source", "kind", "text")
FACT_OPTIONAL = ("brand", "sites", "orders", "first", "last", "days", "devices", "for")
FACT_KINDS = ("shop", "topic", "trip", "purchase", "checkout", "voucher", "delivery", "plan", "service")
FOR_KINDS = ("song", "video", "film", "place", "book", "recipe", "article")
DEVICES = ("this computer", "synced")
BRAND_NEEDED = ("purchase", "checkout")
FACT_TEXT_LIMIT = 120
FACT_BRAND_LIMIT = 40
FACT_SOURCE_LIMIT = 40
# messages, or a found source and the kind it read, such as chrome-default/browser_history
FACT_SOURCE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}(?:/[a-z0-9][a-z0-9_]{0,39})?\Z", re.ASCII)
MESSAGES_SOURCE, MESSAGES_KIND = "messages", "purchase"  # the one fact a source with no reader gives
LEARN_PLACE = "learn"
READ_KINDS = ("browser_history", "search_terms")  # the kinds a reader reads for now
# A fact that may carry an account or card number, an address or a question is dropped alone.
UNSAFE_FACT = re.compile(r"\d{6}|\S@\S|\?")
CARD_SHAPE = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")
HELD, TOLD, DROPPED = "held", "told", "dropped"


def _record_vouchers(data, folders):
    """The record's vouchers. A voucher that is not kept gives only its reason, so hub keeps nothing of it."""
    vouchers = [_record_voucher(found, f"voucher {number}", folders)
                for number, found in enumerate(_list(data.get("vouchers", []), "vouchers", ROWS_LIMIT), 1)]
    return [voucher for voucher in vouchers if voucher is not None]


def _tell(found, where):
    """Whether to tell the voucher now, with its moment and why."""
    if not _yes_or_no(found.get("tell", False), _in("tell", where)):
        return {"tell": False, "moment": None, "why": None}
    _needs(found, where, "moment", "why")
    return {"tell": True, "moment": _one_of(found["moment"], MOMENTS, _in("moment", where)),
            "why": _text(found["why"], _in("why", where), RAW_NAME_LIMIT)}


def _record_voucher(found, where, folders):
    if "id" in _object(found, where):
        _fields(found, where, ("id",), ("tell", "moment", "why", "reason"))
        return {"id": _one_line_text(found["id"], _in("id", where), REF_LIMIT),
                "reason": _one_of(found["reason"], HELD_REASONS, _in("reason", where)) if "reason" in found else None,
                **_tell(found, where)}
    if "reason" in found:
        _fields(found, where, ("place", "folder", "who", "brand", "reason"), ("ref",))
        _place(found, where)
        _one_of(found["reason"], VOUCHER_REASONS, _in("reason", where))
        return None
    _fields(found, where, NEW_VOUCHER, NEW_VOUCHER_OPTIONAL)
    key = _place(found, where)
    if folders.get(key, {}).get("state") != READ:
        raise Invalid("row_not_read", row=where)
    for name in ("who", "brand", "site") + VOUCHER_TERMS:
        if name in found:
            _text(found[name], _in(name, where), RAW_NAME_LIMIT)
    for name in ("ref", "code"):
        if name in found:
            _one_line_text(found[name], _in(name, where), REF_LIMIT)
    kind = _one_of(found["kind"], VOUCHER_KINDS, _in("kind", where))
    picture = _yes_or_no(found.get("from_picture", False), _in("from_picture", where))
    if kind == "code" and not picture:
        _needs(found, where, "code")
    if "ends" in found and "ends_after_days" in found:
        raise Invalid("unknown", field=_in("ends_after_days", where))
    if "ends" not in found:
        _needs(found, where, "ends_after_days")
    ends = _day(_matches(DATE, found["ends"], "not_date", _in("ends", where)), _in("ends", where)).isoformat() \
        if "ends" in found else None
    after = _whole(found["ends_after_days"], _in("ends_after_days", where), ROWS_SEEN_LIMIT) \
        if "ends_after_days" in found else None
    return {"place": key[0], "folder": key[1], "label": folders[key]["label"], "who": found["who"],
            "ref": found.get("ref"), "brand": found["brand"], "site": found.get("site"), "kind": kind,
            "code": None if picture or kind != "code" else found["code"], "from_picture": picture, "ends": ends,
            "ends_after_days": after, "id": None, "reason": None, **{name: found[name] for name in VOUCHER_TERMS},
            **_tell(found, where)}


def _record_facts(data, folders, learn):
    """(the facts hub keeps, the dropped ones). A fact outside the format or against a rule is dropped alone, with its
    number and why. A fact of messages that is not a purchase is left out without a word, as before. More than 20
    facts or 100 orders in all refuse the record."""
    found = _list(data.get("facts", []), "facts", FACTS_LIMIT)
    if sum(len(fact["orders"]) for fact in found if isinstance(fact, dict) and isinstance(fact.get("orders"), list)) \
            > ORDERS_LIMIT:
        raise Invalid("not_list", field="orders", least=0, most=ORDERS_LIMIT)
    kept, dropped = [], []
    for number, fact in enumerate(found, 1):
        where = f"fact {number}"
        try:
            checked = _record_fact(fact, where, folders, learn)
        except Invalid as problem:
            dropped.append({"fact": where, "why": str(problem)})
            continue
        except _FactDropped as problem:
            dropped.append({"fact": where, "why": table_row("fact_dropped_why", problem.key)})
            continue
        if checked is not None:
            kept.append(checked)
    return kept, dropped


class _FactDropped(Exception):
    def __init__(self, key):
        super().__init__(key)
        self.key = key


def has_card(text):
    """Whether text holds 13 to 19 digits, with spaces or dashes between them, that pass the Luhn check."""
    for found in CARD_SHAPE.finditer(text):
        digits = [int(digit) for digit in found.group() if digit.isdigit()]
        doubled = [digit * 2 - 9 * (digit > 4) if number % 2 else digit
                   for number, digit in enumerate(reversed(digits))]
        if sum(doubled) % 10 == 0:
            return True
    return False


def _record_fact(fact, where, folders, learn):
    """The fact as hub keeps it, None for a fact of messages that is not a purchase, or Invalid or _FactDropped."""
    _fields(fact, where, FACT_NEEDED, FACT_OPTIONAL)
    source = _matches(FACT_SOURCE, fact["source"], "not_name", _in("source", where))
    if len(source) > FACT_SOURCE_LIMIT:
        raise Invalid("not_name", field=_in("source", where))
    kind = _one_of(fact["kind"], FACT_KINDS, _in("kind", where))
    text = _text(fact["text"], _in("text", where), FACT_TEXT_LIMIT)
    brand = _text(fact["brand"], _in("brand", where), FACT_BRAND_LIMIT) if "brand" in fact else ""
    raw_sites = _list(fact.get("sites", []), _in("sites", where), SITES_LIMIT)
    for site in raw_sites:
        _text(site, _in("sites", where), SITE_LIMIT)
    extra = {}
    for name in ("first", "last"):
        if name in fact:
            extra[name] = _day(_matches(DATE, fact[name], "not_date", _in(name, where)), _in(name, where)).isoformat()
    if "days" in fact:
        extra["days"] = _whole(fact["days"], _in("days", where), ROWS_SEEN_LIMIT)
    if "devices" in fact:
        devices = _list(fact["devices"], _in("devices", where), len(DEVICES), least=1)
        for device in devices:
            _one_of(device, DEVICES, _in("devices", where))
        if len(set(devices)) != len(devices):
            raise Invalid("twice", field=_in("devices", where))
        extra["devices"] = [device for device in DEVICES if device in devices]
    if "for" in fact:
        if kind != "service":
            raise Invalid("unknown", field=_in("for", where))
        extra["for"] = _one_of(fact["for"], FOR_KINDS, _in("for", where))
    orders = [_record_order(order, f"order {number} of {where}")
              for number, order in enumerate(_list(fact.get("orders", []), _in("orders", where)), 1)]
    name, _, read_kind = source.partition("/")
    if not read_kind and (source != MESSAGES_SOURCE or kind != MESSAGES_KIND):
        return None
    if kind in BRAND_NEEDED and not brand:
        raise _FactDropped("no_brand")
    if any(UNSAFE_FACT.search(found) or has_card(found) for found in [text, brand, *raw_sites]):
        raise _FactDropped("unsafe")
    if read_kind and (folders.get((LEARN_PLACE, name), {}).get("state") != READ
                      or read_kind not in learn.get(name, {}).get("kinds", READ_KINDS)):
        raise _FactDropped("not_source")
    if read_kind and "synced" in extra.get("devices", []) and learn.get(name, {}).get("synced") is False:
        raise _FactDropped("not_devices")
    sites = [shown for shown in dict.fromkeys(shown_site(site) for site in raw_sites) if shown != "(removed)"]
    return {"source": source, "kind": kind, "brand": brand, "text": text, "sites": sites, "orders": orders, **extra}


def _record_order(order, where):
    _fields(order, where, ("day",), ("ref",))
    day = _day(_matches(DATE, order["day"], "not_date", _in("day", where)), _in("day", where)).isoformat()
    if "ref" in order and (not isinstance(order["ref"], str) or not order["ref"]):
        raise Invalid("not_text", field=_in("ref", where), most=REF_LIMIT)
    return {"day": day, "ref": order.get("ref")}


def brand_key(brand):
    """A brand's letters and digits in small letters, so "Moss Market" and "moss-market" are one brand."""
    return "".join(letter for letter in _plain(brand) if letter.isalnum())


def salted(*parts):
    return _salted(*parts)


def voucher_key(salt, voucher):
    """A voucher's salted hash: its brand and code, or for one with no code its brand, kind, value and end."""
    if voucher["code"]:
        return _salted(salt, "voucher", brand_key(voucher["brand"]), _plain(voucher["code"]))
    return _salted(salt, "voucher", brand_key(voucher["brand"]), voucher["kind"], _plain(voucher["value"]),
                   voucher["ends"] or str(voucher["ends_after_days"]))


def voucher_id(key):
    """The short id that `sweep format` names a held voucher by, never its code."""
    return "v" + key[:6]


HELD_FIELDS = ("brand", "site", "kind", "code", "from_picture", "ends", "ends_after_days", "who", "label") + \
    VOUCHER_TERMS


def _held(voucher, run_day):
    return dict({name: voucher[name] for name in HELD_FIELDS}, state=HELD, day=run_day)


def _told(voucher, run_day):
    return {"state": TOLD, "day": run_day, "ends": voucher["ends"]}


def vouchers_to_tell(vouchers, kept, salt, known, run_day):
    """(the vouchers to tell now, each with its terms, moment and why, and kept with the record's vouchers added).
    kept holds the job's vouchers by salted key. known says whether the owner orders from a brand, by its brand and
    site. A new voucher at a brand the owner does not use, or one that already ended, is not kept. A voucher that
    hub already holds, told or dropped is never kept again. A held voucher is given by its id, to tell it or to drop
    it once used or ended. One note tells at most NAMES_IN_NOTE vouchers, and each voucher past them stays held for
    a later note. A voucher whose line a cut note leaves out is held again by held_again."""
    stored = dict(kept.get("vouchers", {}))
    tell = []
    for voucher in vouchers:
        if voucher.get("id"):
            key = next((key for key, entry in stored.items()
                        if voucher_id(key) == voucher["id"] and entry["state"] == HELD), None)
        else:
            key = voucher_key(salt, voucher)
            if key not in stored and known(voucher["brand"], voucher["site"]) and not (
                    voucher["ends"] and voucher["ends"] < run_day):
                stored[key] = _held(voucher, run_day)
            elif stored.get(key, {}).get("state") != HELD:
                continue
        if key is None:
            continue
        if voucher["reason"]:
            stored[key] = {"state": DROPPED, "day": run_day}
        elif voucher["tell"] and len(tell) < NAMES_IN_NOTE:
            tell.append(dict(stored[key], moment=voucher["moment"], why=voucher["why"]))
            stored[key] = _told(stored[key], run_day)
    return tell, {"vouchers": stored}


def recent_vouchers(stored, today, oldest):
    """The kept vouchers on today. A held one that ended, or one with no end day held since before oldest, is
    dropped, so its code goes. A told voucher goes after oldest once it ended or has no end day, and a dropped one
    goes after oldest."""
    def aged(entry):
        if entry["state"] == HELD and ((entry["ends"] and entry["ends"] < today)
                                       or (not entry["ends"] and entry["day"] < oldest)):
            return {"state": DROPPED, "day": today}
        return entry

    def lasts(entry):
        if entry["state"] == HELD or entry["day"] >= oldest:
            return True
        return entry["state"] == TOLD and bool(entry.get("ends")) and entry["ends"] >= today
    return {key: aged(entry) for key, entry in stored.items() if lasts(entry)}


def has_ended_voucher(stored, today):
    return any(entry["state"] == HELD and entry["ends"] and entry["ends"] < today for entry in stored.values())


def voucher_ends(voucher):
    return voucher["ends"] or table_row("voucher_row", "ends_after", days=voucher["ends_after_days"])


def voucher_line(voucher):
    shown = {name: shown_name(voucher[name]) for name in ("brand", "who") + VOUCHER_TERMS}
    return table_row("voucher_row", "picture" if voucher["from_picture"] else voucher["kind"],
                     code=shown_name(voucher["code"] or ""), ends=voucher_ends(voucher),
                     why=shown_name(voucher["why"], SHOWN_TITLE_LIMIT), label=shown_name(voucher["label"], LABEL_LIMIT),
                     **shown)


def voucher_lines(told):
    """The note's lines for the told vouchers, then once the line on what hub cannot see."""
    return [voucher_line(voucher) for voucher in told] + ([table_row("voucher_row", "cannot_see")] if told else [])


def vouchers_in_note(body, told):
    """The told vouchers whose line is in the note's body. A cut note leaves out the lines that did not fit."""
    lines = set(body.splitlines())
    return [voucher for voucher in told if voucher_line(voucher) in lines]


def held_again(kept, left_out, salt):
    """kept with each voucher that a cut note left out held again, with its code, for a later note."""
    return {"vouchers": dict(kept["vouchers"], **{voucher_key(salt, voucher): _held(voucher, voucher["day"])
                                                 for voucher in left_out})}


def held_lines(stored, today):
    """`sweep format`'s line for each held voucher that has not ended, by its id and never with its code."""
    return [table_row("voucher_brand_line", "held", id=voucher_id(key), kind=entry["kind"].replace("_", " "),
                      ends=voucher_ends(entry), **{name: shown_name(entry[name]) for name in ("brand",) + VOUCHER_TERMS})
            for key, entry in stored.items()
            if entry["state"] == HELD and not (entry["ends"] and entry["ends"] < today)]


def told_state(found, day, read_back, run_day):
    """The state and reason hub tells a date by. A moved or removed date tells a change the watch already made in the
    calendar, so no window holds it."""
    if found["state"] not in (THERE, *CHANGES) and not in_window(day, run_day):
        return {"state": NOT_ADDED, "reason": OUT_OF_WINDOW}
    if found["state"] in (ADDED, *CHANGES) and not (found["event_id"] and read_back):
        return {"state": NOT_ADDED, "reason": NOT_PROVEN}
    return {}


def in_window(day, run_day):
    return run_day - datetime.timedelta(days=DATES_BEFORE_RUN) <= day <= _year_after(run_day)


def _year_after(day):
    try:
        return day.replace(year=day.year + 1)
    except ValueError:  # 29 February
        return day.replace(year=day.year + 1, month=3, day=1)


def is_handled(found):
    """Whether a date lets its folder's marker move past it."""
    return found["state"] in (ADDED, THERE, *CHANGES) or found["reason"] in LASTING_REASONS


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


def folder_results(record_folders):
    """Each folder of the record with the reason it counts as not checked, or an empty reason."""
    return [{"place": folder["place"], "folder": folder["folder"], "label": folder["label"],
             "reason": why_not_checked(folder)} for folder in record_folders]


def shown_site(raw):
    """A site from outside cut down to its domain, such as example.com, or (removed) when it has no domain shape."""
    host = raw.strip().casefold()
    host = re.sub(r"\A[a-z][a-z0-9+.-]*://", "", host)
    host = re.split(r"[/?#\s]", host, maxsplit=1)[0].rsplit("@", 1)[-1].split(":", 1)[0].rstrip(".")
    host = host[4:] if host.startswith("www.") else host
    return host if len(host) <= SITE_LIMIT and DOMAIN_SHAPE.match(host) else "(removed)"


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


def _salted(*parts):
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


def _plain(raw):
    return files.one_line(unicodedata.normalize("NFKC", raw)).casefold()


def made_event_key(salt, found):
    """An added date's salted hash: the event id the calendar gave it, so an event is told once."""
    return _salted(salt, "event", found["event_id"])


def not_added_key(salt, found):
    """A not added date's salted hash: its message, title, day and reason, so the same miss is told once."""
    source = ("ref", found["ref"]) if found.get("ref") else ("name", _plain(found["who"]), found["time"] or "")
    return _salted(salt, "date", *source, _plain(found["title"]), found["date"], found["reason"])


def made_thread_key(salt, found):
    """The salted hash of an event the watch added and the thread it came from: its place, folder and who."""
    return _salted(salt, "thread", found["event_id"], found["place"], found["folder"], _plain(found["who"]))


def change_key(salt, found):
    """A moved or removed date's salted hash: the change, the event and its day and time, so a change is told once."""
    return _salted(salt, "change", found["state"], found["event_id"], found["date"], found["time"] or "")


def is_own_event(found, made, threads, salt):
    """Whether the watch added this event, from the thread this date names. hub keeps both only as salted hashes."""
    return made_event_key(salt, found) in made and made_thread_key(salt, found) in threads


def check_made_question(data):
    """The thread and event, or the "Leave now" event and its trip, that `sweep made` asks about, or Invalid."""
    if isinstance(data, dict) and "trip" in data:
        _fields(data, "", ("event_id", "trip"))
        return {"event_id": _one_line_text(data["event_id"], "event_id", REF_LIMIT),
                "trip": _one_line_text(data["trip"], "trip", REF_LIMIT)}
    _fields(data, "", ("place", "folder", "who", "event_id"))
    place, folder = _place(data, "")
    _text(data["who"], "who", RAW_NAME_LIMIT)
    _one_line_text(data["event_id"], "event_id", REF_LIMIT)
    return {"place": place, "folder": folder, "who": data["who"], "event_id": data["event_id"]}


def dates_to_tell(dates, kept, salt):
    """(the dates no note named yet, in the order a note tells them, and kept with these added). kept holds the
    job's made_events, made_threads and told_dates. A date that is already there is never told. A moved or removed
    date of an event the watch added from that thread changes the made events with it. Any other change is told as
    not_own, so the owner checks that event."""
    made, threads, told = (dict(kept.get(name, {})) for name in ("made_events", "made_threads", "told_dates"))
    tell = []
    for found in dates:
        if found["state"] == ADDED and made_event_key(salt, found) not in made:
            made[made_event_key(salt, found)] = threads[made_thread_key(salt, found)] = found["date"]
            tell.append(found)
        elif found["state"] in CHANGES and change_key(salt, found) not in told:
            told[change_key(salt, found)] = found["date"]
            if not is_own_event(found, made, threads, salt):
                tell.append(dict(found, state=NOT_OWN))
                continue
            if found["state"] == MOVED:
                made[made_event_key(salt, found)] = threads[made_thread_key(salt, found)] = found["date"]
            else:
                del made[made_event_key(salt, found)], threads[made_thread_key(salt, found)]
            tell.append(found)
        elif found["state"] == NOT_ADDED and not_added_key(salt, found) not in told:
            told[not_added_key(salt, found)] = found["date"]
            tell.append(found)
    return (sorted(tell, key=lambda found: TOLD_ORDER.index(found["state"])),
            {"made_events": made, "made_threads": threads, "told_dates": told})


def trip_key(salt, trip):
    """A trip's salted hash: its event's id, so each trip has one entry."""
    return _salted(salt, "trip", trip["event_id"])


def leave_event_key(salt, leave_event_id, trip_event_id):
    """The salted hash of a "Leave now" event the watch made for this trip."""
    return _salted(salt, "leave", leave_event_id, trip_event_id)


def route_of(trip, rang):
    """The route hub counts. After the owner said leave reminders did not ring, a "Leave now" event counts as none."""
    return NO_ROUTE if trip["route"] == LEAVE_EVENT and rang.get(LEAVE_EVENT) == "no" else trip["route"]


def _told_hash(salt, trip, route):
    shown = [route] + [trip[name] for name in ("date", "time", "leave_at", "start", "minutes", "estimate", "place",
                                               "place_from", "who", "label", "bring", "clash", "gone")]
    return _salted(salt, "told", json.dumps(shown, sort_keys=True))


def _trip_kind(trip, before):
    if trip["gone"]:
        return "gone"
    if trip["route"] == SET_ELSEWHERE:
        return SET_ELSEWHERE
    if trip["leave_at"] is None:
        return "no_start"
    return "changed" if before and before != trip["leave_at"] else "set"


def leaves_to_tell(trips, kept, salt, rang, epoch_of):
    """(the trips no note told in this shape yet, each with its kind, counted route and earlier leave time, and kept
    with these added). kept holds the job's leaves and leave_events. rang is the owner's last answer for each route.
    epoch_of gives a trip's leave time in epoch seconds, or None. A trip left out of the record stays kept, so its
    alarm holds until its leave time. The same holds for a trip given as set_elsewhere while the watch keeps its own
    "Leave now" event for it, because the leave time that run saw is that event. Only a gone trip loses its event."""
    stored, made = dict(kept.get("leaves", {})), dict(kept.get("leave_events", {}))
    tell = []
    for trip in trips:
        key, route = trip_key(salt, trip), route_of(trip, rang)
        old = stored.get(key, {})
        if trip["route"] == SET_ELSEWHERE and not trip["gone"] and old.get("made") in made:
            continue
        own = (leave_event_key(salt, trip["leave_event_id"], trip["event_id"])
               if trip["route"] == LEAVE_EVENT and trip["leave_event_id"] else None)
        if trip["gone"]:
            made.pop(old.get("made"), None)
            made.pop(own, None)
            own = None
        elif own:
            made[own] = trip["date"]
        told = _told_hash(salt, trip, route)
        if told != old.get("told"):
            tell.append(dict(trip, kind=_trip_kind(trip, old.get("leave_at")), route=route, given_route=trip["route"],
                             before=old.get("leave_at")))
        stored[key] = {"told": told, "date": trip["date"], "leave_at": trip["leave_at"], "at": epoch_of(trip),
                       "route": SET_ELSEWHERE if trip["gone"] else route, "push": trip["push"],
                       "notified": old.get("notified") if old.get("leave_at") == trip["leave_at"] else None,
                       "made": own or (None if trip["gone"] else old.get("made"))}
    return tell, {"leaves": stored, "leave_events": made}


def leave_counts(told):
    """{headline key: count} of the told trips."""
    counted = {"set": sum(1 for trip in told if trip["kind"] == "set" and trip["route"] == LEAVE_EVENT),
               "changed": sum(1 for trip in told if trip["kind"] == "changed"),
               "no_ring": sum(1 for trip in told if trip["kind"] in ("set", "changed") and trip["route"] == NO_ROUTE)}
    return {key: count for key, count in counted.items() if count}


def leave_lines(told, rang):
    """The note's lines for the told trips, then once the line that leave reminders are not proven yet."""
    lines = [line for trip in told for line in _trip_lines(trip, rang)]
    unproven = any(trip["route"] == LEAVE_EVENT and trip["kind"] in ("set", "changed") for trip in told) \
        and rang.get(LEAVE_EVENT) != "yes"
    return lines + ([table_row("leave_row", "not_proven")] if unproven else [])


def _trip_lines(trip, rang):
    shown = {"title": shown_name(trip["title"], SHOWN_TITLE_LIMIT), "when": f"{trip['date']} {trip['time']}"}
    if trip["kind"] in ("gone", SET_ELSEWHERE, "no_start"):
        return [table_row("leave_row", trip["kind"], **shown)]
    timed = dict(shown, leave_at=trip["leave_at"], minutes=trip["minutes"])
    first = (table_row("leave_row", "changed", before=trip["before"], **timed) if trip["kind"] == "changed"
             else table_row("leave_row", "leave_before" if trip["start"] == "before" else "leave_stop", **timed))
    clash = trip["clash"]
    return [" ".join([first] + [table_row("leave_row", "estimate")] * trip["estimate"])] + (
        [table_row("leave_row", "place_from_chat", place=shown_name(trip["place"] or ""),
                   who=shown_name(trip["who"]), label=shown_name(trip["label"], LABEL_LIMIT), **shown)]
        if trip["place_from"] == "chat" else []) + (
        [table_row("leave_row", "bring", bring=shown_name(trip["bring"], SHOWN_TITLE_LIMIT), **shown)]
        if trip["bring"] else []) + (
        [table_row("leave_row", "too_far", other=shown_name(clash["with"], SHOWN_TITLE_LIMIT), gap=clash["gap"],
                   minutes=trip["minutes"], when=shown["when"], title=shown["title"])
         if clash["kind"] == "too_far" else
         table_row("leave_row", "overlaps", other=shown_name(clash["with"], SHOWN_TITLE_LIMIT), **shown)]
        if clash else []) + (
        [table_row("leave_row", "rang_no" if trip["given_route"] == LEAVE_EVENT else "not_set", **timed)]
        if trip["route"] == NO_ROUTE else [])


def previews_key(salt, folders):
    """A salted hash of the threads the record names as read from their preview, and of the opened chats a note
    names, or None when it names none. Their unread counts are left out, so only a change in which threads are named
    makes a new note."""
    named = sorted([(folder["place"], folder["folder"], _plain(thread["who"]), thread.get("why", ""))
                    for folder in folders for thread in folder.get("preview_threads", [])]
                   + [(folder["place"], folder["folder"], _plain(thread["who"]), kind)
                      for folder in folders for thread in folder.get("opened_threads", [])
                      for kind, told in (("still_read", not thread["marked_unread"]),
                                         ("voice_unheard", thread["voice_unheard"])) if told])
    return _salted(salt, "previews", json.dumps(named)) if named else None


# what a note says

def _counted(name, one, many, count):
    return table_row(name, one) if count == 1 else table_row(name, many, count=count)


def headline(new, not_checked, dates=(), leaves=(), vouchers=(), urgent=0):
    """Counts only, since it can show on a locked screen. dates are the dates to tell, each counted by its state, and
    leaves the trips to tell. A note that tells dates or leave times names replies only when it has some.
    The replies that need the user soon come first."""
    counts = [(state, sum(1 for found in dates if found["state"] == state)) for state in TOLD_ORDER]
    counted = [_counted("date_headline", state, state + "_many", count) for state, count in counts if count] + [
        _counted("leave_headline", key, key + "_many", count) for key, count in leave_counts(leaves).items()] + (
        [_counted("voucher_headline", "told", "told_many", len(vouchers))] if vouchers else [])
    replies = [] if counted and not new else [
        table_row("note_headline", "none") if not new else _counted("note_headline", "reply", "replies", new)]
    folders = [_counted("note_headline", "folder", "folders", not_checked)] if not_checked else []
    soon = [_counted("note_headline", "urgent", "urgents", urgent)] if urgent else []
    return ", ".join(soon + replies + counted + folders)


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


def date_reason(found):
    if found["reason"] in LASTING_REASONS:
        return table_row("date_reasons", found["reason"], site=shown_site(found.get("site") or ""))
    return table_row("date_retry_reasons", found["reason"])


def date_line(found, labels):
    when = " ".join(filter(None, (found["date"], found.get("time"))))
    shown = {"title": shown_name(found["title"], SHOWN_TITLE_LIMIT), "who": shown_name(found["who"]), "when": when,
             "label": labels.get((found["place"], found["folder"]), found["folder"])}
    if found["state"] == NOT_ADDED:
        return table_row("date_row", "not_added", reason=date_reason(found), **shown)
    if found["state"] in (*CHANGES, NOT_OWN):
        return table_row("date_row", found["state"], **shown)
    if found.get("overlaps"):
        return table_row("date_row", "added_overlaps", other=shown_name(found["overlaps"], SHOWN_TITLE_LIMIT),
                         **shown)
    return table_row("date_row", "added", **shown)


def voice_line(found, labels):
    return say("note_voice_after", label=labels.get((found["place"], found["folder"]), found["folder"]),
               who=shown_name(found["who"]), title=shown_name(found["title"], SHOWN_TITLE_LIMIT))


def preview_lines(record_folders):
    """For each folder, the threads read only from their preview, the chats left closed for a live status, the opened
    chats the app could not mark unread again, then each chat with a voice message the watch did not play."""
    lines = []
    for folder in record_folders:
        threads = folder.get("preview_threads", [])
        opened = folder.get("opened_threads", [])
        for text, named in (("note_previews_only", [t for t in threads if t.get("why") != LIVE_STATUS]),
                            ("note_not_opened", [t for t in threads if t.get("why") == LIVE_STATUS]),
                            ("note_still_read", [t for t in opened if not t["marked_unread"]])):
            if named:
                lines.append(say(text, label=folder["label"],
                                 threads=", ".join(shown_name(thread["who"]) for thread in named)))
        lines.extend(say("note_voice_unheard", label=folder["label"], who=shown_name(thread["who"]))
                     for thread in opened if thread["voice_unheard"])
    return lines


def urgent_count(rows):
    return sum(1 for row in rows if row.get("urgent"))


def urgent_first(rows):
    return sorted(rows, key=lambda row: not row.get("urgent"))


def note_body(folders, new, watching=None, job=None, chat=None, dates=(), previews=(), new_sources=(), most=None,
              leaves=(), rang=None, vouchers=()):
    """folders come from folder_results. watching is the list of watched labels, or None for no Watching line.
    job and chat name the watch job and the chat that ran it, for the closing line. dates are the dates to tell,
    in the order dates_to_tell gives, and previews are the record's folders, for the lines on threads read only from
    their preview and on opened chats. new_sources are the labels of the folders this record named first, for the
    line that names each once. most cuts the body to that many letters at a line end, and the cut keeps the closing line, which says whose
    word the note is. leaves are the trips to tell, from leaves_to_tell, and rang the owner's answers for each route.
    vouchers are the vouchers to tell, from vouchers_to_tell. The new replies that need the user soon lead."""
    closing = "\n\n" + say("note_word", job=job, chat=chat) if job and chat else ""
    lines = _note_lines(folders, new, watching, dates, previews, new_sources, leaves, rang or {}, vouchers)
    return "\n".join(lines if most is None else fitted_lines(lines, most - len(closing))) + closing


def fitted_lines(lines, room):
    """The most lines from the start that fit in room letters, with a last line that counts the lines left out.
    Blank lines are not counted. Lines that fit whole come back as they are."""
    def cut_at(kept):
        return lines[:kept] + [say("note_cut", count=sum(1 for line in lines[kept:] if line))]
    if len("\n".join(lines)) <= room:
        return lines
    return next((cut_at(kept) for kept in range(len(lines) - 1, -1, -1) if len("\n".join(cut_at(kept))) <= room),
                cut_at(0))


def _note_lines(folders, new, watching, dates, previews, new_sources, leaves=(), rang=None, vouchers=()):
    new = urgent_first(new)
    labels = {(folder["place"], folder["folder"]): folder["label"] for folder in folders}
    skipped = not_checked_folders(folders)
    more = len(new) - NAMES_IN_NOTE
    more_dates = len(dates) - NAMES_IN_NOTE
    shown_dates = list(dates)[:NAMES_IN_NOTE]
    after = preview_lines(previews)
    trips = leave_lines(leaves, rang or {})
    told_vouchers = voucher_lines(vouchers)
    return (
        [headline(len(new), len(skipped), dates, leaves, vouchers, urgent_count(new)), say("note_data"), ""]
        + [row_line(row, labels) for row in new[:NAMES_IN_NOTE]]
        + ([say("note_more", count=more)] if more > 0 else [])
        + ([""] if new else [])
        + [date_line(found, labels) for found in shown_dates]
        + ([say("note_more", count=more_dates)] if more_dates > 0 else [])
        + [voice_line(found, labels) for found in shown_dates if found.get("voice_after")]
        + ([""] if dates else [])
        + trips
        + ([""] if trips else [])
        + told_vouchers
        + ([""] if told_vouchers else [])
        + after
        + ([""] if after else [])
        + [not_checked_line(folder) for folder in skipped]
        + ([say("note_new_sources", folders=", ".join(new_sources))] if new_sources else [])
        + ([say("watching", folders=", ".join(watching))] if watching else []))

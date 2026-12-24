"""The restart kind of due work: a hub update that a topic chat has not loaded yet.

found takes each live topic chat whose recorded hub_version is older than the version Claude Code installed
(newest.installed_version), and no recorded version counts as older. The coordinator chat is left out. A chat hub
can reload gets a start item, and the check starts restart.py reload for it. A chat hub can not reload gets
restart_by_hand.md in its next turn, filled with one reason and one fix below.

A start item holds wait while the last reload outcome waits for the chat's next prompt (until_prompt), and while
auto mode refused a call of the chat after its last prompt (refused_call_at >= prompted, as restart.why_ask reads
it). Both times are real time, so they are compared only with each other, never with the check's clock. The next
prompt rule lives only here, so it binds only the runs the check starts.

found and done share one pure function, case, that gives a chat's item now: a start item, a by-hand item or nothing.
So a start item is done once case gives the chat no start item, and the two can never loop.
"""
from hub import due_work, idle_chats, mail, newest, resolve, restart_answers, sessions

RESTART_BY_HAND = "restart this chat by hand"
RELOAD_BY_HAND = "type /reload-plugins in this chat"

# (why, fix) for each case. DID_NOT_TAKE names the version a hook still ran, as {old}, and is filled here, since
# due_work.text_at formats the line's text only once.
BACKGROUND = ("it runs in the background, where hub can not type", RESTART_BY_HAND)
DID_NOT_TAKE = ("a hook after the reload still ran {old}", RESTART_BY_HAND)
PLAIN_TERMINAL = ("its terminal is not an iTerm tab or tmux pane", RELOAD_BY_HAND)
SHARED_NAME = ("another chat has the same name", RELOAD_BY_HAND)
COMMA = ("its name holds a comma", RELOAD_BY_HAND)
NO_RECORD = ("hub has no record of its terminal", RELOAD_BY_HAND)
FAILED = ("no Reloaded line came after /reload-plugins", RELOAD_BY_HAND)
REFUSED = ("auto mode refused its restart", RELOAD_BY_HAND)
CASES = (BACKGROUND, DID_NOT_TAKE, PLAIN_TERMINAL, SHARED_NAME, COMMA, NO_RECORD, FAILED, REFUSED)

# The outcomes a reload run writes to the chat's record, as reload {version, outcome, why, at, until_prompt}.
RELOADED, HELD, FAILED_OUTCOME, REFUSED_OUTCOME = "RELOADED", "HELD", "FAILED", "REFUSED"
NOT_TYPABLE_OUTCOME, NO_RECORD_OUTCOME = "NOT_TYPABLE", "NO_RECORD"  # nothing was typed, since hub can not reach it
OUTCOME_CASES = {FAILED_OUTCOME: FAILED, REFUSED_OUTCOME: REFUSED, NOT_TYPABLE_OUTCOME: PLAIN_TERMINAL,
                 NO_RECORD_OUTCOME: NO_RECORD}

KIND = "restart"
START_KEY, BY_HAND_KEY = "reload", "by hand"
OLDER = "an older hub"


# the pure core

def at_least(version, other):
    """Whether version is other or newer. A version that is missing or not plain numbers is older."""
    key, other_key = newest.version_key(version), newest.version_key(other)
    return bool(key) and bool(other_key) and key >= other_key


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def last_reload(record):
    found = (record or {}).get("reload")
    return found if isinstance(found, dict) else {}


def item_for(row, record, installed, now, why_fix=None, wait=False):
    """The chat's start item, or its by-hand item with that (why, fix). Every item carries {new, old, why, fix},
    since the kind's one text is filled for each, and the raw version it was made for."""
    session, name = row["sessionId"], row["name"]
    recorded = (record or {}).get("hub_version")
    why, fix = why_fix or ("", "")
    values = {"new": f"hub {installed}", "old": f"hub {recorded}" if recorded else OLDER, "why": why, "fix": fix,
              "version": installed, "reload_at": number(last_reload(record).get("at"))}
    if why_fix is None:
        return {"key": f"{START_KEY} {session}", "chat": session, "name": name, "since": now,
                "values": {**values, **({"wait": True} if wait else {})}}
    return {"key": f"{BY_HAND_KEY} {session}", "chat": session, "name": name, "since": now,
            "route": due_work.NEXT_TURN, "values": values}


def reload_case(record, installed):
    """The by-hand (why, fix) that the last reload outcome gives for the installed version, "done" when it reloaded
    and no hook ran since, else None."""
    reload = last_reload(record)
    if not at_least(reload.get("version"), installed):
        return None
    outcome, at = reload.get("outcome"), number(reload.get("at")) or 0
    if outcome == RELOADED:
        hooked = number(record.get("hub_version_at"))
        if hooked is None or hooked < at:
            return "done"
        # a hook since still ran an older copy, so the reload did not take
        return (DID_NOT_TAKE[0].format(old=f"hub {record.get('hub_version')}"), DID_NOT_TAKE[1])
    return OUTCOME_CASES.get(outcome)


def waits(record):
    """Whether the chat's reload waits for its next prompt: after an outcome with until_prompt, or after a refused
    call. A missing prompted reads as 0."""
    prompted = number(record.get("prompted")) or 0
    reload = last_reload(record)
    held = bool(reload.get("until_prompt")) and prompted <= (number(reload.get("at")) or 0)
    refused = number(record.get("refused_call_at"))
    return held or (refused is not None and refused >= prompted)


def case(row, record, installed, shares_name, now):
    """The chat's item now: a start item, a by-hand item, or None when it runs the installed hub or nothing is due."""
    if record is not None and at_least(record.get("hub_version"), installed):
        return None
    if row.get("kind") == "background":
        return item_for(row, record, installed, now, BACKGROUND)
    if record is None:
        return item_for(row, record, installed, now, NO_RECORD)
    if shares_name:
        return item_for(row, record, installed, now, SHARED_NAME)
    if "," in row["name"]:
        return item_for(row, record, installed, now, COMMA)
    if restart_answers.refused_at(record, "restart") is not None or restart_answers.asked_again(record, "restart"):
        return item_for(row, record, installed, now, REFUSED)
    by_hand = reload_case(record, installed)
    if by_hand == "done":
        return None
    if by_hand is not None:
        return item_for(row, record, installed, now, by_hand)
    return item_for(row, record, installed, now, wait=waits(record))


def cases(rows, records, installed, coordinator_name, coordinator_sessions, now):
    """{session: item} for each live topic chat. A name two live chats share is shared, the coordinator's too."""
    live = [row for row in sessions.one_row_per_chat(rows) if idle_chats.usable(row)]

    def shares_name(row):
        return any(other["sessionId"] != row["sessionId"] and sessions.same_name(other["name"], row["name"])
                   for other in live)
    topic = [row for row in live if not idle_chats.is_coordinator_row(row, coordinator_name, coordinator_sessions)]
    found = {row["sessionId"]: case(row, records.get(row["sessionId"]), installed, shares_name(row), now)
             for row in topic}
    return {session: item for session, item in found.items() if item is not None}


def start_done(item):
    return item is None or item.get("route", due_work.START) != due_work.START


def by_hand_done(record, item, chat_record):
    """A by-hand item ends when the chat runs its version or newer, left, has a newer reload outcome, or has no
    item now."""
    values = record.get("values", {})
    return item is None or at_least((chat_record or {}).get("hub_version"), values.get("version")) \
        or number(last_reload(chat_record).get("at")) != values.get("reload_at")


# the edges

def now_cases(now):
    """{session: item} now, or {} when no installed copy is beside this one, as for a --plugin-dir checkout. A
    failed listing raises, so due_work keeps the kind's records as they are."""
    installed = newest.installed_version()
    if installed is None:
        return {}
    rows = sessions.listing()
    if rows is None:
        raise RuntimeError("the chat listing (claude agents --json) failed")
    rows = [row for row in rows if isinstance(row, dict)]
    flags = resolve.current()["tools"]["claude_code"]["flags"]
    records = {row["sessionId"]: sessions.record(row["sessionId"]) for row in rows
               if isinstance(row.get("sessionId"), str)}
    return cases(rows, records, installed, mail.coordinator_name(flags), mail.coordinator_sessions(flags, rows), now)


def found(now):
    return list(now_cases(now).values())


def done(record, now):
    item = now_cases(now).get(record["chat"])
    if record.get("route") == due_work.START:
        return start_done(item)
    return by_hand_done(record, item, sessions.record(record["chat"]))

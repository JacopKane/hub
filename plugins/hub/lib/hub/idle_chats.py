"""Which of the coordinator's chats sit idle with no next step, kept as plain data.

The coordinator's chats are the chats it started with a `claude -n` launch,
brought back with chats resume, or sent work with the idle notice. The
coordinator itself is never one of them. A background chat (`claude --bg`)
counts like any other while its process lives. A listing row with no pid is a
chat whose process has ended, and it is never named. The state lives in one
file:

    {"prompt": n, "typed": bool, "heard": [sessions], "named": [sessions], "refused": [sessions],
     "first": {session: {"message", "time"}}, "held": bool, "launching": {name: time},
     "names": {name: {"prompt", "time"}}, "set_aside": path or None, "mode": text or None,
     "turns": [{"time", "typed", "messages": [names], "notices": [names]}],
     "chats": {session: {"name", "wait", "acted", "kind", "raised", "raised_at", "idle", "missing", "worked",
                         "kept"}}}

prompt counts the coordinator's prompts. typed says whether the user typed
the last one, heard holds the chats whose own message or idle notice it
carried, and named the chats its line named. refused holds the chats whose
send without the idle notice was refused in this prompt, first a digest of that
message and when, until it is sent again, and held whether the turn end was
held in this prompt. launching holds the `claude -n` launches of this
prompt that were allowed to run, and when. names holds those launches that ran
and that the listing does not show yet. Only the one live chat with that name
that started after the launch becomes the coordinator's, so a chat of the user's
with the same name never does. wait is when a send with the idle notice went out, or None.
acted is the prompt in which the coordinator last gave the chat a step, asked
the user about it, or closed it, and kind says which. raised says the chat was
named, at a prompt or a turn end, since the user last typed or the
coordinator last sent it a step, and raised_at when.

turns holds one entry per prompt of the last TURNS_SECONDS: when it came,
whether the user typed it, and the chat names its messages and its idle
notices carry, apart. mode is the permission mode the last prompt's hook input
gave. chats load reads both and never writes them.

A typed prompt names every idle chat. Any other prompt names a chat that is
not raised, when the prompt carries that chat's own message or notice, or when
the chat has been idle for IDLE_SECONDS. So one step brings a chat up once,
and a chat that nobody heard from is still brought up once. idle is the time
of the first check that saw the chat idle with no open wait. A step clears it,
and so does a check that sees the chat working or with an open task.

missing is the time of the first check that did not find the chat in the
listing, or None. A chat is missing while it is down for a restart, so it stays
the coordinator's for MISSING_SECONDS and is never named meanwhile. After that
it is dropped, so the file does not grow. A chat that dispose closed is missing
too, and counts again when it comes back in that time.

A file that holds no JSON object, such as one cut off by a full disk or
changed by a sync tool, is kept under a dated name beside it before the blank
state replaces it (read_state). set_aside holds that name until the next
prompt, which tells the coordinator once, since a send or a chats command
that reads the file first can not. An empty file is a blank state with no
copy. Until the coordinator gives each earlier chat a step with the idle
notice, that chat does not count as its own.

A chat stays open for a reason after the coordinator ran chats keep, which puts
{"why", "time"} in kept, or after the chat itself answered hold to a restart or
shutdown ask, which restart stores (lib/hub/restart_answers.py). Both follow one
rule. While the reason stands, no prompt names the chat and it does not hold the
turn end. A reason also clears raised, so the chat is named once more after it,
also when a hold began and ended with no prompt in between.
The reason ends when the chat works again, gets a step or is closed.
After KEEP_SECONDS it ends in any case, so it can not hide a forgotten chat for
days. worked is the time of the last work, step or close. Working again
means that a check saw the chat idle and a later one saw it working, so the rest
of the turn that gave the reason, its message and its idle notice are no new
work.

The coordinator decides by itself whether to close an idle chat and never asks
the user for that. A chat is closed only when it answered ready, or when
restart.idle_without_answer lets restart close it because it is idle with
nothing to lose.

A wait ends when the chat's message or idle notice reaches a prompt, when the
chat is seen working, or WAIT_SECONDS after the send at the next check. There
is no timer: checks run only on the coordinator's own prompts, sends and turn
ends. The functions here are pure, except read_state, which reads the file
and sets a damaged one aside. The edge that reads the listing and the clock is
in the coordinator's handler and chats_cli.
"""
import contextlib
import functools
import hashlib
import json
import re
import shlex

from hub import files, sessions

STATE = "coordinator_idle.json"
LOCK = "coordinator_idle.lock"
WAIT_SECONDS = 300  # a chat that took the work turns busy within seconds, so an open wait this old was missed
IDLE_SECONDS = 30 * 60  # a chat idle this long is named at the next prompt of any kind
MISSING_SECONDS = 60 * 60  # a chat that is not in the listing stays the coordinator's this long
KEEP_SECONDS = 12 * 60 * 60  # a reason to stay open stands at most this long
SAME_REPLY_SECONDS = 10  # another message to the chat this soon after a refused one comes from the same reply
NAME_PROMPTS = 10  # prompts a launched name may take to show in the listing
TURNS_SECONDS = 6 * 60 * 60  # how long a prompt's turn entry stays, for chats load
BUSY_STATES = ("running", "held", "waiting_on_chat")  # a chat's own open task on the task list
MESSAGE_FROM = re.compile(r'<cross-session-message\b[^>]*\bfrom-name="([^"]+)"')
IDLE_NOTICE = re.compile(r'\[Cross-session idle notice\]\s*"([^"]+)"')


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def clean_kept(kept):
    good = isinstance(kept, dict) and isinstance(kept.get("why"), str) and number(kept.get("time")) is not None
    return {"why": kept["why"], "time": kept["time"]} if good else None


def clean_chat(chat):
    chat = chat if isinstance(chat, dict) else {}
    name = chat.get("name")
    return {"name": name if isinstance(name, str) else None, "wait": number(chat.get("wait")),
            "acted": number(chat.get("acted")), "kind": chat.get("kind") if isinstance(chat.get("kind"), str) else None,
            "raised": chat.get("raised") is True, "raised_at": number(chat.get("raised_at")),
            "idle": number(chat.get("idle")),
            "missing": number(chat.get("missing")), "worked": number(chat.get("worked")),
            "kept": clean_kept(chat.get("kept"))}


def names_list(value):
    return [name for name in value if isinstance(name, str)] if isinstance(value, list) else []


def clean_turn(turn):
    good = isinstance(turn, dict) and number(turn.get("time")) is not None
    return {"time": turn["time"], "typed": turn.get("typed") is True, "messages": names_list(turn.get("messages")),
            "notices": names_list(turn.get("notices"))} if good else None


def session_list(value):
    return [session for session in value if isinstance(session, str)] if isinstance(value, list) else []


def cleaned(data):
    """The state as written, or a blank one where a part is missing or broken."""
    data = data if isinstance(data, dict) else {}
    chats = data.get("chats") if isinstance(data.get("chats"), dict) else {}
    names = data.get("names") if isinstance(data.get("names"), dict) else {}
    first = data.get("first") if isinstance(data.get("first"), dict) else {}
    launching = data.get("launching") if isinstance(data.get("launching"), dict) else {}
    return {"prompt": number(data.get("prompt")) or 0,
            "typed": data.get("typed") is not False,
            "heard": session_list(data.get("heard")),
            "named": session_list(data.get("named")),
            "refused": session_list(data.get("refused")),
            "first": {session: mark for session, mark in first.items() if isinstance(mark, dict)
                      and isinstance(mark.get("message"), str) and number(mark.get("time")) is not None},
            "held": data.get("held") is True,
            "launching": {name: at for name, at in launching.items()
                          if isinstance(name, str) and number(at) is not None},
            "names": {name: mark for name, mark in names.items() if isinstance(name, str) and isinstance(mark, dict)
                      and number(mark.get("prompt")) is not None and number(mark.get("time")) is not None},
            "chats": {session: clean_chat(chat) for session, chat in chats.items() if isinstance(session, str)},
            "set_aside": data.get("set_aside") if isinstance(data.get("set_aside"), str) else None,
            "mode": data.get("mode") if isinstance(data.get("mode"), str) else None,
            "turns": [turn for turn in map(clean_turn, data.get("turns") if isinstance(data.get("turns"), list)
                                           else []) if turn]}


def own_copy(path, name):
    """Whether name is one that read_state could have given a copy of the file at path: the path, ".broken-" and
    digits. Any other value in the file goes into no context, since a sync tool or another program may have put it
    there."""
    start = path + files.BROKEN_MARK
    return isinstance(name, str) and name.startswith(start) and re.fullmatch(r"[0-9]+", name[len(start):]) is not None


def read_state(path):
    """The stored state, cleaned. Call it while holding LOCK.

    A file that holds no JSON object is kept under a dated name first, since the write that follows would replace
    it, and the blank state names that copy in set_aside. When the rename fails, the state is blank with no copy, so
    the next write still replaces the file and no hook call stops on it."""
    try:
        stored = files.read_json(path)
    except ValueError:  # cut off, empty or not UTF-8
        stored = None
    if isinstance(stored, dict):
        state = cleaned(stored)
        return dict(state, set_aside=state["set_aside"] if own_copy(path, state["set_aside"]) else None)
    from hub import board  # only a damaged file needs it, and restart loads this module without it
    aside = None
    with contextlib.suppress(OSError):
        aside = board.put_aside(path)
    return dict(cleaned(None), set_aside=aside)


# the listing

def usable(row):
    """A row the check may name: a chat with a name, a pid and a session, in a terminal or in the background."""
    return isinstance(row, dict) and bool(row.get("pid")) and isinstance(row.get("name"), str) and \
        bool(row["name"].strip()) and isinstance(row.get("sessionId"), str)


def is_idle(row):
    """Whether the chat waits for its next step. A background chat with the state working still has work of its own
    between turns, such as a loop or a wait on CI."""
    return row.get("status") == "idle" and row.get("state") != "working"


def is_coordinator_row(row, coordinator_name, coordinator_sessions):
    return row.get("sessionId") in coordinator_sessions or sessions.same_name(row.get("name"), coordinator_name)


def candidates(rows, coordinator_name, coordinator_sessions):
    return [row for row in sessions.one_row_per_chat(rows or []) if usable(row)
            and not is_coordinator_row(row, coordinator_name, coordinator_sessions)]


def target_row(target, rows, title_at):
    """The row a SendMessage `to` reaches: a "uds:" address through its chat's title, a session id or a name.

    A name that more than one live chat has gives None, so no chat of the user's is taken for the coordinator's."""
    if not isinstance(target, str) or not target.strip():
        return None
    name = title_at(target) if target.startswith("uds:") else target
    found = [row for row in rows if row.get("sessionId") == target] or \
        [row for row in rows if sessions.same_name(row.get("name"), name)]
    return found[0] if len({row["sessionId"] for row in found}) == 1 else None


def busy_sessions(tasks):
    """The sessions that own an open task, so they still have work of their own."""
    return {task["owner"].get("session") for task in tasks
            if isinstance(task, dict) and isinstance(task.get("owner"), dict) and task.get("state") in BUSY_STATES}


def staying_open(state, holds, now):
    """The sessions that stay open for a reason that still stands: a keep, or a hold from holds, {session: time}."""
    def stands(chat, given):
        # a hold can be stored just after now was read, so a second ahead still counts
        return number(given) is not None and given >= (chat["worked"] or 0) and -1 <= now - given < KEEP_SECONDS

    return {session for session, chat in state["chats"].items()
            if stands(chat, holds.get(session)) or stands(chat, (chat["kept"] or {}).get("time"))}


def idle_managed(state, rows, skipped):
    """HUB's chats the listing shows idle, one row per session, sorted by name.

    skipped holds the sessions with an open task or with a reason to stay open.

    A chat open in two terminals is listed twice with one session, and is named once."""
    found = [row for row in rows if row["sessionId"] in state["chats"] and is_idle(row)
             and row["sessionId"] not in skipped]
    first = {row["sessionId"]: row for row in reversed(found)}
    return sorted(first.values(), key=lambda row: (row["name"].lower(), row["sessionId"]))


def chats_text(rows):
    return "; ".join(f"{row['name']} (session {row['sessionId']})" for row in rows)


# changes, each returning a new state

def with_chat(state, session, **values):
    chat = dict(state["chats"].get(session) or clean_chat({}), **values)
    return dict(state, chats=dict(state["chats"], **{session: chat}))


def started_after(row, moment):
    """Whether the row's chat started at or after moment, give or take a second."""
    started = number(row.get("startedAt"))
    return started is not None and started / 1000 >= moment - 1


def launched_row(key, mark, rows):
    """The one live row with the launched name that started after the launch, or None."""
    same = [row for row in rows if sessions.normalized(row["name"]) == key and started_after(row, mark["time"])]
    return same[0] if len(same) == 1 else None


def adopted(state, rows):
    """Move a name mark to the session of the one chat that the launch started."""
    found = {key: launched_row(key, mark, rows) for key, mark in state["names"].items()}
    moved = {key: row for key, row in found.items() if row is not None}
    chats = dict(state["chats"], **{row["sessionId"]: dict(clean_chat(state["chats"].get(row["sessionId"])),
                                                           name=row["name"]) for row in moved.values()})
    return dict(state, chats=chats, names={key: at for key, at in state["names"].items() if key not in moved})


def seen(state, rows, now, busy=frozenset()):
    """Each chat as this listing shows it. busy holds the sessions with an open task.

    It ends the waits of chats seen working, and of waits older than WAIT_SECONDS."""
    live = {row["sessionId"] for row in rows}
    working = {row["sessionId"] for row in rows if not is_idle(row)}

    def looked_at(session, chat):
        if session not in live:
            return chat if chat["missing"] is not None else dict(chat, missing=now, worked=now)
        over = session in working or (chat["wait"] is not None and now - chat["wait"] >= WAIT_SECONDS)
        found = dict(chat, missing=None, wait=None if over else chat["wait"])
        if session in working or session in busy:
            return dict(found, idle=None, worked=chat["worked"] if chat["idle"] is None else now)
        started = chat["idle"] if chat["idle"] is not None else now
        return dict(found, idle=started if found["wait"] is None else None)

    return dict(state, chats={session: looked_at(session, chat) for session, chat in state["chats"].items()})


def refreshed(state, rows, now, busy=frozenset()):
    return seen(adopted(state, rows), rows, now, busy)


def heard_from(prompt_text, chats):
    """The sessions whose message or idle notice the prompt carries."""
    if not isinstance(prompt_text, str):
        return set()
    names = MESSAGE_FROM.findall(prompt_text) + IDLE_NOTICE.findall(prompt_text)

    def heard(chat):
        name = chat["name"]
        return isinstance(name, str) and name.strip() and (
            any(sessions.same_name(found, name) for found in names)
            or re.search(r"(?:^|\s)" + re.escape(name) + r" is idle\b", prompt_text))

    return {session for session, chat in chats.items() if heard(chat)}


def turn(prompt_text, now, typed):
    """The prompt's entry in turns: when, whether the user typed it, and whose messages and idle notices it carries."""
    text = prompt_text if isinstance(prompt_text, str) else ""
    return {"time": now, "typed": typed, "messages": sorted(set(MESSAGE_FROM.findall(text))),
            "notices": sorted(set(IDLE_NOTICE.findall(text)))}


def recent_turns(turns, now):
    """The turns of the last TURNS_SECONDS. A turn from the future, such as after a clock change, counts as recent."""
    return [entry for entry in turns if now - entry["time"] < TURNS_SECONDS]


def begin_prompt(state, prompt_text, rows, now, typed=True, busy=frozenset(), mode=None):
    """A new prompt: count it, end the waits of chats it heard from, and, with a listing, drop chats long gone.

    A typed prompt clears every raised mark, so it names every idle chat again. The prompt also adds its turn, and
    turns older than TURNS_SECONDS drop. mode is the permission mode of the prompt's hook input, kept when given."""
    heard = heard_from(prompt_text, state["chats"])
    prompt = state["prompt"] + 1
    turns = recent_turns(state["turns"], now) + [turn(prompt_text, now, typed)]

    def started(session, chat):
        return dict(chat, wait=None if session in heard else chat["wait"], raised=chat["raised"] and not typed)

    chats = {session: started(session, chat) for session, chat in state["chats"].items()}
    names = {key: mark for key, mark in state["names"].items() if prompt - mark["prompt"] <= NAME_PROMPTS}
    fresh = dict(state, prompt=prompt, typed=typed, heard=sorted(heard), named=[], refused=[], first={}, held=False,
                 launching={}, chats=chats, names=names, turns=turns,
                 mode=mode if isinstance(mode, str) and mode else state["mode"])
    if rows is None:
        return fresh
    current = refreshed(fresh, rows, now, busy)
    return dict(current, chats={session: chat for session, chat in current["chats"].items()
                                if chat["missing"] is None or now - chat["missing"] < MISSING_SECONDS})


def raised(state, rows, now):
    """The state with these chats marked as named."""
    return functools.reduce(lambda done, row: with_chat(done, row["sessionId"], raised=True, raised_at=now), rows, state)


def unraised(state, staying, holds, now):
    """The state with no raised mark on the chats that stay open for a reason, so each is named again after it.

    The mark also goes when the chat gave a hold after it was named, since that hold may have ended before this
    prompt could see it. holds is {session: time}."""
    def held_since(session, chat):
        given = number(holds.get(session))
        return given is not None and chat["raised_at"] is not None and chat["raised_at"] < given <= now

    return dict(state, chats={session: dict(chat, raised=False) if session in staying or held_since(session, chat)
                              else chat for session, chat in state["chats"].items()})


def checked_send(state, session, message, flagged, now):
    """(new state, the refusal's text file or None) for a send to this chat. flagged says it has the idle notice.

    The first send without the notice is refused once per chat in a prompt. Another message that follows within
    SAME_REPLY_SECONDS is refused too, since it would reach the chat before the first one. The first one passes
    when it is sent again, and so does everything after it."""
    if session not in state["chats"]:
        return state, None
    digest = hashlib.sha256(json.dumps(message, sort_keys=True).encode()).hexdigest()
    first = state["first"].get(session)
    if first and first["message"] != digest and 0 <= now - first["time"] < SAME_REPLY_SECONDS:
        return state, "idle_send_order.md"
    if flagged or session in state["refused"]:
        return dict(state, first={other: mark for other, mark in state["first"].items() if other != session}), None
    return dict(state, refused=state["refused"] + [session],
                first=dict(state["first"], **{session: {"message": digest, "time": now}})), "idle_send_refusal.md"


def due_at_prompt(state, rows, skipped, now):
    """(new state, rows to name): the idle chats with no open wait that this prompt may raise, now marked.

    A typed prompt may raise every one. Any other prompt only the chats whose own message or notice it carries,
    and the chats idle for IDLE_SECONDS."""
    def may_raise(chat, session):
        return chat["wait"] is None and not chat["raised"] and (
            state["typed"] or session in state["heard"]
            or (chat["idle"] is not None and now - chat["idle"] >= IDLE_SECONDS))

    due = [row for row in idle_managed(state, rows, skipped)
           if may_raise(state["chats"][row["sessionId"]], row["sessionId"])]
    return dict(raised(state, due, now), named=[row["sessionId"] for row in due]), due


def due_at_turn_end(state, rows, skipped, now):
    """(new state, rows that hold the turn end): those not acted on in this prompt, now marked.

    After a typed prompt every idle chat counts, else only the chats this prompt named."""
    due = [row for row in idle_managed(state, rows, skipped)
           if state["chats"][row["sessionId"]]["acted"] != state["prompt"]
           and (state["typed"] or row["sessionId"] in state["named"])]
    return raised(state, due, now), due


def acted(state, session, name, kind, now, wait=None):
    """The coordinator acted on a chat. Only a step clears its raised mark, so its next message names it again.

    A step and a dispose end its reason to stay open."""
    more = {"step": {"raised": False, "idle": None, "worked": now}, "dispose": {"worked": now}}.get(kind, {})
    return with_chat(state, session, name=name, acted=state["prompt"], kind=kind, wait=wait, **more)


def kept_open(state, session, why, now):
    """The coordinator said why this chat stays open. The raised mark goes, so it is named again when the reason ends."""
    return with_chat(state, session, raised=False, kept={"why": why, "time": now})


def launch_allowed(state, name, now):
    """A `claude -n` launch that no part refused, before it runs."""
    return dict(state, launching=dict(state["launching"], **{sessions.normalized(name): now}))


def launch_ran(state, name):
    """The launch ran, so the chat it started may now take the name mark."""
    key = sessions.normalized(name)
    if key not in state["launching"]:
        return state
    mark = {"prompt": state["prompt"], "time": state["launching"][key]}
    return dict(state, launching={other: at for other, at in state["launching"].items() if other != key},
                names=dict(state["names"], **{key: mark}))


def named_in_dialog(tool_input, state):
    """The sessions of HUB's chats that a question dialog names as a whole word."""
    texts = []
    for question in (tool_input or {}).get("questions") or []:
        if isinstance(question, dict):
            texts += [question.get("question"), question.get("header")]
            texts += [option.get(key) for option in question.get("options") or [] if isinstance(option, dict)
                      for key in ("label", "description")]
    joined = "\n".join(text for text in texts if isinstance(text, str))

    def named(name):
        return isinstance(name, str) and name.strip() and \
            re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", joined, re.IGNORECASE)

    return {session for session, chat in state["chats"].items() if named(chat["name"])}


def launched_name(words):
    """The name a `claude -n NAME` launch gives, from its words, or None."""
    try:
        tokens = shlex.split(words or "")
    except ValueError:  # an open quote, such as the end of a quoted command around the launch
        tokens = (words or "").split()
    for index, token in enumerate(tokens):
        if token in ("-n", "--name") and index + 1 < len(tokens):
            return tokens[index + 1].strip("'\"`") or None
        if token.startswith("--name="):
            return token[len("--name="):].strip("'\"`") or None
    return None

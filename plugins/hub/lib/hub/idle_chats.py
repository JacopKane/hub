"""Which of the coordinator's chats sit idle with no next step, kept as plain data.

The coordinator's chats are the chats it started with a `claude -n` launch,
brought back with chats resume, or sent work with the idle notice. The
coordinator itself is never one of them. The state lives in one file:

    {"prompt": n, "refused": [sessions], "held": bool, "launching": {name: time},
     "names": {name: {"prompt", "time"}}, "chats": {session: {"name", "wait", "acted", "kind"}}}

prompt counts the coordinator's user prompts. refused holds the chats whose
send without the idle notice was refused in this prompt, and held whether the
turn end was held in it. launching holds the `claude -n` launches of this
prompt that were allowed to run, and when. names holds those launches that ran
and that the listing does not show yet. Only the one live chat with that name
that started after the launch becomes the coordinator's, so a chat of the user's
with the same name never does. wait is when a send with the idle notice went out, or None.
acted is the prompt in which the coordinator last gave the chat a step, asked
the user about it, or closed it, and kind says which.

A wait ends when the chat's message or idle notice reaches a prompt, when the
chat is seen working, or WAIT_SECONDS after the send at the next check. There
is no timer: checks run only on the coordinator's own prompts, sends and turn
ends. The functions here are pure. The edge that reads the listing, the clock
and the file is in the coordinator's handler and chats_cli.
"""
import re

from hub import sessions

STATE = "coordinator_idle.json"
LOCK = "coordinator_idle.lock"
WAIT_SECONDS = 300  # a chat that took the work turns busy within seconds, so an open wait this old was missed
NAME_PROMPTS = 10  # prompts a launched name may take to show in the listing
BUSY_STATES = ("running", "held", "waiting_on_chat")  # a chat's own open task on the task list
MESSAGE_FROM = re.compile(r'<cross-session-message\b[^>]*\bfrom-name="([^"]+)"')
IDLE_NOTICE = re.compile(r'\[Cross-session idle notice\]\s*"([^"]+)"')
RESUME = re.compile(r"hub_switch\.py['\"]?\s+chats\s+resume\s+([A-Za-z0-9_-]+)")


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def clean_chat(chat):
    chat = chat if isinstance(chat, dict) else {}
    name = chat.get("name")
    return {"name": name if isinstance(name, str) else None, "wait": number(chat.get("wait")),
            "acted": number(chat.get("acted")), "kind": chat.get("kind") if isinstance(chat.get("kind"), str) else None}


def cleaned(data):
    """The state as written, or a blank one where a part is missing or broken."""
    data = data if isinstance(data, dict) else {}
    chats = data.get("chats") if isinstance(data.get("chats"), dict) else {}
    names = data.get("names") if isinstance(data.get("names"), dict) else {}
    launching = data.get("launching") if isinstance(data.get("launching"), dict) else {}
    refused = data.get("refused") if isinstance(data.get("refused"), list) else []
    return {"prompt": number(data.get("prompt")) or 0,
            "refused": [session for session in refused if isinstance(session, str)],
            "held": data.get("held") is True,
            "launching": {name: at for name, at in launching.items()
                          if isinstance(name, str) and number(at) is not None},
            "names": {name: mark for name, mark in names.items() if isinstance(name, str) and isinstance(mark, dict)
                      and number(mark.get("prompt")) is not None and number(mark.get("time")) is not None},
            "chats": {session: clean_chat(chat) for session, chat in chats.items() if isinstance(session, str)}}


# the listing

def usable(row):
    """A row the check may name: an interactive chat with a name, a pid and a session."""
    return isinstance(row, dict) and row.get("kind", "interactive") == "interactive" and bool(row.get("pid")) and \
        isinstance(row.get("name"), str) and bool(row["name"].strip()) and isinstance(row.get("sessionId"), str)


def is_coordinator_row(row, coordinator_name, coordinator_sessions):
    return row.get("sessionId") in coordinator_sessions or sessions.same_name(row.get("name"), coordinator_name)


def candidates(rows, coordinator_name, coordinator_sessions):
    return [row for row in rows or [] if usable(row)
            and not is_coordinator_row(row, coordinator_name, coordinator_sessions)]


def target_row(target, rows, title_at):
    """The row a SendMessage `to` reaches: a "uds:" address through its chat's title, a session id or a name."""
    if not isinstance(target, str) or not target.strip():
        return None
    name = title_at(target) if target.startswith("uds:") else target
    return next((row for row in rows if row.get("sessionId") == target or sessions.same_name(row.get("name"), name)),
                None)


def busy_sessions(tasks):
    """The sessions that own an open task, so they still have work of their own."""
    return {task["owner"].get("session") for task in tasks
            if isinstance(task, dict) and isinstance(task.get("owner"), dict) and task.get("state") in BUSY_STATES}


def idle_managed(state, rows, busy):
    """HUB's chats the listing shows idle with no open task, sorted by name."""
    found = [row for row in rows if row["sessionId"] in state["chats"] and row.get("status") == "idle"
             and row["sessionId"] not in busy]
    return sorted(found, key=lambda row: (row["name"].lower(), row["sessionId"]))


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
    same = [row for row in rows if sessions.normalized(row["name"]) == key]
    return same[0] if len(same) == 1 and started_after(same[0], mark["time"]) else None


def adopted(state, rows):
    """Move a name mark to the session of the one chat that the launch started."""
    found = {key: launched_row(key, mark, rows) for key, mark in state["names"].items()}
    moved = {key: row for key, row in found.items() if row is not None}
    chats = dict(state["chats"], **{row["sessionId"]: dict(clean_chat(state["chats"].get(row["sessionId"])),
                                                           name=row["name"]) for row in moved.values()})
    return dict(state, chats=chats, names={key: at for key, at in state["names"].items() if key not in moved})


def seen(state, rows, now):
    """End the waits of chats seen working, and of waits older than WAIT_SECONDS."""
    working = {row["sessionId"] for row in rows if row.get("status") != "idle"}

    def wait_left(session, chat):
        over = session in working or (chat["wait"] is not None and now - chat["wait"] >= WAIT_SECONDS)
        return dict(chat, wait=None) if over else chat

    return dict(state, chats={session: wait_left(session, chat) for session, chat in state["chats"].items()})


def refreshed(state, rows, now):
    return seen(adopted(state, rows), rows, now)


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


def begin_prompt(state, prompt_text, rows, now):
    """A new user prompt: count it, end the waits of chats it heard from, and, with a listing, drop gone chats."""
    heard = heard_from(prompt_text, state["chats"])
    prompt = state["prompt"] + 1
    chats = {session: dict(chat, wait=None) if session in heard else chat for session, chat in state["chats"].items()}
    names = {key: mark for key, mark in state["names"].items() if prompt - mark["prompt"] <= NAME_PROMPTS}
    fresh = dict(state, prompt=prompt, refused=[], held=False, launching={}, chats=chats, names=names)
    if rows is None:
        return fresh
    live = {row["sessionId"] for row in rows}
    kept = refreshed(fresh, rows, now)
    return dict(kept, chats={session: chat for session, chat in kept["chats"].items() if session in live})


def due_at_prompt(state, rows, busy):
    return [row for row in idle_managed(state, rows, busy) if state["chats"][row["sessionId"]]["wait"] is None]


def due_at_turn_end(state, rows, busy):
    return [row for row in idle_managed(state, rows, busy)
            if state["chats"][row["sessionId"]]["acted"] != state["prompt"]]


def acted(state, session, name, kind, wait=None):
    return with_chat(state, session, name=name, acted=state["prompt"], kind=kind, wait=wait)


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
    tokens = (words or "").split()
    for index, token in enumerate(tokens):
        if token in ("-n", "--name") and index + 1 < len(tokens):
            return tokens[index + 1].strip("'\"`") or None
        if token.startswith("--name="):
            return token[len("--name="):].strip("'\"`") or None
    return None


def resumed_session(command):
    found = RESUME.search(command) if isinstance(command, str) else None
    return found.group(1) if found else None

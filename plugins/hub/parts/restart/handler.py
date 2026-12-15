"""The restart part, in Claude Code.

It keeps hub's session records (sessions.note), which hold each chat's
terminal, arguments and folder. restart.py reads them to find a chat's tmux
pane or iTerm tab and to bring the chat back with its own flags. The time
of a chat's last prompt goes there too, since a "ready --jobs-may-stop"
covers no job that a later prompt started. So does the path of its log, as
transcript_path. A restart reads that log before it stops an idle chat
without a question. The
restart itself runs from the hub-restart skill, never from a hook.

When auto mode refuses the chat's own `restart.py ready`, the time goes to
the record as ready_refused, by the kind of run it was for. That refusal
counts as the chat's no until a ready of its own goes through after it, or
until the user types in the chat (lib/hub/restart_answers.py). Only a real
verdict counts, never a refusal with no verdict, a call of one of the chat's
agents, or a ready for another chat's session. The hook gives no answer, so
the chat never hears that it should try again. marks_refusals in the record
says that the chat runs a hub that keeps these marks.

When auto mode refuses a `chats dispose` from a chat or one of its agents,
each chat that call could close gets the time in its record as
close_refused. The same rules hold, except that an agent's call counts too.
A name that two running chats share marks both. Then neither dispose nor a
shutdown closes that chat, even after its ready, until the user types in it.
So a refused close never comes back by another route.

Any tool call that auto mode refuses with a real verdict, in the chat or one
of its agents, puts the time in the record as refused_call_at. A restart asks
that chat until its next prompt, even after the relay drops its record.

With restart.gap_steps on, a prompt in a chat that an armed gap step waits
for gets one line saying so: once per arm, then at most every 30 minutes
(gap_steps.reminders). A step that would be refused, as after a hub update,
gets one line with the reason instead.

doctor(flags) says what a restart would do now and how the newest run went.
A chat that a cut-off run left stopped gets a warning.
"""
import importlib.util
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import prompts, sessions, step_calls  # noqa: E402
from hub.auto_mode import no_verdict  # noqa: E402

SCRIPT = "restart.py"
KINDS = ("restart", "shutdown")


def handle(event, hook_input, flags, answer):
    if event == "PermissionDenied":
        # Each mark runs on its own, so one that fails to write never skips the others. The first error still shows.
        errors = []
        for mark in (mark_refused_close, mark_refused_ready, mark_refused_call):
            try:
                mark(hook_input)
            except Exception as error:  # noqa: BLE001  raised below, once every mark had its turn
                errors.append(error)
        if errors:
            raise errors[0]
        return
    if event in ("SessionStart", "UserPromptSubmit", "SessionEnd"):
        sessions.note(event, hook_input)
    log = {"transcript_path": hook_input["transcript_path"]} if isinstance(hook_input.get("transcript_path"), str) \
        else {}
    if event == "SessionStart" and hook_input.get("session_id") and not hook_input.get("agent_id"):
        sessions.update(hook_input["session_id"], marks_refusals=True, **log)
    if event == "UserPromptSubmit" and hook_input.get("session_id") and not hook_input.get("agent_id"):
        now = time.time()
        sessions.update(hook_input["session_id"], prompted=now, marks_refusals=True, **log,
                        **({"user_prompted": now} if prompts.from_user(hook_input) else {}))
    if event == "UserPromptSubmit" and flags.runs("restart.gap_steps") and hook_input.get("session_id"):
        for line in gap_reminders(hook_input["session_id"]):
            answer.add_context(line)
    if event in ("SessionStart", "UserPromptSubmit") and flags.runs("restart.release_watch") \
            and not hook_input.get("agent_id"):
        for line in release_lines(flags, hook_input):
            answer.add_context(line)


def refused_kinds(command, session):
    """The kinds of run the command's own ready was for, each once: --for, a restart when it names none. A ready
    with another chat's --session is left out."""
    found = []
    for words in step_calls.step_words(command, script=SCRIPT):
        if words[:1] != ["ready"]:
            continue
        values = option_values(words[1:])
        if values.get("--session", session) == session and values.get("--for", "restart") in KINDS:
            found.append(values.get("--for", "restart"))
    return list(dict.fromkeys(found))


def option_values(words):
    """{option: value} of the words, as --name value or --name=value."""
    values = {}
    for index, word in enumerate(words):
        name, joined, value = word.partition("=")
        if name in ("--for", "--session"):
            if joined:
                values[name] = value
            elif index + 1 < len(words):
                values[name] = words[index + 1]
    return values


def refused_command(hook_input, with_agents=False):
    """The command of the chat's own Bash call that auto mode refused with a real verdict, else None. With
    with_agents, a call of one of the chat's agents counts too."""
    tool_input = hook_input.get("tool_input")
    if not hook_input.get("session_id") or (hook_input.get("agent_id") and not with_agents) \
            or hook_input.get("tool_name") != "Bash" \
            or no_verdict(hook_input.get("reason") or "") or not isinstance(tool_input, dict):
        return None
    return tool_input.get("command")


def mark_refused_ready(hook_input):
    """Keep the time auto mode refused the chat's own ready, so it counts as a no."""
    session = hook_input.get("session_id")
    command = refused_command(hook_input)
    if command is None:
        return
    kinds = refused_kinds(command, session)
    data = sessions.record(session) if kinds else None
    if data is None:
        return
    old = data.get("ready_refused") if isinstance(data.get("ready_refused"), dict) else {}
    now = time.time()
    sessions.update(session, ready_refused={**old, **{kind: now for kind in kinds}}, marks_refusals=True)


def mark_refused_call(hook_input):
    """Keep the time auto mode refused any tool call of the chat or its agents, so a restart asks the chat until
    its next prompt, even after the permission relay drops its record of the refusal."""
    session = hook_input.get("session_id")
    if session and not no_verdict(hook_input.get("reason") or ""):
        sessions.update(session, refused_call_at=time.time())


def disposed_chats(command):
    """The chats a command closes with the step's chats dispose, or with chats_cli.py dispose, each once. A quoted
    name stays one word."""
    found = [words[2:] for words in step_calls.step_args(command) if words[:2] == ["chats", "dispose"]]
    found += [words[1:] for words in step_calls.step_args(command, script="chats_cli.py") if words[:1] == ["dispose"]]
    return list(dict.fromkeys(word for words in found for word in words))


def is_session(chat):
    return bool(chat) and not sessions.SAFE_ID.search(chat)


def chat_sessions(chat, rows):
    """Every session a dispose of this chat could close. A session id is that one chat. Else each running chat
    whose name, title or short id is the chat's name, so a name two chats share marks both. Without a listing, the
    records' titles count."""
    if is_session(chat) and (sessions.record(chat) is not None or any(row.get("sessionId") == chat for row in rows or [])):
        return [chat]
    if rows is None:
        return [data["session"] for data in sessions.records() if isinstance(data["session"], str)
                and sessions.is_alive(data) and named(chat, data["session"], None)]
    return sorted({row["sessionId"] for row in rows if row.get("pid") and isinstance(row.get("sessionId"), str)
                   and named(chat, row["sessionId"], row.get("name"))})


def named(chat, session, name):
    data = sessions.record(session) if is_session(session) else None
    return any(sessions.same_name(each, chat) for each in (name, (data or {}).get("title"), session[:8]))


def mark_refused_close(hook_input):
    """Keep the time auto mode refused a dispose of the chat or one of its agents in each chat it could have closed,
    so nothing closes them. A name that matches no running chat marks nothing, as the dispose would close nothing
    either."""
    command = refused_command(hook_input, with_agents=True)
    chats = disposed_chats(command) if command else []
    if not chats:
        return
    rows = sessions.listing() if any(not is_session(chat) or sessions.record(chat) is None for chat in chats) else []
    rows = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else None
    now = time.time()
    for session in dict.fromkeys(session for chat in chats for session in chat_sessions(chat, rows)):
        sessions.update(session, close_refused=now)


def release_lines(flags, hook_input):
    """The calling chat's release notice when this hook announced a newer Claude Code. A prompt never fails on it."""
    try:
        return load("release_watch.py", "hub_part_restart_release_watch").check(flags, hook_input)
    except Exception:  # noqa: BLE001  a broken watch must not take every part's prompt output with it
        return []


def gap_reminders(session):
    """The reminder lines for the armed gap steps that wait for this chat and are due one. A prompt never fails on them."""
    try:
        return [gap_line(step_id, why)
                for step_id, why in load("gap_steps.py", "hub_part_restart_gap_steps").reminders(session)]
    except Exception:  # noqa: BLE001  one broken step file must not take every part's prompt output with it
        return []


def gap_line(step_id, why):
    """The line for a step that waits for this chat, or for one that would be refused, with why."""
    with open(os.path.join(HERE, "text", "gap_refused.md" if why else "gap_reminder.md"), encoding="utf-8") as handle:
        return " ".join(handle.read().split()).format(id=step_id, why=why)


def load(file_name, module_name):
    """A file beside this one, loaded by its path."""
    spec = importlib.util.spec_from_file_location(module_name, os.path.join(HERE, file_name))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_restart():
    """restart.py, beside this file, by its path."""
    return load("restart.py", "hub_part_restart_tool")


def doctor(flags):
    restart = load_restart()
    values = {flag_id: flags.value(flag_id) for flag_id in
              (restart.PART, *(f"{restart.PART}.{child}" for child in restart.CHILDREN))}
    found = restart.doctor_lines(values)
    if values.get(f"{restart.PART}.release_watch") is not None:
        found += load("release_watch.py", "hub_part_restart_release_watch").doctor_lines()
    return found

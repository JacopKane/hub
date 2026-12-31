"""The sweep part, in Claude Code: the reply watch's lines in the coordinator chat.

At the coordinator's start it proposes a date watch while none exists and none was asked for or turned down, and
names each date watch that waits for its Add or missed a run. At its start and at each of its prompts it names,
once, an ask for a date watch that never reached the schedule and each watch run that ended done with no record,
and says when a note about new replies could not be written. It knows the coordinator by its title, and
reads the chat listing only when it has a note to write. Other chats and agents get no lines. At a notification
that a prompt waits for the user, a chat that runs a date watch, matched by its job's session and not by its name,
raises the watch's permission alarm. At the start of any chat that is not an agent, while
sweep.phone_notifications is on, it first starts KDE Connect, once per restart, if a paired phone is not linked
(see phone_link). An error is logged and skipped, so the other parts still answer.

doctor(flags) says when the state was damaged and started again, for as long as that can still tell a reply twice.
"""
import os
import sys
import traceback

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import board, clock, files, mail, phone_link, replies, replies_state, resolve, sessions  # noqa: E402

EVENTS = ("SessionStart", "UserPromptSubmit", "Notification")
DAY = 24 * 60 * 60


def handle(event, hook_input, flags, answer):
    if event == "SessionStart" and not hook_input.get("agent_id") and flags.runs(phone_link.CHILD):
        try:
            phone_link.keep_running()
        except Exception:  # noqa: BLE001  a failed start never blocks the chat's start
            log_error()
    if event not in EVENTS or hook_input.get("agent_id") or not flags.runs(replies_state.CHILD):
        return
    try:
        if event == "Notification":
            if hook_input.get("notification_type") in board.WAITING:
                replies_state.prompt_waits(hook_input.get("session_id"))
        elif is_coordinator(hook_input, flags):
            answer.add_context("\n".join(replies_state.prompt_lines(flags, sessions.listing,
                                                                     starting=event == "SessionStart")))
    except replies_state.Refused:  # a busy schedule or state, so the next prompt gives the lines
        pass
    except Exception:  # noqa: BLE001  the watch never costs the other parts their answer
        log_error()


def is_coordinator(hook_input, flags):
    name = sessions.name_of(hook_input, use_listing=False)
    return mail.runs(flags, "coordinator") and sessions.same_name(name, mail.coordinator_name(flags))


def log_error():
    try:
        files.append_text(files.state_path("errors.log"), f"{resolve.now()} sweep\n{traceback.format_exc()}\n")
    except OSError:
        pass


def doctor(flags):
    """The doctor's line while a damaged state was set aside recently enough that a reply may be told again."""
    if not flags.runs(replies_state.CHILD):
        return []
    try:
        damaged_at = os.stat(os.path.join(replies_state.folder(), replies_state.DAMAGED_NAME)).st_mtime
    except OSError:
        return []
    if clock.epoch() - damaged_at > replies.OLDEST_ROW_DAYS * DAY:
        return []
    return [("warning", replies.say("doctor_state", days=replies.OLDEST_ROW_DAYS))]

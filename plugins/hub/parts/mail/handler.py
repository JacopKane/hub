"""The mail part, in Claude Code.

At each start it keeps the chat's session record (sessions.note), so a mail
command run in the chat finds its sender with the coordinator part off. It
deletes read notes past mail.keep_days, leaves the day's reminders and adds
the chat's unread count to the start context. It lists the mail folder
first and returns at once when nothing is unread, so a start with no mail
reads no chat listing. At session end it drops the record.

doctor(flags) warns about notes unread for more than mail.stale_days.
"""
import os
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import mail, sessions  # noqa: E402

PART = mail.PART


def handle(event, hook_input, flags, answer):
    sessions.note(event, hook_input)
    if event != "SessionStart" or hook_input.get("agent_id"):
        return
    at = mail.now()
    notes = mail.load_notes()
    if flags.runs(f"{PART}.at_start"):
        notes = mail.delete_expired(notes, at, mail.number(flags, f"{PART}.keep_days", mail.KEEP_DAYS))
    unread = [note for note in notes if mail.is_unread(note)]
    if not unread:
        return
    rows = sessions.listing()
    mail.remind(flags, at, unread, rows)
    if flags.runs(f"{PART}.at_start"):
        answer.add_context(start_counts(hook_input, flags, unread, rows))


def start_counts(hook_input, flags, unread, rows):
    """The chat's own count, and the user's count where the user's notes show."""
    coordinator = mail.coordinator_name(flags)
    is_coordinator_chat = hook_input.get("session_id") in mail.coordinator_sessions(flags, rows)
    name = sessions.name_of(hook_input)
    own = sum(1 for note in unread if mail.addressed_to(note, name, coordinator, is_coordinator_chat))
    user = sum(1 for note in unread if note["to"] == mail.USER)
    lines = [mail.text("start_count_one") if own == 1 else mail.text("start_count", count=own)] if own else []
    if user and is_coordinator_chat:
        lines.append(mail.text("user_count_coordinator",
                               notes="1 unread note" if user == 1 else f"{user} unread notes"))
    elif user and not mail.coordinator_running(flags, rows):
        lines.append(mail.text("user_count_one") if user == 1 else mail.text("user_count", count=user))
    return "\n".join(lines)


def doctor(flags):
    """What the step's doctor says: the notes that waited unread too long."""
    days = mail.number(flags, f"{PART}.stale_days", mail.STALE_DAYS)
    stale = mail.stale_notes(flags, mail.now())
    if not stale:
        return []
    listed = ", ".join(f"{note['id']} for {note['to']}" for note in stale)
    line = mail.text("doctor_stale_one", days=days, list=listed) if len(stale) == 1 else \
        mail.text("doctor_stale", count=len(stale), days=days, list=listed)
    return [("warning", line)]

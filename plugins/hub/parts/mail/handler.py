"""The mail part, in Claude Code.

At each start it keeps the chat's session record (sessions.note), so a mail
command run in the chat finds its sender with the coordinator part off. It
deletes read notes past mail.keep_days, leaves the day's reminders and adds
the chat's unread count to the start context. It lists the mail folder
first and returns at once when nothing is unread. It reads the chat listing
only when a reminder is due or the count needs to know which chat is the
coordinator. An error in the mail work is logged and skipped, so the other
parts' start text still arrives. At session end it drops the record.

doctor(flags) warns about notes unread for more than mail.stale_days.
"""
import os
import sys
import traceback

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import files, mail, resolve, sessions  # noqa: E402

PART = mail.PART


def handle(event, hook_input, flags, answer):
    sessions.note(event, hook_input)
    if event != "SessionStart" or hook_input.get("agent_id"):
        return
    try:
        at_start(hook_input, flags, answer)
    except Exception:  # noqa: BLE001  mail never costs the other parts their start text
        log_error()


def at_start(hook_input, flags, answer):
    at = mail.now()
    notes = mail.load_notes()
    if flags.runs(f"{PART}.at_start"):
        notes = mail.delete_expired(notes, at, mail.number(flags, f"{PART}.keep_days", mail.KEEP_DAYS))
    unread = [note for note in notes if mail.is_unread(note)]
    if not unread:
        return
    listing = []

    def rows():
        """The chat listing, read once and only when something needs it."""
        if not listing:
            listing.append(sessions.listing())
        return listing[0]

    if any(mail.reminder_due(note, at) for note in unread):
        mail.remind(flags, at, unread, rows())
    if flags.runs(f"{PART}.at_start"):
        answer.add_context(start_counts(hook_input, flags, unread, rows))


def log_error():
    try:
        files.append_text(files.state_path("errors.log"), f"{resolve.now()} mail\n{traceback.format_exc()}\n")
    except OSError:
        pass


def start_counts(hook_input, flags, unread, rows):
    """The chat's own count, and the user's count where the user's notes show.

    rows gives the chat listing. It is read only when the coordinator part runs and a note is for the
    coordinator or the user, since only those counts depend on which chat is the coordinator.
    """
    needs_listing = flags.runs("coordinator") and any(note["to"] in (mail.USER, mail.COORDINATOR) for note in unread)
    rows = rows() if needs_listing else []
    coordinator = mail.coordinator_name(flags)
    coordinators = mail.coordinator_sessions(flags, rows)
    is_coordinator_chat = hook_input.get("session_id") in coordinators
    name = sessions.name_of(hook_input)
    in_background = mail.in_background(hook_input.get("session_id"), rows)
    own = sum(1 for note in unread if mail.addressed_to(note, name, coordinator, is_coordinator_chat,
                                                        yields=in_background and bool(coordinators)))
    user = sum(1 for note in unread if note["to"] == mail.USER)
    lines = [mail.text("start_count_one") if own == 1 else mail.text("start_count", count=own)] if own else []
    if user and is_coordinator_chat:
        lines.append(mail.text("user_count_coordinator",
                               notes="1 unread note" if user == 1 else f"{user} unread notes"))
    elif user and rows is not None and not coordinators and not in_background:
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

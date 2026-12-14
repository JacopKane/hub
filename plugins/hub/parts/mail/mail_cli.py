"""Hub mail's command: leave, list and read notes.

    mail send <chat name | coordinator | user> <title> [--body <text>] [--from <name>]
    mail [list [user | <chat name>]] [--all] [--json]
    mail read <id>

The body comes on standard input when --body is not given. The command
finds its chat by walking up its parent processes until it meets the
process of a chat that hub holds a record of. Inside a chat a note is always
from that chat, so --from is refused. Outside any chat, as under launchd,
--from names the script, and it may not be user, coordinator or the
coordinator's name. Each run also leaves the reminders that are due.
"""
import argparse
import json
import os
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import board, mail, resolve, sessions  # noqa: E402


class Refused(Exception):
    """A step the command does not take, with the line that says why."""


def parser():
    top = argparse.ArgumentParser(prog="mail", description="Leave, list and read notes for a chat or the user.")
    commands = top.add_subparsers(dest="command")
    send = commands.add_parser("send", help="leave a note")
    send.add_argument("to", help="a chat's name, coordinator or user")
    send.add_argument("title")
    send.add_argument("--body", help="the note's text, else standard input")
    send.add_argument("--from", dest="sender", help="the script's name, only outside a chat")
    listing = commands.add_parser("list", help="list unread notes")
    listing.add_argument("whose", nargs="?", help="user or a chat's name, else this chat")
    for command in (top, listing):
        command.add_argument("--all", action="store_true", help="read notes too, until they expire")
        command.add_argument("--json", action="store_true", help="the notes as JSON, for scripts")
    read = commands.add_parser("read", help="print a note and mark it read")
    read.add_argument("id")
    return top


class Context:
    """Who runs the command, read once: the flags, the chat listing, this chat and the coordinator."""

    def __init__(self):
        self.flags = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]
        self.at = mail.now()
        self.session = board.own_session()
        self.rows = sessions.listing()  # None when the listing failed, so no one knows which chats run
        self.coordinator = mail.coordinator_name(self.flags)
        self.coordinator_sessions = mail.coordinator_sessions(self.flags, self.rows)
        self.in_background = mail.in_background(self.session, self.rows)
        self.name = self.chat_name() if self.session else None

    def chat_name(self):
        data = sessions.record(self.session) or {}
        row = sessions.row_for(self.rows, self.session) or {}
        name = data.get("title") or row.get("name")
        return name if isinstance(name, str) and name.strip() else self.session[:8]

    @property
    def is_coordinator_chat(self):
        return self.session in self.coordinator_sessions

    @property
    def coordinator_runs(self):
        return bool(self.coordinator_sessions)

    @property
    def yields(self):
        """Whether a coordinator in a terminal reads the coordinator's notes in place of this background chat."""
        return self.in_background and self.coordinator_runs


def body_of(arguments):
    """The note's text. A script may send output that is not UTF-8, so each byte that is not becomes a mark."""
    if arguments.body is not None:
        body = arguments.body.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    else:
        sys.stdin.reconfigure(errors="replace")
        body = sys.stdin.read()
    if len(body) > mail.BODY_LIMIT:
        raise Refused(mail.text("body_too_long"))
    return body


def sender_of(arguments, context):
    """(name, sent by a script) of the note, by the --from rules."""
    if context.session:
        if arguments.sender is not None:
            raise Refused(mail.text("from_inside_chat"))
        return context.name, False
    name = mail.clean(arguments.sender or "", mail.NAME_LIMIT)
    if not name:
        raise Refused(mail.text("needs_from"))
    if mail.is_reserved(name, context.coordinator):
        raise Refused(mail.text("from_reserved", name=context.coordinator))
    return name, True


def send(arguments, context):
    sender, script = sender_of(arguments, context)
    to = mail.target(arguments.to)
    if not to:
        raise Refused(mail.text("needs_to"))
    body = body_of(arguments)
    known = mail.known_names(context.rows)
    note = mail.create(mail.new_note(sender, script, to, arguments.title, body, context.at))
    mail.deliver(note, context.flags, context.rows, context.at)
    unknown = to not in (mail.USER, mail.COORDINATOR) and not any(sessions.same_name(to, name) for name in known)
    lines = [mail.text("unknown_name", to=to, names=", ".join(known))] if unknown else []
    lines.append(mail.text("sent", id=note["id"], to=to))
    return lines if context.rows is not None else lines + [mail.text("no_listing_no_notice")]


def whose_notes(arguments, context):
    """(the name the list is for, a test for its notes)."""
    whose = mail.target(arguments.whose or "") if getattr(arguments, "whose", None) else None
    if whose == mail.USER:
        return mail.USER, lambda note: note["to"] == mail.USER
    if whose:
        return whose, lambda note: mail.addressed_to(note, whose, context.coordinator,
                                                     sessions.same_name(whose, context.coordinator))
    if context.session:
        return context.name, lambda note: mail.addressed_to(note, context.name, context.coordinator,
                                                            context.is_coordinator_chat, context.yields)
    return "anyone", lambda note: True


def list_notes(arguments, context):
    whose, belongs = whose_notes(arguments, context)
    notes = [note for note in mail.load_notes() if belongs(note) and (arguments.all or mail.is_unread(note))]
    if arguments.json:
        return [json.dumps(notes, indent=2, ensure_ascii=False)]
    if not notes:
        return [mail.text("no_unread", to=whose)]
    return [f"{note['id']}  {note['from']}  \"{note['title']}\"  {mail.time_of(note['time'])}"
            + ("" if mail.is_unread(note) else f"  read by {note['read_by']}") for note in notes]


def may_mark(note, context):
    """Whether this chat is the note's reader, so reading it marks it read."""
    if not context.session:
        return False
    if note["to"] == mail.USER:
        return context.is_coordinator_chat or (context.rows is not None and not context.coordinator_runs
                                               and not context.in_background)
    return mail.addressed_to(note, context.name, context.coordinator, context.is_coordinator_chat, context.yields)


def read(arguments, context):
    note = mail.find(arguments.id)
    if note is None:
        raise Refused(mail.text("no_such_note", id=mail.clean(arguments.id, mail.TITLE_LIMIT)))
    header = "read_header_script" if note.get("script") else "read_header"
    lines = [mail.text(header, id=note["id"], sender=note["from"], to=note["to"], time=mail.time_of(note["time"])),
             f"\"{note['title']}\"", "", note["body"]]
    if not mail.is_unread(note):
        if note["to"] == mail.USER:
            lines += ["", mail.text("already_shown", chat=note["read_by"], time=mail.time_of(note["read_at"]))]
        return lines
    if may_mark(note, context):
        mail.save(dict(note, read_at=context.at, read_by=context.name))
        return lines
    if note["to"] == mail.USER and context.session and context.rows is None:
        return lines + ["", mail.text("no_listing_still_unread")]
    reader = mail.reader_name(note, context.coordinator)
    return lines + ["", mail.text("not_your_note", to=note["to"], reader=reader)]


def main(argv):
    arguments = parser().parse_args(argv)
    try:
        context = Context()
        command = {"send": send, "read": read}.get(arguments.command, list_notes)
        lines = command(arguments, context)
        mail.remind(context.flags, context.at, rows=context.rows)
    except Refused as refusal:
        print(str(refusal), file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

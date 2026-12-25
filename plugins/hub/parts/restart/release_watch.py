"""The release watch: tell the user once when a newer Claude Code is on disk while older chats still run.

restart's handler calls check() at SessionStart and UserPromptSubmit. Each
time it costs one realpath of `claude` and one read of
<state>/restart/release.json ({seen, announced}). Only when the version on
disk differs from seen does it take restart/release.lock without waiting,
read the chats and decide, so two chats never both announce.

The pure core is install_of and notice_due. The rest is the edge:
the state, the lock, the chat listing, mail, chat notices and the notification.
restart.py and apply.py load this file by its path for install_of.

    release_watch.py status    prints "<shape> <name> <version>", or "none <why>"
"""
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import files, newest  # noqa: E402

STATE = os.path.join("restart", "release.json")
LOCK = os.path.join("restart", "release.lock")
SENDER = "release watch"
# While both run, the coordinator's check moves the topic chats by itself after an update.
AFTER_UPDATE = "restart.after_update"
UPKEEP = "coordinator.upkeep"
SHAPES = (("cask", re.compile(r"/Caskroom/([^/]+)/([^/]+)/[^/]+$")),
          ("formula", re.compile(r"/Cellar/([^/]+)/([^/]+)/")),
          ("native", re.compile(r"/\.local/share/(claude)/versions/([^/]+)$")))


# the pure core

def install_of(path):
    """{shape, name, version} of the Claude Code install at a resolved path, or None for any other path."""
    for shape, pattern in SHAPES:
        found = pattern.search(path or "")
        if found and newest.version_key(found.group(2)):
            return {"shape": shape, "name": found.group(1), "version": found.group(2)}
    return None


def newer(version, *others):
    """True when version reads as a version and is above each of others that does. None and junk do not count."""
    key = newest.version_key(version)
    return key is not None and all(newest.version_key(other) is None or key > newest.version_key(other)
                                   for other in others)


def is_older(start, installed_at):
    """True when a chat started before the install, or when its start is unknown."""
    return start is None or start < installed_at


def notice_due(version, seen, announced, starts, installed_at):
    """The number of chats that run an older version when this version is due a notice, else 0.

    A chat with no known start counts as older."""
    if not newer(version, seen, announced):
        return 0
    return sum(1 for start in starts if is_older(start, installed_at))


def older_sessions(chats, installed_at):
    """The sessions of the live chats that still run an older version, by the same rule as notice_due."""
    return {chat["session"] for chat, _row, start in chats if is_older(start, installed_at)}


# the edge

def claude_path():
    found = shutil.which("claude")
    return os.path.realpath(found) if found else None


def read_state():
    data = files.read_json(files.state_path(STATE), {})
    return data if isinstance(data, dict) else {}


def record_seen(version):
    """Save version as seen. A restart round saves the new one after its own upgrade, so returning chats raise nothing.

    When the round left or held a chat, it saves the old version again at its end, so check() tells the user.
    Never raises, since a restart must go on."""
    try:
        with files.locked(LOCK, wait=5):
            files.write_json(files.state_path(STATE), dict(read_state(), seen=version))
    except OSError:  # a lock that stayed taken too, as TimeoutError is an OSError
        pass


def text(file_name, **values):
    with open(os.path.join(HERE, "text", file_name), encoding="utf-8") as handle:
        return " ".join(handle.read().split()).format(**values)


def counted(stem, count, **values):
    """The _one or _many text of stem, so one chat reads "one running chat" and more read "3 running chats"."""
    return text(f"{stem}_{'one' if count == 1 else 'many'}.md", count=count, **values)


def started_at(row, record):
    """When a chat's process started, in epoch seconds. The row's startedAt (ms) wins, else the record's start."""
    value = (row or {}).get("startedAt")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        return value / 1000
    from hub import sessions
    return sessions.start_epoch((record or {}).get("start"))


def live_chats():
    """[(chat, row, start)] of every live interactive chat, or None when no chat set could be read.

    An empty listing counts as read. When the listing fails, the live session records stand in for its
    rows, and finding no live record counts as unread."""
    from hub import sessions
    rows = sessions.listing()
    listed = rows is not None
    if not listed:
        rows = [{"sessionId": data["session"], "pid": data.get("pid"), "name": data.get("title"),
                 "kind": "interactive"} for data in sessions.records() if sessions.is_alive(data)]
    found = []
    for row in rows:
        if not isinstance(row, dict) or row.get("kind", "interactive") != "interactive":
            continue
        chat = sessions.live_chat(row)
        if chat:
            found.append((chat, row, started_at(row, sessions.record(chat["session"]))))
    return found if found or listed else None


def installed_copy_found():
    """True when an installed hub copy is beside this one, the check due_restart.now_cases makes before it moves a
    chat. A --plugin-dir checkout has none, so there the due check moves no chat."""
    copy = newest.installed_copy()
    return bool(copy) and newest.manifest_version(copy) is not None


def notices(moving, coordinators, everyone, older, version, count):
    """(body, line, receivers) for a release.

    While the check moves the topic chats (moving, which needs both switches and an installed hub copy) and a
    coordinator runs, the body says hub restarts them. A coordinator then gets the self line only when it is older
    itself. Otherwise nothing moves the chats after an update, so the coordinator, or every live chat when none
    runs, gets the line that tells the user to say "restart all chats"."""
    if moving and coordinators:
        return (counted("release_note_body_coordinator", count, version=version),
                text("release_notice_coordinator_self.md", version=version), coordinators & older)
    return (counted("release_note_body", count, version=version), counted("release_notice", count, version=version),
            coordinators or everyone)


def announce(flags, version, count, chats, at, older):
    """A note for the user while mail runs, kept as read by the watch, and the notices for the chats.

    While restart.after_update and coordinator.upkeep run, an installed hub copy is found and a coordinator runs, the
    check moves the topic chats. So only the coordinator can get a line, release_notice_coordinator_self, and only
    when it is among the older chats. The note and the notification carry release_note_body_coordinator. Otherwise
    the line is release_notice, which asks the user to say "restart all chats". It goes to the coordinator alone
    while one runs, else to every live chat. A coordinator's line carries the at_stop mark while mail's at_stop
    runs. The desktop notification goes out even when the note or a notice fails. A chat whose notice cannot be
    written does not keep the others from theirs, and the first failure is raised at the end."""
    from hub import chat_notices, mail
    from hub.adapters import terminal
    title = text("release_note_title.md", version=version)
    body = counted("release_note_body", count, version=version)
    try:
        rows = [row for _chat, row, _start in chats]
        coordinators = mail.coordinator_sessions(flags, rows)
        everyone = {chat["session"] for chat, _row, _start in chats}
        moving = flags.runs(AFTER_UPDATE) and flags.runs(UPKEEP) and installed_copy_found()
        body, line, receivers = notices(moving, coordinators, everyone, older, version, count)
        if flags.runs("mail"):
            mail.create(dict(mail.new_note(SENDER, True, mail.USER, title, body, at), read_at=at, read_by=SENDER))
        mark = chat_notices.AT_STOP if coordinators and flags.runs("mail.at_stop") else None
        failures = [failure for failure in (left_or_failure(session, line, mark) for session in sorted(receivers))
                    if failure]
        if failures:
            raise failures[0]
    finally:
        terminal.notify(title, body)


def left_or_failure(session, line, mark=None):
    """Leave line for the chat, with mark when given. Returns None, or the OSError that kept it from being written."""
    from hub import chat_notices
    try:
        chat_notices.leave(session, line, mark=mark)
    except OSError as failure:
        return failure
    return None


def check(flags, hook_input):
    """The lines for the calling chat: its own notice when this hook announced a release, else none."""
    from hub import chat_notices, mail
    program = claude_path()
    install = install_of(program)
    if not install or read_state().get("seen") == install["version"]:
        return []
    version = install["version"]
    try:
        with files.locked(LOCK, wait=0):
            state = read_state()
            if state.get("seen") == version:
                return []
            if not state.get("seen"):
                files.write_json(files.state_path(STATE), dict(state, seen=version))
                return []
            chats = live_chats()
            if chats is None:
                return []
            installed_at = os.stat(program).st_ctime
            count = notice_due(version, state.get("seen"), state.get("announced"),
                               [start for _chat, _row, start in chats], installed_at)
            if count:
                state["announced"] = version
            # Saved before the note goes out, so a step that fails after the note is made cannot make a second note.
            files.write_json(files.state_path(STATE), dict(state, seen=version))
            if count:
                announce(flags, version, count, chats, mail.now(), older_sessions(chats, installed_at))
    except TimeoutError:
        return []
    if not count:
        return []
    own = chat_notices.take(hook_input.get("session_id"))
    return [own] if own else []


def doctor_lines():
    """[(level, text)]: the version on disk, or why the watch stays off."""
    program = claude_path()
    if program is None:
        return [("note", text("release_doctor_off.md", why="claude is not on PATH"))]
    install = install_of(program)
    if install is None:
        return [("note", text("release_doctor_off.md", why=f"{program} is not a Homebrew or native install"))]
    seen = read_state().get("seen")
    found = [("note", text("release_doctor.md" if seen else "release_doctor_first.md", version=install["version"],
                           shape=install["shape"], name=install["name"], seen=seen))]
    from hub import keys
    try:
        key_value = keys.users_value("env.CLAUDE_CODE_PACKAGE_MANAGER_AUTO_UPDATE")
    except ValueError:
        key_value = None
    if install["shape"] != "native" and key_value != "1":
        found.append(("note", text("release_doctor_no_key.md")))
    return found


def main(args):
    if args[:1] != ["status"]:
        print("usage: release_watch.py status", file=sys.stderr)
        return 2
    program = claude_path()
    install = install_of(program)
    print(f"{install['shape']} {install['name']} {install['version']}" if install else
          f"none {program or 'claude is not on PATH'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

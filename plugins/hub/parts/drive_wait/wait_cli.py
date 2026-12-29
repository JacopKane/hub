"""Waits for a drive, run by a chat as `wait`. None of it is a terminal command.

    wait drive '<drive name>' '<what to continue>' --row '<row>' [--session <id>]
    wait done <id>
    wait list
    wait remove <id>

drive saves the wait first, then puts the calling chat's row in later, waiting for the drive (board task later), so the
row raises no alarm while the drive is away. If the save fails, the board is never touched and the row stays as it
was. If the board refuses, drive removes the wait again and prints the board's words.
The periodic check hands the work back once the drive mounts (due_drive.py). done ends a wait once its work is done,
and remove ends one from any chat, the coordinator too. list shows the open waits, and says when a drive of that name
is mounted that is not the one the wait saw. While the part is off, hub's step prints text/off.md instead (the
command's off_text).

`wait drive` finds its chat as `board task` does, by its parent processes, and --session names it instead.
"""
import argparse
import os
import subprocess
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import board, clock, drive_waits, due_work  # noqa: E402

TEXT = "parts/drive_wait/text"
BOARD_CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "chat_board", "board_cli.py")
NO_CHAT = ("wait drive could not find its chat, because none of its parent processes is a chat hub knows. "
           "Run it from a chat, or name the chat with --session.")


def text(name, **values):
    return due_work.text_at(f"{TEXT}/{name}.md", **values)


def put_row_in_later(wait):
    """The wait's row as later, waiting for the drive, so it leaves the band and never falls due while it waits.
    Returns the board's exit code and its own words."""
    board_run = subprocess.run([sys.executable, BOARD_CLI, "task", "later", wait["row"], "--waits-for",
                                f'drive "{wait["volume"]}"', "--session", wait["session"]],
                               capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    return board_run.returncode, (board_run.stderr or board_run.stdout).strip()


def drive(arguments, now):
    session = arguments.session or board.own_session()
    if not session:
        return NO_CHAT, 1
    wait = drive_waits.new_wait(session, arguments.volume, arguments.work, arguments.row, drive_waits.mounted(), now)
    drive_waits.save(wait)
    code, board_words = put_row_in_later(wait)
    if code != 0:
        drive_waits.remove(wait["id"])
        return board_words, code
    mounted_now = wait.get("volume_id") and wait.get("appeared") is not None
    return text("wait_saved_mounted" if mounted_now else "wait_saved", id=wait["id"], row=wait["row"],
                volume=wait["volume"], work=wait["work"]), 0


def ended(arguments, verb):
    wait = drive_waits.remove(arguments.id)
    if wait is None:
        return text("unknown_id", verb=verb, id=arguments.id), 1
    if verb == "done":
        return text("wait_done", id=wait["id"]), 0
    return text("wait_removed", chat=board.chat_name(wait["session"]), id=wait["id"], volume=wait["volume"],
                work=wait["work"]), 0


def listed():
    open_waits = drive_waits.waits()
    if not open_waits:
        return text("list_empty"), 0
    volumes = drive_waits.mounted()

    def row(wait):
        line = text("list_row", id=wait["id"], chat=board.chat_name(wait["session"]),
                    since=clock.hour_minute(wait.get("since", 0)), volume=wait["volume"], work=wait["work"])
        return line + (" " + text("other_drive", volume=wait["volume"]) if drive_waits.other_drive(wait, volumes)
                       else "")
    return "\n".join(map(row, open_waits)), 0


def parser():
    top = argparse.ArgumentParser(prog="wait")
    verbs = top.add_subparsers(dest="verb", required=True)
    command = verbs.add_parser("drive")
    command.add_argument("volume")
    command.add_argument("work")
    command.add_argument("--row", required=True)
    command.add_argument("--session")
    for verb in ("done", "remove"):
        verbs.add_parser(verb).add_argument("id")
    verbs.add_parser("list")
    return top


def main(argv):
    arguments = parser().parse_args(argv)
    now = clock.epoch()
    if arguments.verb == "drive":
        output, code = drive(arguments, now)
    elif arguments.verb in ("done", "remove"):
        output, code = ended(arguments, arguments.verb)
    else:
        output, code = listed()
    print(output)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

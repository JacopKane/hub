"""The `zone` command: may a chat write this file, or must it ask the user first?

    zone <path> --for sync

The first line is the bare word `ok` or `ask`, and the text for the chat
follows it. The chat's own memory folder comes from its transcript, which
Claude Code's session variable or the chat's process names. It writes nothing.
"""
import argparse
import glob
import os
import re
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import board, links, zone  # noqa: E402

SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
ZONES = ("sync",)


def own_session():
    """The session of the chat that runs the step: Claude Code's variable in a tool call, else its parent process."""
    found = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    return found if SESSION_ID.fullmatch(found) else board.own_session()


def memory_folder(projects, session):
    """The memory folder next to the chat's transcript, or None when there is not exactly one transcript."""
    if not session:
        return None
    transcripts = glob.glob(os.path.join(glob.escape(projects), "*", glob.escape(session) + ".jsonl"))
    return os.path.join(os.path.dirname(transcripts[0]), "memory") if len(transcripts) == 1 else None


def main(argv):
    parser = argparse.ArgumentParser(prog="zone", description="Say whether a file may be written, or ask first.")
    parser.add_argument("path")
    parser.add_argument("--for", dest="zone", choices=ZONES, required=True)
    args = parser.parse_args(argv)
    path = os.path.abspath(os.path.expanduser(args.path))
    projects = os.path.join(links.claude_dir(), "projects")
    word, said = zone.answer(path, args.zone, memory_folder(projects, own_session()), projects)
    print(f"{word}\n{said}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

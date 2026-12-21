"""The sweep's reply watch, run as `sweep job`, `sweep record`, `sweep status [--json]` and `sweep format`.

job prints how to propose a watch job, then its work for the topics the user named. That is how the coordinator
learns to propose one, so its start text needs no line for it. record reads one record of a watch run as JSON on stdin, at most 64 KB, and keeps it when the run is live. A
refusal is one line on stderr and exit 1, and keeps nothing. status shows each watch job, its folders and its
runs that ended with no record. format prints the record's format for the job's chat.

The core step runs this only while the sweep part is on for the folder it runs in. The record step also needs
sweep.replies in the user's own settings, since its note goes to the user.
"""
import argparse
import json
import os
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from hub import apply, replies, replies_state, sessions  # noqa: E402


def user_flags():
    return apply.ensure_fresh()["tools"]["claude_code"]["flags"]


def read_record():
    """The record's bytes from stdin, or Refused when it is larger than a record may be, before any of it is parsed."""
    raw = sys.stdin.buffer.read(replies.RECORD_BYTES + 1)
    if len(raw) > replies.RECORD_BYTES:
        raise replies_state.Refused(replies.say(
            "record_refused", why=replies.table_row("record_refused_why", "too_large",
                                                    kb=replies.RECORD_BYTES // 1024)))
    return raw


def record():
    print(replies_state.take_record(read_record(), user_flags(), sessions.listing() or []))


def status(as_json):
    view = replies_state.status()
    print(json.dumps(view) if as_json else replies_state.status_text(view))


def main(argv):
    parser = argparse.ArgumentParser(prog="sweep")
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("record", help="keep one record of a live watch run, read as JSON on stdin")
    shown = steps.add_parser("status", help="each watch job, its folders and its last good record")
    shown.add_argument("--json", action="store_true")
    steps.add_parser("format", help="print the record's format")
    job = steps.add_parser("job", help="print how to propose a watch job and its work for the topics the user named")
    job.add_argument("topics", nargs="+")
    args = parser.parse_args(argv)
    try:
        if args.step == "record":
            record()
        elif args.step == "status":
            status(args.json)
        elif args.step == "job":
            print(replies.say("job_propose") + "\n\n" + replies.say("job_work", topics=" ".join(args.topics)))
        else:
            print(replies.say("format"))
    except replies_state.Refused as problem:
        print(str(problem), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

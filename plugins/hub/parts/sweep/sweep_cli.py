"""The sweep's reply watch, run as `sweep job`, `sweep record`, `sweep status [--json]`, `sweep format`,
`sweep learn` and `sweep learned [--json]`.

job prints how to propose a watch job, then its work for the topics the user named. That is how the coordinator
learns to propose one, so its start text needs no line for it. job --browser --profile <name> prints the same for
the date watch, which reads the owner's messages in that Chrome profile, and keeps that it was asked for, so the
coordinator's start line that proposes it stays away. --receipts-off "<sources>" adds the sentence that the owner
turned read receipts off in those sources, for the browser job only. record reads one record of a watch run as JSON on stdin, at most 64 KB, and keeps it when the run is live. A
refusal is one line on stderr and exit 1, and keeps nothing. status shows each watch job, its folders and its
runs that ended with no record. format prints the record's format for the job's chat, with the browser and date
rules and each folder's marker when that chat runs a date watch. made reads a thread and an event id as JSON on
stdin and says whether the date watch of this chat added that event from that thread, so the watch moves or deletes
only its own events, or reads a "Leave now" event's id and its trip's event id and says whether the watch made that
event for that trip. It changes nothing. start-point '<stop>' keeps the stop that leave times start from,
leave-reminders <minutes>... the minutes before a "Leave now" event at which it rings, and sound <route> yes|no the
owner's answer whether the phone rang by that route. learn prints, for the chat that runs a date watch, the rules
for facts about the owner, a digest of each browser profile in use since its last run, with sites and titles only,
and the folder line the record carries for each profile. learned prints what hub learned about the owner, newest first,
with each source on its own line and its facts under it. --json lists the facts newest first with their fields,
never their orders.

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

from hub import apply, board, clock, files, learned, mail, replies, replies_state, sessions  # noqa: E402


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


def own_session():
    return os.environ.get("CLAUDE_CODE_SESSION_ID") or board.own_session()


def browser_work(profile, receipts_off):
    """The date watch's work, and the owner's read receipts answer after it when the coordinator gave one."""
    receipts = [replies.say("job_work_receipts_off", sources=receipts_off)] if receipts_off else []
    return " ".join([replies.say("job_work_browser", profile=profile), *receipts])


def job(topics, browser, profile, receipts_off):
    if not browser:
        return replies.say("job_propose") + "\n\n" + replies.say("job_work", topics=" ".join(topics))
    replies_state.mark_asked()
    return replies.say("job_propose_browser") + "\n\n" + browser_work(profile, receipts_off)


def status(as_json):
    view = replies_state.status()
    print(json.dumps(view) if as_json else replies_state.status_text(view))


SHOWN_FIELDS = ("key", "source", "kind", "brand", "text", "sites", "seen", *learned.KEPT_IF_GIVEN)


def learned_view(as_json):
    """The learned facts, newest first, grouped under their source. A source comes in the order of its newest fact."""
    facts = learned.load_order(learned.aged(learned.peek(), mail.date_of(clock.epoch()))["facts"])
    if as_json:
        return json.dumps([{name: fact[name] for name in SHOWN_FIELDS if name in fact} for fact in facts],
                          ensure_ascii=False)
    if not facts:
        return replies.say("learned_none")
    groups = {}
    for fact in facts:
        groups.setdefault(fact["source"], []).append(
            "  " + replies.say("learned_row", text=fact["text"], kind=fact["kind"], seen=fact["seen"]))
    return "\n".join(line for source, rows in groups.items() for line in [source, *rows])


def main(argv):
    parser = argparse.ArgumentParser(prog="sweep")
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("record", help="keep one record of a live watch run, read as JSON on stdin")
    shown = steps.add_parser("status", help="each watch job, its folders and its last good record")
    shown.add_argument("--json", action="store_true")
    steps.add_parser("format", help="print the record's format")
    steps.add_parser("learn", help="print what the browser profiles in use hold since the last run, to learn from")
    learned_step = steps.add_parser("learned", help="print what hub learned about the owner, under each source")
    learned_step.add_argument("--json", action="store_true")
    steps.add_parser("made", help="say whether the watch added this event from this thread, read as JSON on stdin")
    job_step = steps.add_parser("job", help="print how to propose a watch job and its work for the topics the user "
                                            "named, or with --browser the date watch's")
    job_step.add_argument("topics", nargs="*")
    job_step.add_argument("--browser", action="store_true", help="the date watch, which reads through Chrome")
    job_step.add_argument("--profile", help="the Chrome profile the owner uses, for --browser")
    job_step.add_argument("--receipts-off", help="the sources where the owner turned read receipts off, for --browser")
    start_step = steps.add_parser("start-point", help="keep the stop that leave times start from")
    start_step.add_argument("stop")
    reminders_step = steps.add_parser("leave-reminders", help="keep the minutes before a Leave now event that ring")
    reminders_step.add_argument("minutes", nargs="+", type=int)
    sound_step = steps.add_parser("sound", help="keep the owner's answer whether the phone rang by this route")
    sound_step.add_argument("route", choices=[replies.LEAVE_EVENT])
    sound_step.add_argument("answer", choices=["yes", "no"])
    args = parser.parse_args(argv)
    if args.step == "start-point":
        args.stop = files.one_line(args.stop).strip()
        if not args.stop or len(args.stop) > replies.RAW_NAME_LIMIT:
            start_step.error(str(replies.Invalid("not_text", field="the stop", most=replies.RAW_NAME_LIMIT)))
    if args.step == "leave-reminders" and any(minutes < 0 for minutes in args.minutes):
        reminders_step.error("the minutes must be 0 or more")
    if args.step == "job":
        profile = files.one_line(args.profile or "").strip()
        if args.browser and (args.topics or not profile):
            job_step.error("--browser needs --profile and no topics")
        if not args.browser and (args.profile is not None or not args.topics):
            job_step.error("name the topics, or use --browser with --profile")
        receipts_off = None if args.receipts_off is None else files.one_line(args.receipts_off).strip()
        if receipts_off is not None and (not args.browser or not receipts_off):
            job_step.error("--receipts-off needs --browser and the names of the sources")
        args.profile, args.receipts_off = profile, receipts_off
    try:
        if args.step == "record":
            record()
        elif args.step == "status":
            status(args.json)
        elif args.step == "job":
            print(job(args.topics, args.browser, args.profile, args.receipts_off))
        elif args.step == "made":
            print(replies_state.made_answer(sys.stdin.buffer.read(replies.RECORD_BYTES + 1), own_session()))
        elif args.step == "start-point":
            print(replies_state.keep_start_point(args.stop))
        elif args.step == "leave-reminders":
            print(replies_state.keep_reminders(args.minutes))
        elif args.step == "sound":
            replies_state.keep_sound_answer(args.route, args.answer)
        elif args.step == "learn":
            print(replies_state.learn_text(own_session(), user_flags()))
        elif args.step == "learned":
            print(learned_view(args.json))
        else:
            print(replies_state.format_text(own_session(), user_flags()))
    except replies_state.Refused as problem:
        print(str(problem), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

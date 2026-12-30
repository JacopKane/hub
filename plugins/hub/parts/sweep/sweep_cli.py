"""The sweep's reply watch, run as `sweep job`, `sweep record`, `sweep status [--json]`, `sweep format`,
`sweep learn`, `sweep learned [--json]`, `sweep forget <key>|--site <site>|--source <name>` and
`sweep sources [off|on <name>]`.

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
never their orders. forget drops the facts that match, and hub learns nothing from their sites, or from the site
given, for 90 days. sources prints each source and kind with what the last run of a date watch read, and off or on
turns one off or on again through hub's own settings step.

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
from hub.sources import found as found_sources  # noqa: E402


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


def forget(key, site, source):
    """Drops the facts that match. Each dropped fact's sites, and the site given, stay forgotten for 90 days, so
    hub learns nothing from them even when no fact matched."""
    today = mail.date_of(clock.epoch())
    entry_ids = [entry["id"] for entry in found_sources.entries()]
    with replies_state.changing():
        data = learned.load()
        kept, count = learned.forget(data, key=key, site=site, source=source, entry_ids=entry_ids)
        sites = [site] * (site is not None) + [
            known for fact in data["facts"] if fact not in kept["facts"] for known in fact.get("sites", [])]
        if count:
            learned.save(kept)
        if sites:
            forgotten = learned.load_forgotten()
            for known in sites:
                forgotten = learned.forget_site(forgotten, known, today)
            learned.save_forgotten(forgotten)
    return replies.say("forget_done", count=count) if count else replies.say("forget_none")


def last_folders(events, state):
    """{learn folder: its row of the last record} from every date watch's job, the first job that watches it."""
    rows = {}
    for event in replies_state.date_watches(events):
        job = state["jobs"].get(event["id"], {})
        by_label = {found["label"]: found for found in job.get("folders", [])}
        for place, folder, label in job.get("watched", []):
            if place == replies.LEARN_PLACE and label in by_label:
                rows.setdefault(folder, by_label[label])
    return rows


def source_state(source, kind, off, last):
    if found_sources.is_off(off, source["name"], source["entry"]) or f"{source['name']}/{kind}" in off:
        return replies.table_row("sources_row", "off")
    if kind in off:
        return replies.table_row("sources_row", "kind_off", kind=kind)
    if last is None:
        return replies.table_row("sources_row", "new")
    if last["reason"]:
        return replies.table_row("sources_row", "not_read", reason=last["reason"])
    return replies.table_row("sources_row", "read")


def sources_view():
    """One row per found source and kind it gives: off, new, or what the last run of a date watch read."""
    every = found_sources.found(clock.epoch())
    if not every:
        return replies.say("sources_none")
    off = replies_state.off_list(user_flags())
    last = last_folders(replies_state.schedule_now()[0], replies_state.peek() or replies_state.new_state())
    return "\n".join(
        replies.table_row("sources_row", "row", source=source["name"], kind=kind,
                          state=source_state(source, kind, off, last.get(source["name"])))
        for source in every for kind in found_sources.read_kinds(source))


def switch_source(turn, name):
    """Turns a source or a kind off or on again, through hub's own settings step."""
    from hub import changes, resolve  # noqa: E402

    flags = resolve.in_memory(os.getcwd())["claude_code"]["flags"]
    old = [item for item in flags.get(replies_state.SOURCES_OFF, {}).get("set") or [] if isinstance(item, str)]
    if turn == "off" and name not in old and name not in found_sources.valid_names(found_sources.found(clock.epoch())):
        print(f"hub found no source or kind named {name}. Run sweep sources to see the names.", file=sys.stderr)
        return 2
    new = old + [name] * (name not in old) if turn == "off" else [item for item in old if item != name]
    try:
        if new != old:
            changes.set_flag(replies_state.SOURCES_OFF, new, by="model" if files.in_tool_call() else "user")
    except changes.ChangeError as error:
        print(str(error), file=sys.stderr)
        return 2
    print(replies.table_row("source_off_done", turn, source=name))
    return 0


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
    forget_step = steps.add_parser("forget", help="drop facts hub learned, by key, site or source")
    forget_what = forget_step.add_mutually_exclusive_group(required=True)
    forget_what.add_argument("key", nargs="?")
    forget_what.add_argument("--site")
    forget_what.add_argument("--source")
    sources_step = steps.add_parser("sources", help="each source hub learns from and its state, or turn one off or on")
    sources_step.add_argument("turn", nargs="?", choices=("off", "on"))
    sources_step.add_argument("name", nargs="?")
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
    if args.step == "sources":
        args.name = files.one_line(args.name or "").strip()
        if bool(args.turn) != bool(args.name):
            sources_step.error("name a source or kind after off or on")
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
        elif args.step == "forget":
            print(forget(args.key, args.site, args.source))
        elif args.step == "sources":
            if args.turn:
                return switch_source(args.turn, args.name)
            print(sources_view())
        else:
            print(replies_state.format_text(own_session(), user_flags()))
    except replies_state.Refused as problem:
        print(str(problem), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""hub's internal step, which the switch skill and the mod run. lib/hub_switch.py only starts this.

    hub show [--all] [--tool claude_code]            the screen as text, or the old table with --json
    hub screen --json [--all] [--tool ...] [--band]  the screen model every door draws
    hub on|off <flag>       hub set <flag> <value>...          hub pin <flag>
    hub undo [id]           hub no <part>                      hub history [--json]
    hub apply               hub doctor [--json]                hub update
    hub offers              hub take <part>                    hub uninstall
    hub setup --answer FILE | --reply JSON
    hub profile [scan | set <path> <value>]
    hub tuner decide --answer FILE|-                 hub tuner ask
    hub tuner give-back --since TIME
    hub alarm act <id> <action> | later <id> | dismiss <id> | clear <id> | notified <id> | coordinator-check
    hub alarms                                       every open alarm, one line each

The change verbs take --scope user|project|local, or --project and --local,
and --json. A value typed here is set by the user, so it is pinned. Inside a
tool call it is set by the model, and it is never a pin. Turning on a beta
flag prints a one-line note that it is untested. A part
adds its own commands in its part.json, under `commands`, so a new part needs
no change here.
"""
import argparse
import json
import os
import subprocess
import sys

from . import alarms, apply, build, changes, doctor, files, history, links, resolve, screen, settings, slots, textview, tree as tree_module
from . import private_chats, profile, setup, tuner, uninstall

# The commands the mod counts as reads (READ_VERBS in mod/register.tsx). A private chat runs them, and a test keeps
# the two lists the same.
READ_VERBS = frozenset({"show", "screen", "doctor", "offers", "board", "tasks", "alarms", "-h", "--help"})
PRIVATE_CHAT_REFUSAL = os.path.join(files.PARTS_DIR, "core", "text", "private_chat_refusal.md")
PRIVATE_CHAT_REFUSAL_FALLBACK = "Not stored, because this chat is private."


def add_scope(command):
    command.add_argument("--scope", choices=settings.SCOPES, default="user")
    command.add_argument("--project", dest="scope", action="store_const", const="project",
                         help="the same as --scope project")
    command.add_argument("--local", dest="scope", action="store_const", const="local",
                         help="the same as --scope local")


def add_view(command):
    command.add_argument("--all", action="store_true", help="also list hidden flags, with the reason")
    command.add_argument("--json", action="store_true", help="print JSON")
    command.add_argument("--tool", choices=tree_module.TOOLS, default="claude_code")


def part_commands():
    """{name: (part, spec)} from every part.json, or {} when the tree has a problem (show reports it)."""
    try:
        tree = tree_module.load(files.PARTS_DIR)
    except tree_module.TreeError:
        return {}
    return {name: (part, spec) for part in tree.parts for name, spec in part.data.get("commands", {}).items()}


def parser(extra):
    top = argparse.ArgumentParser(prog="hub", description="Switch hub's parts on and off.")
    commands = top.add_subparsers(dest="command", required=True, metavar="command")
    add_view(commands.add_parser("show", help="the screen as text: changes, parts and their flags"))
    command = commands.add_parser("screen", help="the screen model as JSON, for the band and the pane")
    add_view(command)
    command.add_argument("--band", action="store_true",
                         help="the mod's read for the band: it notes the line the band shows, so no chat repeats it")
    for name in ("on", "off"):
        command = commands.add_parser(name, help=f"switch a flag {name}")
        command.add_argument("flag")
        if name == "off":
            command.add_argument("--because-of-bug", metavar="WHAT_WENT_WRONG", default="",
                                 help="the bug that made the user switch it off, so hub reminds them after an update")
        add_scope(command)
        command.add_argument("--json", action="store_true")
    command = commands.add_parser("set", help="set a flag to a value, or a list flag to its values")
    command.add_argument("flag")
    command.add_argument("values", nargs="+")
    add_scope(command)
    command.add_argument("--json", action="store_true")
    command = commands.add_parser("pin", help="keep a flag's value, so setup and the tuner leave it")
    command.add_argument("flag")
    add_scope(command)
    command.add_argument("--json", action="store_true")
    command = commands.add_parser("no", help="say no to an offered part; it stays off")
    command.add_argument("part")
    command.add_argument("--json", action="store_true")
    command = commands.add_parser("undo", help="take back the last change, or the change with this id, pinned")
    command.add_argument("id", nargs="?")
    command.add_argument("--json", action="store_true")
    command = commands.add_parser("history", help=f"list the last {history.RECENT} changes, newest first, with the ids undo takes")
    command.add_argument("--json", action="store_true")
    commands.add_parser("apply", help="check the parts and write the resolved state")
    command = commands.add_parser("doctor", help="check the setup and name what needs you")
    command.add_argument("--json", action="store_true")
    commands.add_parser("update", help="update the hub plugin in Claude Code, then apply")
    command = commands.add_parser("mod-command", help="note which name the mod's slash command got (the mod runs it)")
    command.add_argument("--json", action="store_true", required=True, help="read the record as JSON on stdin")
    commands.add_parser("offers", help="list your agents that hold a hub agent of the same name")
    command = commands.add_parser("take", help="hold your agent of the same name and use hub's")
    command.add_argument("part")
    commands.add_parser("uninstall", help="remove hub's links, copies and state, and keep your files")
    command = commands.add_parser("setup", help="turn the setup agent's answer into questions and apply the replies")
    step = command.add_mutually_exclusive_group()
    step.add_argument("--answer", metavar="FILE", help="the setup agent's JSON answer")
    step.add_argument("--reply", metavar="JSON", help='the answers, such as {"use": "work"}')
    command = commands.add_parser("profile", help="print the situation profile, scan this machine into it, or set a fact")
    command.add_argument("words", nargs="*", metavar="scan | set <path> <value>")
    command = commands.add_parser("tuner", help="apply the changes the tuner's model picked, print the model "
                                  "request for the mod (ask), or hand the mod's list to the next chat (give-back)")
    command.add_argument("step", choices=["decide", "ask", "give-back"])
    command.add_argument("--answer", metavar="FILE", help='{"pick": [flag ids]}, or - for stdin')
    command.add_argument("--since", metavar="TIME", help="give-back: the time of the list the mod tried")
    command = commands.add_parser("alarm", help="press an alarm's button, put a blocked alarm off for "
                                  f"{alarms.LATER_HOURS} hours, dismiss or clear one")
    command.add_argument("step", choices=["act", "open", "later", "dismiss", "clear", "notified",
                                          "coordinator-check"])
    command.add_argument("id", nargs="?")
    command.add_argument("action", nargs="?", help="act: the action, one of the alarm's buttons")
    commands.add_parser("alarms", help="list every open alarm, worst first")
    for name, (part, spec) in sorted(extra.items()):
        command = commands.add_parser(name, help=f"{spec['does']} (from {part.id})")
        command.add_argument("words", nargs=argparse.REMAINDER)
    return top


def shown(data, tool, everything):
    flags = {}
    for flag_id, record in data["tools"][tool]["flags"].items():
        if not everything and not record["relevant"]:
            continue
        flags[flag_id] = {"value": record["set"], "effective": record["value"], "runs": record["runs"],
                          "by": record["by"], "scope": record["scope"],
                          "relevant": record["relevant"], "hidden_because": record["hidden_because"]}
    from . import slots
    return {"tool": tool, "flags": flags, "start_text": slots.start_text(slots.read(tool)),
            "cost": apply.cost(tool)}


def print_lines(lines):
    for line in lines:
        print(line)


def print_json(data):
    print(json.dumps(data, indent=2, ensure_ascii=False))


def value_for(node, values):
    if node.type == "list":
        return values
    if len(values) != 1:
        raise changes.ChangeError(f"{node.id} takes one value")
    return values[0]


def changed(args, line, notes, flag_id):
    row = screen.row_for(flag_id, os.getcwd())
    if args.json:
        print_json({"change": line, "row": row, "notes": notes})
    else:
        print_lines(notes)
        print(textview.row_line(dict(row, depth=0, name=row["id"])))
        print(textview.UNDO_LINE)


def is_read(name, words):
    """Whether the mod counts the command as a read. `board task` writes a chat's task list and `board page` the
    pages row, so each is a change."""
    return name in READ_VERBS and not (name == "board" and ("task" in words or words[:1] == ["page"]))


def private_chat_refusal():
    try:
        with open(PRIVATE_CHAT_REFUSAL, encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return PRIVATE_CHAT_REFUSAL_FALLBACK


def off_line(part, spec, flags):
    """What a command says when its part does not run. If the part is on but a flag it needs is off, it prints the
    command's needs_text, which names that flag. Otherwise it prints the command's off_text, which says how to turn
    the part on from the coordinator chat or in a project file, or a general line when there is none."""
    needs_off = resolve.is_on(part, flags[part.id]["value"]) and any(
        not flags[need]["runs"] for need in part.needs)
    text = (needs_off and spec.get("needs_text")) or spec.get("off_text")
    if text:
        with open(os.path.join(files.PARTS_DIR, part.id, text), encoding="utf-8") as handle:
            return files.fill_step(handle.read().strip())
    return f"{part.id} is off, so its command does not run. Switch it on by saying \"turn on {part.id}\"."


def run_part_command(name, part, spec, words):
    """Run a part's own command when the part is on. Checking that reads the flags and sets nothing up.
    In a private chat only reads and commands of parts that run there go on, so nothing is stored."""
    if uninstall.is_out():
        raise uninstall.Uninstalled(uninstall.OUT)
    flags = resolve.in_memory(os.getcwd())["claude_code"]["flags"]
    if not flags[part.id]["runs"]:
        raise changes.ChangeError(off_line(part, spec, flags))
    if part.data.get("in_private_chat") != tree_module.IN_PRIVATE_CHAT and not is_read(name, words) \
            and private_chats.in_calling_chat():
        raise changes.ChangeError(private_chat_refusal())
    script = os.path.join(files.PARTS_DIR, part.id, spec["script"])
    program = [sys.executable, "-I", script] if script.endswith(".py") else [script]
    return subprocess.run([*program, *words]).returncode


def board_failed_checks(flags):
    """The failed setup checks, as the band's problems zone counts them, or 0 while that zone is off."""
    from . import board

    return board.failed_checks() if flags.get("status_band.problems", {}).get("runs") else 0


def alarm_command(args):
    """One alarm step, as a button the mod draws runs it. A refusal or a held lock is one line and exit 1."""
    try:
        if args.step == "coordinator-check":
            from . import replies_state

            flags = resolve.in_memory(os.getcwd())["claude_code"]["flags"]
            raised = alarms.coordinator_check(flags)
            if raised:
                print(raised)
            if not replies_state.late_check(flags):
                print(f"hub: the schedule stayed locked for {replies_state.LATE_LOCK_WAIT} s, so the check for a late "
                      "watch waits for the next check", file=sys.stderr)
            return 0
        if not args.id:
            raise alarms.Refused(f"alarm {args.step} needs the alarm's id")
        alarm_id = alarms.resolve_id(args.id)
        if args.step == "open":
            return alarms.opened(alarm_id)
        if args.step == "act":
            if not args.action:
                raise alarms.Refused("alarm act needs the action, such as alarm act <id> retry")
            return alarms.act(alarm_id, args.action)
        done = {"later": alarms.later, "dismiss": alarms.dismiss, "clear": alarms.clear_alarm,
                "notified": alarms.mark_notified}[args.step](alarm_id)
    except alarms.Refused as error:
        print(f"hub: Refused: {error}", file=sys.stderr)
        return 1
    except TimeoutError:
        print(f"hub: the alarm store stayed locked for {alarms.LOCK_WAIT} s, so nothing changed. Try again",
              file=sys.stderr)
        return 1
    if not done:
        print(f"hub: no open alarm named {args.id}", file=sys.stderr)
        return 1
    return 0


def update():
    plugin = uninstall.plugin_ids()[0]
    try:
        done = subprocess.run(["claude", "plugin", "update", plugin], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise changes.ChangeError(f"claude plugin update {plugin} did not run ({error})") from None
    if done.returncode != 0:
        raise changes.ChangeError(f"claude plugin update {plugin} failed: {done.stderr.strip() or done.stdout.strip()}")
    with files.locked():
        lines = apply.run()
    news = [entry for entry in screen.model(os.getcwd())["strip"] if entry["kind"] in ("update", "offer")]
    lines += [f"{entry['text']}. {', or '.join(textview.command(button) for button in entry['buttons'])}"
              for entry in news]
    return lines or ["hub is up to date."]


def profile_command(words):
    if not words:
        print_json(profile.read())
    elif words == ["scan"]:
        from . import scan
        with files.locked():
            profile.write(profile.from_scan(scan.run(os.getcwd())))
            apply.run()
        print_json(profile.read())
    elif len(words) == 3 and words[0] == "set":
        try:
            value = json.loads(words[2])
        except ValueError:
            value = words[2]
        with files.locked():
            old, new = profile.set_fact(words[1], value)
            apply.run()
        print(f"{words[1]} is {json.dumps(new, ensure_ascii=False)} now, and was {json.dumps(old, ensure_ascii=False)}. "
              "It is pinned, so a scan and the tuner leave it.")
    else:
        raise profile.ProfileError("use profile, profile scan, or profile set <path> <value>")
    return 0


def read_answer(path):
    try:
        text = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
        return json.loads(text)
    except (OSError, ValueError) as error:
        raise changes.ChangeError(f"could not read the tuner answer: {error}") from None


def main(argv=None):
    extra = part_commands()
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] in extra:
        # A part command takes every word after its name, leading options too, such as hub board --json.
        args = parser(extra).parse_args(argv[:1])
        args.words = argv[1:]
    else:
        args = parser(extra).parse_args(argv)
    try:
        if args.command == "show":
            if args.json:
                print_json(shown(resolve.current(os.getcwd()), args.tool, args.all))
            else:
                sys.stdout.write(textview.render(screen.model(os.getcwd(), args.tool, args.all)))
        elif args.command == "screen":
            model = screen.model(os.getcwd(), args.tool, args.all)
            print_json(tuner.band_read(model) if args.band else model)
        elif args.command in ("on", "off", "set"):
            node = tree_module.load(files.PARTS_DIR).get(args.flag)
            if node is None:
                raise changes.ChangeError(f"no flag named {args.flag!r}")
            if args.command == "set":
                value = value_for(node, args.values)
            else:
                value = "off" if args.command == "off" else changes.on_value(node)
            notes = []
            line = changes.set_flag(args.flag, value, scope=args.scope, notes=notes, ordered=True,
                                    bug=getattr(args, "because_of_bug", ""))
            if node.stage == tree_module.BETA and resolve.is_on(node, value):
                notes.insert(0, tree_module.BETA_NOTE.format(part=node.part.id))
            changed(args, line, notes, args.flag)
        elif args.command == "pin":
            notes = []
            line = changes.pin(args.flag, scope=args.scope, notes=notes)
            changed(args, line, notes, args.flag)
        elif args.command == "no":
            offer = changes.decline_offer(args.part)
            if args.json:
                print_json({"declined": offer})
            else:
                print(f"You said no to {args.part}. It stays off. {textview.UNDO_LINE}")
        elif args.command == "undo":
            notes = []
            line = changes.undo(line_id=args.id, notes=notes)
            if args.json:
                print_json({"undid": line})
            elif line.get("action") == "take_offer":
                print(f"moved {line['held']} back to {line['source']}")
            elif line.get("action") == "decline_offer":
                print(f"the offer of {line['part']} is back")
            elif line.get("action") == "computer_blocks":
                print(f"took back the change to the computer block list, {screen.change_text(line)}")
            else:
                print(f"restored {line['flag']} to {json.dumps(line['old'], ensure_ascii=False)}")
                print_lines(notes)
        elif args.command == "history":
            listed = history.recent(history.lines())
            if args.json:
                print_json({"changes": listed})
            else:
                print_lines([history.row_text(line) for line in listed] or ["no changes yet"])
        elif args.command == "apply":
            if uninstall.is_out():
                print(uninstall.OUT)
            else:
                with files.locked():
                    print_lines(apply.run())
        elif args.command == "doctor":
            found = doctor.report(os.getcwd())
            if args.json:
                print_json(found)
            else:
                sys.stdout.write(doctor.render(found))
        elif args.command == "update":
            print_lines(update())
        elif args.command == "mod-command":
            try:
                doctor.note_command(json.loads(sys.stdin.read()), os.getcwd())
            except (AttributeError, ValueError) as error:
                print(f"hub: {error}", file=sys.stderr)
                return 1
        elif args.command == "offers":
            resolve.current(os.getcwd())
            found = links.offers()
            if not found:
                print("no offers")
            for offer in found:
                print(f"{offer['part']}: your agent {offer['path']} has the same name, so hub made no "
                      f"{offer['link']}. Say \"use hub's {offer['part']}\" to hold your file and use hub's. "
                      f"Say \"undo that\" to move it back.")
        elif args.command == "take":
            notes = []
            line = changes.take_offer(args.part, notes=notes)
            print(f"moved {line['source']} to {line['held']}")
            print_lines(notes)
        elif args.command == "uninstall":
            print_lines(uninstall.run())
        elif args.command == "setup":
            if [bool(args.answer), args.reply is not None].count(True) != 1:
                raise setup.SetupError("use setup --answer FILE or setup --reply JSON")
            if args.answer:
                print_json(setup.take_answer(args.answer, os.getcwd()))
            else:
                print_lines(setup.take_reply(args.reply, os.getcwd()))
        elif args.command == "profile":
            return profile_command(args.words)
        elif args.command == "tuner" and args.step == "ask":
            print_json(tuner.ask(os.getcwd()))
        elif args.command == "tuner" and args.step == "give-back":
            if not args.since:
                raise changes.ChangeError("tuner give-back needs --since, the time of the list the mod tried")
            print("the next chat gets the tuner's list" if tuner.give_back(args.since)
                  else "nothing to give back, because no list or a newer list waits")
        elif args.command == "tuner":
            if not args.answer:
                raise changes.ChangeError("tuner decide needs --answer FILE, or --answer - to read stdin")
            print_lines([tuner.notice_text(line) for line in tuner.decide(read_answer(args.answer), os.getcwd())]
                        or ["the tuner changed nothing"])
        elif args.command == "alarms":
            data = resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]
            print(alarms.listing(failed_checks=board_failed_checks(data)))
            return 0
        elif args.command == "alarm":
            return alarm_command(args)
        else:
            part, spec = extra[args.command]
            return run_part_command(args.command, part, spec, args.words)
    except tree_module.TreeError as error:
        for problem in error.problems:
            print(problem, file=sys.stderr)
        return 1
    except (changes.ChangeError, settings.SettingsError, links.LinkError, build.BuildError,
            uninstall.Uninstalled, setup.SetupError, profile.ProfileError) as error:
        print(f"hub: {error}", file=sys.stderr)
        return 1
    return 0

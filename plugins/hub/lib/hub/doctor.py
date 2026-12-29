"""The step's doctor: checks the setup and names what needs the user.

- A local settings file that git tracks. Such a file comes with every clone,
  so hub treats it like a project file, and it can not lower a privacy flag.
- A value in a repo's file that hub skipped. It is either a flag hub reads only
  from the user's own file, such as own repos, or one that loosens a privacy
  flag from a file git shares with every clone.
- Start text that needs more than eight slots. It names each instruction that
  did not fit.
- A user's agent with the same name as one of hub's. hub keeps the user's
  file and makes no link of its own.
- A Claude Code settings file that did not parse at the last apply, so a
  key hub writes there, such as outputStyle, stays as it is.
- A link hub could not make or remove at the last apply, such as in a
  folder it may not write to, and a damaged record of its links.
- A profile file that can not be read, so hub uses no facts from it.
- A record of what the band showed that can not be read, so hub keeps nothing new in it.
- A section marker in a shipped file that names a value its option does not take.
- ~/.claude/agents made by hub. Claude Code watches that folder only when it
  was there at the start of a session, so hub's agents show from the next one.
- A hub link whose target is gone, a program hub needs that is missing, a
  Python older than hub needs, and disableAllHooks in any Claude Code settings file.
- A Claude Code version that is not in tested-versions.json. This is a note and not a
  failed check, because most parts still work and the user can not fix it.
- A cua-driver MCP server the user added by hand in ~/.claude.json, for the user or
  one project, while a part that is on runs cua-driver through hub. The one added by
  hand runs outside hub, where no app list limits it. With no such part it is a note
  and not a failed check. Only the server's name and folder are shown, never the rest
  of the file, which holds account data.
- A /hub that Claude Code gave to something else, such as the user's own
  skill named hub. The mod then takes another name and tells the step with
  `mod-command --json`, which keeps the record in mod-command.json.

report() also names what runs, the start text it costs, each beta part
(untested, off by default) with whether it is on, as "beta" in the JSON, and
each server in the plugin's .mcp.json with the part that owns it, as "servers".
doctor --json gives the report as JSON.

part_lines adds what each running part says about itself. A handler that
has doctor(flags) returns [(level, text)], with level "note" or "warning",
and each line starts with the part's id. The log the hooks keep for the
doctor is named with its newest line. The parts that failed in the last day are
counted from errors.log, with the type of each error and never its text.
report() holds these lines, terminal_lines and version_lines as "part_lines",
and the text prints each as "level: text" after the warnings.

terminal_lines names the terminal hub sees (tmux, iTerm or plain) while a
chat part runs that reaches chats through the terminal. Mail leaves its
notices through hooks, so it alone does not name the terminal.
"""
import builtins
import contextlib
import json
import os
import re
import shutil
import subprocess

from . import apply, board, build, clock, cut_calls, due_work, files, keys, links, old_python, private_chats, profile
from . import resolve
from . import scan, settings, slots, tuner
from . import tree as tree_module
from .adapters import terminal

TESTED = os.path.join(files.PLUGIN_ROOT, "tested-versions.json")
COMMAND_RECORD = "mod-command.json"
WANTED_COMMAND = "hub"
QUIET = ("Claude Code runs no hooks, so hub's hooks, start text slots and band stay quiet, but links, the switch skill "
         "and the web page still work.")


def warnings(cwd=None):
    found = []
    path = settings.scope_path("local", cwd)
    if path is not None and settings.shared("local", path):
        found.append(f"git tracks {path}, so hub treats it like a project file and ignores any privacy "
                     f"flag it lowers. If the file is only yours, stop tracking it with "
                     f"git rm --cached {path}")
    with contextlib.suppress(settings.SettingsError):  # a broken file has its own line where it is read
        found.extend(skipped_values(cwd))
    left_out = slots.left_out("claude_code")
    if left_out:
        found.append(f"the start text in Claude Code needs more than {slots.COUNT} slots, so these "
                     f"instructions are left out: {', '.join(left_out)}. Switch off some start text "
                     f"to make room.")
    for clash in links.clashes():
        if "skipped" not in clash:
            # hub 0.20.7 wrote such a record for a folder. The next apply replaces it.
            continue
        found.append(f"your agent {clash['path']} has the name {clash['part']}, so in Claude Code hub made no "
                     f"{clash['skipped']} and your agent stays as it is.")
    for key, unread in sorted(keys.unreadable().items()):
        found.append(keys.unreadable_line(key, unread))
    found.extend(keys.record_problems())
    found.extend(links.record_problems())
    found.extend(links.not_written())
    if profile.problem():
        found.append(profile.problem())
    if tuner.band_problem():
        found.append(tuner.band_problem())
    found.extend(build.marker_problems(files.PARTS_DIR))
    made = files.read_state(links.AGENTS_FOLDER_MADE)
    if made:
        found.append(f"hub made {made.get('made', os.path.join(links.claude_dir(), 'agents'))}, so hub's "
                     f"agents show from the next new session.")
    return found


def skipped_values(cwd=None):
    """A line for each value in a repo's file that hub skipped: a flag read only from the user's own file, or a
    loosening that a file git shares with every clone may not make."""
    tree, layer_list = tree_module.load(files.PARTS_DIR), settings.layers(cwd)
    lines = (skipped_line(tree, node, scope, path, settings.entry(data, node.id), layer_list[:index])
             for index, (scope, path, data) in enumerate(layer_list) if scope != "user"
             for node in tree.nodes.values())
    return [line for line in lines if line]


def skipped_line(tree, node, scope, path, stored, below):
    """The doctor's line when hub skipped what one repo file sets for one flag, or None."""
    if stored is None:
        return None
    if node.id in resolve.USER_ONLY:
        return (f"{path} sets {node.id}, but hub reads {node.id} only from your own settings file, so it skipped "
                f"that value.")
    if node.privacy == "loosens" and settings.shared(scope, path) and loosens(tree, node, stored["value"], below):
        return (f"{path} sets {node.id}, but git shares that file with every clone, and a shared file can not loosen "
                f"a privacy flag, so hub skipped that value.")
    return None


def loosens(tree, node, value, below):
    """Whether a value would loosen a privacy flag over what the files below it set."""
    if node.type == "list":
        return bool(value)
    offers = {offer["id"] for offer in files.read_state("offers.json", {"offers": []})["offers"]}
    before = resolve.resolve(tree, below, resolve.load_profile(), offers)["claude_code"]["flags"][node.id]["set"]
    return resolve.lowers(node, value, before)


def note_command(record, folder):
    """Keep what the mod's last session start found: the name it got, and each name refused and why.

    A record with nothing refused clears the clash. "shown": true says the band drew the clash line,
    so later sessions with the same clash leave it to the doctor. The mark stays while the clash
    stays the same, and a changed clash starts without it.
    """
    if not isinstance(record, dict):
        record = {"refused": None}
    used, refused, shown = record.get("used"), record.get("refused"), record.get("shown", False)
    if not (used is None or isinstance(used, str)) or not isinstance(refused, dict) or not all(
            isinstance(name, str) and isinstance(reason, str) for name, reason in refused.items()) or not isinstance(
            shown, bool):
        raise ValueError('mod-command takes {"used": a name or null, "refused": {name: reason}, "shown": true or false}')
    path = files.state_path(COMMAND_RECORD)
    if not refused:
        if os.path.exists(path):
            os.remove(path)
        return None
    held = command_clash()
    same = held is not None and held.get("used") == used and held.get("refused") == refused
    kept = {"used": used, "refused": refused, "folder": folder, "time": resolve.now(),
            "shown": shown or (same and held.get("shown") is True)}
    files.write_json(path, kept)
    return kept


def command_clash():
    """The clash the mod last found, or None."""
    record = files.read_json(files.state_path(COMMAND_RECORD))
    return record if isinstance(record, dict) and record.get("refused") else None


def command_in_use():
    """The name hub's command has, as the mod's last session start found it: hub, or the fallback while something
    else has /hub. None while it has neither."""
    clash = command_clash()
    return WANTED_COMMAND if clash is None else clash.get("used")


def clash_text(record):
    refused = record["refused"]
    given = [f"/{name} ({reason})" for name, reason in refused.items()]
    said = f"In {record['folder']}, Claude Code gave {' and '.join(given)} to something else"
    if record["used"]:
        return f"{said}, so hub's command there is /{record['used']}. Rename the other /{WANTED_COMMAND} to get it back."
    return (f"{said}, so hub has no slash command there. Rename the other "
            f"/{WANTED_COMMAND}, then use /{WANTED_COMMAND} in Claude Code.")


BY_HAND_WHY = "It starts cua-driver outside hub, where no app list limits it, so a chat can drive any app through it."


def printable(text):
    """The text with every character that is not printable, such as a line break or a control character, as a space, so it can not start a line of its own."""
    return "".join(ch if ch.isprintable() else " " for ch in text)


def single_quoted(text):
    """The text in single quotes, always, so a shell reads it as one plain word. shlex.quote leaves a word that starts
    with = bare, and zsh turns such a word into a path."""
    return "'" + text.replace("'", "'\"'\"'") + "'"


def cua_driver_line(config, name, folder, folder_there):
    """What to do about one cua-driver server added by hand. Claude Code finds a server added for one folder only
    when the remove command runs in that folder, so for a gone folder the command makes the folder again first.
    A name or folder with a character that is not printable, such as a line break, gets no command, because the shown
    text would not match it."""
    shown = f"{config} adds the MCP server {printable(name)} by hand" + ("" if folder is None else f" for {printable(folder)}")
    if printable(name) != name or (folder is not None and printable(folder) != folder):
        return f"{shown}. {BY_HAND_WHY} Remove its entry from {config}."

    def remove(scope):
        return f"claude mcp remove --scope {scope} -- {single_quoted(name)}"

    if folder is None:
        return f"{shown}. {BY_HAND_WHY} Remove it with {remove('user')}."
    place = single_quoted(folder)
    if folder_there:
        return f"{shown}. {BY_HAND_WHY} Remove it with cd {place} && {remove('local')}."
    return (f"{shown}, which is gone. {BY_HAND_WHY} Remove it with mkdir -p -- {place} && cd -- {place} && "
            f"{remove('local')}, then delete that empty folder with rmdir {place}.")


def cua_driver_by_hand_lines():
    config = keys.global_config_file()
    return [cua_driver_line(config, name, folder, folder is not None and os.path.isdir(folder))
            for name, folder in scan.cua_driver_by_hand(config)]


# Parts whose server starts cua-driver through hub's own launcher, so its command does not name cua-driver.
DRIVER_PARTS = {"computer_control"}


def hub_runs_cua_driver(tree, flags):
    """Whether a part that is on owns a server in the plugin's .mcp.json that starts cua-driver."""
    if not tree.servers:
        return False
    # tree_module.load already checked that this file has an mcpServers map.
    servers = files.read_json(os.path.join(os.path.dirname(files.PARTS_DIR), tree_module.MCP_FILE))["mcpServers"]
    return any(flags[part]["runs"] and (part in DRIVER_PARTS or scan.starts_cua_driver(servers.get(server)))
               for server, part in tree.servers.items())


def claude_code_version():
    """The version `claude --version` prints, or None when it can not be read."""
    if shutil.which("claude") is None:
        return None
    try:
        answer = subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    words = answer.stdout.split()
    return words[0] if answer.returncode == 0 and words else None


def settings_files(cwd):
    paths = [os.path.join(links.claude_dir(), "settings.json"), os.path.join(links.claude_dir(), "settings.local.json")]
    repo = settings.find_repo(cwd)
    if repo:
        paths += [os.path.join(repo, ".claude", "settings.json"), os.path.join(repo, ".claude", "settings.local.json")]
    return paths


def problems(cwd=None):
    """Each problem as {kind, text}, one line that says what to do."""
    cwd = cwd or os.getcwd()
    found = [{"kind": "warning", "text": line} for line in warnings(cwd)]
    for entry in links.read_record():
        path = entry["path"]
        if os.path.islink(path) and not os.path.exists(path):
            # An apply here leaves another settings folder's links alone, so only a chat in that folder can fix one.
            elsewhere = links.other_folder(entry)
            fix = (f"In a chat that uses {elsewhere}, say \"apply hub's settings\" to make it again." if elsewhere
                   else "Say \"apply hub's settings\" to make it again.")
            found.append({"kind": "broken_link",
                          "text": f"the hub link {path} points to {os.readlink(path)}, which is gone. {fix}"})
    for program in ("git", "python3", "claude"):
        if shutil.which(program) is None:
            found.append({"kind": "missing_program", "text": f"{program} is not on PATH, so the parts that need it "
                          f"do not run. Install {program}, then say \"apply hub's settings\"."})
    python_line = old_python.line()
    if python_line:
        found.append({"kind": "old_python", "text": python_line})
    clash = command_clash()
    if clash:
        found.append({"kind": "command_clash", "text": clash_text(clash)})
    for path in settings_files(cwd):
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("disableAllHooks") is True:
            found.append({"kind": "hooks_disabled", "text": f"{path} sets disableAllHooks. {QUIET} "
                          "Remove the key to turn hooks back on."})
    return found


def version_lines():
    """[(level, text)] with a note when hub was not tested with this Claude Code version."""
    tested = (files.read_json(TESTED, {}) or {}).get("claude_code", [])
    version = claude_code_version()
    if not version or version in tested:
        return []
    return [("note", f"hub is tested with Claude Code {', '.join(tested) or 'none'}, not with {version}. "
             "Most parts still work. Say \"update hub\" to get a newer hub.")]


def report(cwd=None):
    cwd = cwd or os.getcwd()
    data = resolve.current(cwd)
    tree = tree_module.load(files.PARTS_DIR)
    flags = data["tools"]["claude_code"]["flags"]
    # A cua-driver server added by hand is a failed check only while hub runs cua-driver with its own app list.
    by_hand = cua_driver_by_hand_lines()
    by_hand_fails = hub_runs_cua_driver(tree, flags)
    found = {"runs": [part.id for part in tree.parts if part.family != "core" and flags[part.id]["runs"]],
             "start_text": apply.cost("claude_code")["total"]["start_text"],
             "beta": [{"part": part.id, "runs": flags[part.id]["runs"]}
                      for part in tree.parts if part.stage == tree_module.BETA],
             "servers": [{"server": server, "part": part, "runs": flags[part]["runs"]}
                         for server, part in sorted(tree.servers.items())],
             "problems": problems(cwd) + [{"kind": "cua_driver_by_hand", "text": text}
                                          for text in by_hand if by_hand_fails],
             "part_lines": [{"level": level, "text": text}
                            for level, text in part_lines(cwd) + terminal_lines(cwd) + version_lines()]
                           + [{"level": "note", "text": text} for text in by_hand if not by_hand_fails]}
    # The band's failed checks counter reads this, so the band never runs the checks itself.
    failed = len(found["problems"]) + sum(1 for line in found["part_lines"] if line["level"] == "warning")
    files.write_json(files.state_path(board.DOCTOR_LAST), {"time": clock.epoch(), "failed": failed})
    return found


def render(found):
    lines = [f"These parts run: {', '.join(found['runs'])}" if found["runs"] else "No part runs.",
             f"The start text costs {found['start_text']:,} characters at the start of each session."]
    if found["beta"]:
        states = ", ".join(f"{entry['part']} is {'on' if entry['runs'] else 'off'}" for entry in found["beta"])
        lines.append(f"{tree_module.BETA_LABEL}: {states}.")
    if found["servers"]:
        owned = ", ".join(f"{entry['server']} ({entry['part']}, {'on' if entry['runs'] else 'off'})"
                          for entry in found["servers"])
        lines.append(f"Servers of hub's parts: {owned}.")
    lines += [f"warning: {problem['text']}" for problem in found["problems"]]
    lines += [f"{line['level']}: {line['text']}" for line in found["part_lines"]]
    if not found["problems"] and all(line["level"] != "warning" for line in found["part_lines"]):
        lines.append("No problems found.")
    return "\n".join(lines) + "\n"


def doctor_log_line():
    path = files.state_path("doctor.log")
    try:
        with open(path, encoding="utf-8") as handle:
            lines = [line.strip() for line in handle if line.strip()]
    except OSError:
        return None
    if not lines:
        return None
    count = f"{len(lines)} line" + ("" if len(lines) == 1 else "s")
    return f"hub's hooks wrote {count} to {path}. The newest is \"{lines[-1]}\""


ERROR_HEAD = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (\S.*)")
ERROR_TYPE = re.compile(r"(?:\w+\.)*(\w+)(?=:|$)")
TRACEBACK = "Traceback (most recent call last):"
# A line of the coordinator's periodic check looks like "due work <kind or step>: <the error's repr>"
DUE_WORK_ERROR = re.compile(r"due work (.+?): (\w+)\(")
# A call that was stopped before it finished (cut_calls) looks like
# "dispatch <part> <event>: stopped before it finished"
CUT_CALL = re.compile(r"dispatch (\S+) \S+: " + re.escape(cut_calls.CUT))
CHECK_PART = "coordinator"  # the part whose periodic check runs the due work


def due_work_error(text):
    """(what failed, error type) of a line of the periodic check, or None for any other line. A kind of due work
    counts under the part that owns it, and any other step of the check under the coordinator."""
    found = DUE_WORK_ERROR.match(text)
    if not found:
        return None
    kind = due_work.kind_named(found[1])
    # a repr starts with the class name, so this is the error's own type, such as alarms.Refused, never its text
    return [kind.part.split(".")[0] if kind else CHECK_PART], found[2]


def cut_call(text):
    """(what failed, the stop) of the line of a call that was stopped before it finished, or None for any other
    line."""
    found = CUT_CALL.fullmatch(text)
    return ([found[1]], cut_calls.CUT) if found else None


def error_type(line):
    """The error type at the start of a log line. Any other word gives "unknown error", so no error text is shown."""
    found = ERROR_TYPE.match(line)
    name = found[1] if found else ""
    known = isinstance(getattr(builtins, name, None), type) and issubclass(getattr(builtins, name), BaseException)
    return name if known or name.endswith(("Error", "Exception", "Expired")) else "unknown error"


def logged_errors(path):
    """(time, what failed, error type) of each entry in errors.log. An entry is a line with the time and the part,
    and ends with the type, or has a traceback below it. A line of the periodic check names its step and the
    error's repr (due_work_error)."""
    found = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().split("\n")
    except OSError:
        return found
    for index, line in enumerate(lines):
        head = ERROR_HEAD.fullmatch(line)
        if not head:
            continue
        stamp, words = head[1], head[2].split()
        due = due_work_error(head[2]) or cut_call(head[2])
        if due:
            try:
                found.append((resolve.seconds(stamp), *due))
            except ValueError:  # a time that does not exist
                pass
            continue
        last_word = words[-1]
        if lines[index + 1:index + 2] == [TRACEBACK]:
            # in a traceback every line before the type starts with a space
            last_word = next((below for below in lines[index + 2:] if below and not below.startswith(" ")), "")
        try:
            found.append((resolve.seconds(stamp), words[1:2] if words[0] == "dispatch" else words[:1],
                          error_type(last_word)))
        except ValueError:  # a time that does not exist
            continue
    return found


def failed_parts_line():
    """One line that counts the errors of the last day for each part, or None when there are none."""
    path = files.state_path("errors.log")
    cut_calls.report_all(files.state_path("calls"))  # a stopped call that no second copy of the hook ran yet
    parts = {part.id for part in tree_module.load(files.PARTS_DIR).parts}
    failed = {}
    for at, what, kind in logged_errors(path):
        if at >= resolve.epoch() - 86400:
            part = what[0].split(".")[0] if what else ""
            failed.setdefault(part if part in parts else "hub itself", []).append(kind)
    if not failed:
        return None
    count = sum(map(len, failed.values()))
    each = ", ".join(f"{part} {len(kinds)} ({', '.join(sorted(set(kinds)))})" for part, kinds in sorted(failed.items()))
    return (f"hub's parts failed {count} time{'' if count == 1 else 's'} in the last day: {each}. hub went on without "
            f"each part that failed, and a call that was stopped ended with no answer. Say \"update hub\" to get a "
            f"newer hub. The errors are in {path}.")


def part_lines(cwd=None):
    """[(level, text)] about the parts that run, in tree order, then the doctor log."""
    from . import dispatch  # the dispatcher's Flags and handler loader, only when the doctor runs

    data = resolve.current(cwd)
    section = data["tools"]["claude_code"]
    records = section["flags"]
    flags = dispatch.Flags(section, data.get("texts", {}), "claude_code", resolve.load_profile())
    found = []
    for part in tree_module.load(files.PARTS_DIR).parts:
        if not records.get(part.id, {}).get("runs"):
            continue
        if os.path.isfile(os.path.join(files.PARTS_DIR, part.id, "handler.py")):
            try:
                handler = dispatch.load_handler(part.id)
                own = handler.doctor(flags) if hasattr(handler, "doctor") else []
            except Exception as error:  # one broken part never hides the others
                own = [("warning", f"its own check failed ({type(error).__name__}).")]
            found.extend((level, f"{part.id}: {text}") for level, text in own)
    found.extend(("warning", line) for line in private_chats.never_armed_lines())
    log = doctor_log_line()
    if log:
        found.append(("note", log))
    failed = failed_parts_line()
    if failed:
        found.append(("warning", failed))
    return found


NO_TERMINAL = {"mail"}  # chat parts that never reach a chat through its terminal


def terminal_lines(cwd=None):
    """[(level, text)] that name the terminal while a chat part runs that uses it."""
    found = []
    data = resolve.current(cwd)
    flags = data["tools"]["claude_code"]["flags"]
    chats = [part for part in tree_module.load(files.PARTS_DIR).parts
             if part.family == "chats" and part.id not in NO_TERMINAL and flags.get(part.id, {}).get("runs")]
    if chats:
        found.append(("note", f"terminal: {terminal.detect()}"))
    return found

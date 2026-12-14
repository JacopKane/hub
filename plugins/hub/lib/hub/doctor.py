"""The step's doctor: checks the setup and names what needs the user.

- A local settings file that git tracks. Such a file comes with every clone,
  so hub treats it like a project file, and it can not lower a privacy flag.
- Start text that needs more than eight slots. It names each instruction that
  did not fit.
- A user's agent with the same name as one of hub's. hub keeps the user's
  file and makes no link of its own.
- A Claude Code settings file that did not parse at the last apply, so a
  key hub writes there, such as outputStyle, stays as it is.
- A profile file that can not be read, so hub uses no facts from it.
- A record of what the band showed that can not be read, so hub keeps nothing new in it.
- A section marker in a shipped file that names a value its option does not take.
- ~/.claude/agents made by hub. Claude Code watches that folder only when it
  was there at the start of a session, so hub's agents show from the next one.
- A hub link whose target is gone, a program hub needs that is missing, a
  Python older than hub needs, a Claude Code version that is not in tested-versions.json, and
  disableAllHooks in any Claude Code settings file.
- A /hub that Claude Code gave to something else, such as the user's own
  skill named hub. The mod then takes another name and tells the step with
  `mod-command --json`, which keeps the record in mod-command.json.

report() also names what runs, the start text it costs, and each beta part
(untested, off by default) with whether it is on, as "beta" in the JSON.
doctor --json gives the report as JSON.

part_lines adds what each running part says about itself. A handler that
has doctor(flags) returns [(level, text)], with level "note" or "warning",
and each line starts with the part's id. The log the hooks keep for the
doctor is named with its newest line. report() holds these lines and terminal_lines as "part_lines", and the
text prints each as "level: text" after the warnings.

terminal_lines names the terminal hub sees (tmux, iTerm or plain) while a
chat part runs that reaches chats through the terminal. Mail leaves its
notices through hooks, so it alone does not name the terminal.
"""
import json
import os
import shutil
import subprocess
import time

from . import apply, board, build, files, keys, links, old_python, profile, resolve, settings, slots, tuner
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
    if profile.problem():
        found.append(profile.problem())
    if tuner.band_problem():
        found.append(tuner.band_problem())
    found.extend(build.marker_problems(files.PARTS_DIR))
    made = files.read_json(files.state_path(links.AGENTS_FOLDER_MADE))
    if made:
        found.append(f"hub made {made.get('made', os.path.join(links.claude_dir(), 'agents'))}, so hub's "
                     f"agents show from the next new session.")
    return found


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


def clash_text(record):
    refused = record["refused"]
    given = [f"/{name} ({reason})" for name, reason in refused.items()]
    said = f"In {record['folder']}, Claude Code gave {' and '.join(given)} to something else"
    if record["used"]:
        return f"{said}, so hub's command there is /{record['used']}. Rename the other /{WANTED_COMMAND} to get it back."
    return (f"{said}, so hub has no slash command there. Rename the other "
            f"/{WANTED_COMMAND}, then use /{WANTED_COMMAND} in Claude Code.")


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
            found.append({"kind": "broken_link", "text": f"the hub link {path} points to {os.readlink(path)}, "
                          "which is gone. Say \"apply hub's settings\" to make it again."})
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
    tested = files.read_json(TESTED, {}) or {}
    version = claude_code_version()
    if version and version not in tested.get("claude_code", []):
        listed = ", ".join(tested.get("claude_code", [])) or "none"
        found.append({"kind": "untested_version", "text": f"hub is tested with Claude Code {listed}, not with "
                      f"{version}. Most parts still work. Say \"update hub\" to get a newer hub."})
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


def report(cwd=None):
    cwd = cwd or os.getcwd()
    data = resolve.current(cwd)
    tree = tree_module.load(files.PARTS_DIR)
    flags = data["tools"]["claude_code"]["flags"]
    found = {"runs": [part.id for part in tree.parts if part.family != "core" and flags[part.id]["runs"]],
             "start_text": apply.cost("claude_code")["total"]["start_text"],
             "beta": [{"part": part.id, "runs": flags[part.id]["runs"]}
                      for part in tree.parts if part.stage == tree_module.BETA],
             "problems": problems(cwd),
             "part_lines": [{"level": level, "text": text} for level, text in part_lines(cwd) + terminal_lines(cwd)]}
    # The band's failed checks counter reads this, so the band never runs the checks itself.
    failed = len(found["problems"]) + sum(1 for line in found["part_lines"] if line["level"] == "warning")
    files.write_json(files.state_path(board.DOCTOR_LAST), {"time": time.time(), "failed": failed})
    return found


def render(found):
    lines = [f"These parts run: {', '.join(found['runs'])}" if found["runs"] else "No part runs.",
             f"The start text costs {found['start_text']:,} characters at the start of each session."]
    if found["beta"]:
        states = ", ".join(f"{entry['part']} is {'on' if entry['runs'] else 'off'}" for entry in found["beta"])
        lines.append(f"{tree_module.BETA_LABEL}: {states}.")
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
    log = doctor_log_line()
    if log:
        found.append(("note", log))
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

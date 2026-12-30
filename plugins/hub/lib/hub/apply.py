"""Apply: everything that follows from the settings, written in one go.

    run(tree)        the caller holds the settings lock
    ensure_fresh()   takes the lock and runs apply only when it is stale

A run turns off, pinned, each part whose hub link the user deleted or whose
Claude Code key the user changed (see keys.pin_changed), and
turns off, pinned, a default-on part whose key the user set to another value
before hub wrote it or whose opt-out variable is set (see keys.stand_down).
Before setup, those steps leave the link or key alone and pin nothing (see
keys.py). Setup's own apply turns remote_control on over a false the user
set earlier, and keeps that false to put back. An opt-out variable still
turns it off there. So does a false the user set after they switched the
part by hand in hub. It resolves
every flag, makes and removes the links and built copies, turns on Claude Code's
auto-update for hub's marketplace while self_update runs (see self_update.py),
sets outputStyle while hub_style runs, and while remote_control runs sets remoteControlAtStartup
to true and attribution.sessionUrl to false, so commits and pull requests
carry no claude.ai session link (see keys.py). It writes the slot
files and cost.json, marks the parts of the hook groups that start Python
only when one may run (see pre_check.sh), takes away the background jobs an
older hub ran and gives back the messages its queue held (see old_jobs.py),
deletes the state folders of removed parts, adds a line to applies.jsonl,
and writes resolved.json last. So a hook that finds resolved.json fresh also finds the
files built from it. Then it runs the on and off commands of the parts that
were switched (see switched.py). It returns the lines the step's apply prints.
It also removes the Cursor start text slots an earlier hub wrote, since hub
no longer serves Cursor. links.reconcile removes that hub's Cursor copies.

An older hub copy never builds over files that a newer copy built (see
newest.py). Its run returns one line that says why. It also marks
resolved.json stale, so the newer copy builds the run's changes on its next
run. Its hooks get the flags resolved in memory for its own parts, so they
still follow the settings.

A copy that an update replaced never builds either. Claude Code writes
.orphaned_at into the old copy's folder, while chats started before the
update keep running its hooks. Its run returns one line and marks
resolved.json stale. Its hooks get the flags resolved in memory, as above.
In both kinds of old copy an on or off of self_update still counts at once.
When no current copy has built yet, the files stay as they are.

After the step's uninstall, apply changes nothing until a new copy of hub is
installed (see uninstall.is_out), and ensure_fresh raises Uninstalled.

Apply is stale when resolved.json is missing, a settings file, the profile or
a manifest changed since, the plugin copy moved, a recorded link is gone or
points into a folder that is neither the state folder nor the plugin copy,
or an apply stopped partway and left a step marked in the record. A link in
another Claude Code settings folder points into that folder's own plugin
copy, so it counts as stale only when that settings folder is gone (see
links.py).
At session start the dispatcher and the eight slot hooks start at once. The
first to take the lock applies, and the others then find it fresh.
"""
import contextlib
import importlib.util
import os
import re
import shutil

from . import files, keys, links, newest, resolve, self_update, settings, slots, tree as tree_module, uninstall

APPLIES = "applies.jsonl"
COST = "cost.json"
# The marker pre_check.sh reads for each event, by name.
MARKERS = {"PreToolUse": "every_tool_parts", "PostToolUseFailure": "post_tool_use_failure_parts",
           "UserPromptSubmit": "user_prompt_parts", "Stop": "stop_parts",
           "SubagentStop": "subagent_stop_parts"}
# The PostToolUse group for every tool no part names starts Python only for the parts that handle every tool.
EVERY_TOOL_MARKERS = {"PostToolUse": "post_tool_use_every_parts"}
# The part whose marker line pre_check.sh lets sleep while no chat with the coordinator's name may run.
COORDINATOR = "coordinator"
# The folders of PreToolUse and PostToolUse markers, one file per tool a running part names, and the mark
# written after every marker. pre_check.sh trusts no marker while the mark is missing or older than
# resolved.json. Older versions kept one PostToolUse marker for every named tool, which apply removes.
TOOL_PARTS, POST_TOOL_PARTS, MARKERS_DONE = "tool_parts", "post_tool_parts", "markers_done"
OLD_MARKERS = ("post_tool_use_parts",)
# State that removed code left behind. The review loop kept its areas there, and the public text gate its
# seen warnings, each with lock files. away_guard logged urgent questions while it still held them. The
# message queue kept held messages there, with its lock, switch and log, and restart marked each chat it
# stopped, for the queue only. The hand-back cap kept its count of refusals per agent there, with lock
# files. The /hub mod wrote its door tickets to doors, before hub stopped telling the user's changes from
# the model's. chrome_lock kept the chat that held Chrome in locks/chrome. live_notes kept which size
# warnings it had given in live_notes. Apply deletes them after old_jobs.remove gave back what was held,
# and one it can not delete stays for the next apply. The notes files live_notes made in the transcript
# folders are the user's, so apply leaves them.
REMOVED_PARTS_STATE = ("review_loop", "gate", "away_urgent.jsonl", "queue", os.path.join("sessions", "restarting"),
                       "handback_cap", "doors", os.path.join("locks", "chrome"), "live_notes")
# The names pre_check.sh reads from hook input. Any other name starts the dispatcher there.
TOOL_NAME = re.compile(r"[A-Za-z0-9_-]+")
STYLE_PART, STYLE_KEY, STYLE_NAME = "hub_style", "outputStyle", "hub-style"  # the name in style.md
REMOTE_PART, REMOTE_KEY = "remote_control", "remoteControlAtStartup"
SESSION_LINK_KEY = "attribution.sessionUrl"  # false keeps the claude.ai link out of commits and pull requests
# The Remote Control docs treat both the same, so either one keeps hub from turning it on.
REMOTE_OPT_OUT = ("DO_NOT_TRACK", "DISABLE_TELEMETRY")
BREW_PART, BREW_KEY = "brew_update", "env.CLAUDE_CODE_PACKAGE_MANAGER_AUTO_UPDATE"
BREW_OPT_OUT = ("DISABLE_AUTOUPDATER", "DISABLE_UPDATES")  # either one keeps Claude Code from updating at all
RELEASE_WATCH = os.path.join(files.PARTS_DIR, "restart", "release_watch.py")
BREW_ON_LINE = ("hub turned on Claude Code's own Homebrew upgrade, so Claude Code now runs brew upgrade by itself. "
                "Say \"turn off brew_update\" to stop it.")
OLD_SLOT_TOOL = "cursor"  # an earlier hub wrote start text slots for Cursor, which apply removes
# Claude Code writes this file into a plugin copy that an update replaced.
ORPHANED_MARK = ".orphaned_at"
REPLACED_LINE = ("An update replaced this copy of hub, so it built nothing. "
                 "The current copy builds at its next hook.")
in_setup = False  # True while setup applies the user's replies (see setup_run)


@contextlib.contextmanager
def setup_run():
    """Mark the applies inside it as setup's own, which turn remote_control on over an earlier false."""
    global in_setup
    in_setup = True
    try:
        yield
    finally:
        in_setup = False


def run(tree=None, ordered=None, answered=False, turned_off=None):
    """Returns the lines for the user.

    ordered is the flag the user has just said to turn on or set, if any. answered is whether they read the lines
    in the answer to a change they asked for. turned_off is the flag they have just said to turn off, if any.
    """
    if uninstall.is_out():
        return [uninstall.OUT]
    was_replaced = replaced()
    newer = None if was_replaced else newest.newer_build()
    if was_replaced or newer:
        mark_stale()
        lines = [REPLACED_LINE if was_replaced else newest.left_alone_line(newer)]
        if ordered == self_update.PART:
            self_update.turn_on(lines, in_setup, ordered=True, answered=answered)
        self_update.obey_off(lines)
        if turned_off == self_update.PART:
            self_update.name_users_true(lines)
        return lines
    uninstall.clear_old_mark()
    from . import old_jobs, switched  # only an apply needs them, not every hook that loads this module
    lines = []
    ran_before = switched.running_parts(files.read_state(resolve.RESOLVED))
    held_links = links.pin_deleted(lines)
    held = keys.pin_changed(lines, retake=(REMOTE_KEY,) if in_setup and not chosen_by_user(REMOTE_PART) else ())
    if keys.stand_down(REMOTE_KEY, True, REMOTE_PART, lines, REMOTE_OPT_OUT, users_value_counts=not in_setup):
        held.add(REMOTE_KEY)
    if keys.stand_down(BREW_KEY, "1", BREW_PART, lines, BREW_OPT_OUT):
        held.add(BREW_KEY)
    updates_ordered = ordered == self_update.PART
    own_updates = self_update.stand_down(lines, updates_ordered)
    tree = tree or tree_module.load(files.PARTS_DIR)
    from . import user_words  # the own_repos part keeps its own update step
    with contextlib.suppress(OSError, settings.SettingsError):
        user_words.part_module("own_repos").turn_on_for_named(lines)
    data = resolve.apply(tree, write=False)
    listing = links.reconcile(tree, data, lines, held_links)
    set_style(data, lines, held)
    set_remote_control(data, lines, held)
    set_brew_update(data, lines, held)
    ran_until_now = self_update.PART in ran_before or turned_off == self_update.PART
    self_update.follow(data, lines, own_updates, ran_until_now, in_setup, updates_ordered, answered)
    slots.clear(OLD_SLOT_TOOL)
    cost = {}
    for tool in tree_module.TOOLS:
        flags = data["tools"][tool]["flags"]
        texts, placed, _left_out = slots.write(tool, tree, flags)
        parts = {}
        for _node_id, part_id, text in placed:
            parts.setdefault(part_id, {"listing": 0, "start_text": 0})["start_text"] += len(text)
        for part_id, size in listing.items():
            if data["tools"][tool]["flags"][part_id]["runs"]:
                parts.setdefault(part_id, {"listing": 0, "start_text": 0})["listing"] = size
        cost[tool] = {"parts": parts, "total": {"start_text": len(slots.start_text(texts))}}
    files.write_json(files.state_path(COST), cost)
    remove(files.state_path(MARKERS_DONE))
    running = switched.running_parts(data)
    lines += old_jobs.remove()
    for name in REMOVED_PARTS_STATE:
        with contextlib.suppress(OSError):
            remove(files.state_path(name))
    files.append_line(files.state_path(APPLIES), {"time": resolve.now(), "lines": len(lines)})
    newest.record_build()
    files.write_json(files.state_path(resolve.RESOLVED), data)
    mark_group_parts(data)
    for part, which in switched.changes(tree, ran_before, running):
        lines += switched.run(part, which)
    return lines


def chosen_by_user(part):
    """Whether the user switched part by hand in hub, so a key they change stays theirs even in setup."""
    stored = settings.entry(settings.read(files.user_settings_path()) or settings.empty(), part)
    return stored is not None and stored.get("by", "user") == "user"


def set_style(data, lines, held=()):
    """outputStyle names hub's style while hub_style runs in Claude Code, else the user's earlier value."""
    if STYLE_KEY in held:
        return
    if data["tools"]["claude_code"]["flags"].get(STYLE_PART, {}).get("runs"):
        # Without hub's style file, such as in a folder hub may not write to, the key would leave the user no style.
        if os.path.exists(links.style_path()):
            keys.want(STYLE_KEY, STYLE_NAME, STYLE_PART, lines)
    else:
        keys.release(STYLE_KEY, lines)


def set_remote_control(data, lines, held=()):
    """While remote_control runs in Claude Code, remoteControlAtStartup is true and attribution.sessionUrl is
    false. Otherwise both hold the user's earlier values again. The session link key has no part of its own,
    so a value the user sets there stays and turns nothing off."""
    if REMOTE_KEY in held:
        return
    if data["tools"]["claude_code"]["flags"].get(REMOTE_PART, {}).get("runs"):
        keys.want(REMOTE_KEY, True, REMOTE_PART, lines)
        keys.want(SESSION_LINK_KEY, False, None, lines)
    else:
        keys.release(REMOTE_KEY, lines)
        keys.release(SESSION_LINK_KEY, lines)


def claude_install():
    """The install of the claude on PATH, from release_watch.install_of, or None when it is missing or not one."""
    program = shutil.which("claude")
    if program is None:
        return None
    spec = importlib.util.spec_from_file_location("hub_part_restart_release_watch", RELEASE_WATCH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.install_of(os.path.realpath(program))


def set_brew_update(data, lines, held=()):
    """While brew_update runs and claude comes from Homebrew, the env key is "1". Off, or on a native install,
    the key holds the user's earlier value again. A missing claude or a custom launcher changes nothing, so the
    key never flaps with the PATH an apply happens to run under. The first write prints the opt-out line and
    goes into the update summary, since a hook-run apply drops its lines."""
    if BREW_KEY in held:
        return
    install = claude_install()
    if not data["tools"]["claude_code"]["flags"].get(BREW_PART, {}).get("runs") or \
            (install or {}).get("shape") == "native":
        keys.release(BREW_KEY, lines)
        return
    if install is None:
        return
    first = keys.find(keys.read_record(), BREW_KEY) is None
    keys.want(BREW_KEY, "1", BREW_PART, lines)
    if not first or keys.find(keys.read_record(), BREW_KEY) is None:
        return
    lines.append(BREW_ON_LINE)
    summary_path = files.state_path("update-summary.json")
    summary = files.read_state("update-summary.json", {"changes": []})
    if BREW_PART not in {change.get("id") for change in summary.get("changes", [])}:
        summary.setdefault("changes", []).append({"id": BREW_PART, "value": "on", "since": resolve.now()})
        files.write_json(summary_path, summary)


def mark_group_parts(data):
    """Write each marker with the Claude Code parts its group may start, or remove it when there are none.

    For PreToolUse, and for the PostToolUse group for every other tool, only
    the parts that handle every tool count here, since the tools a part names
    get their own markers, one file per tool. A handler that does nothing outside
    the coordinator chat is left out while the coordinator's own handler is in
    the same marker, since pre_check.sh starts Python for the coordinator
    whenever such a chat may run. The done mark goes first and comes back
    last, after resolved.json, so pre_check.sh never trusts markers that an
    apply left half written.
    """
    done = files.state_path(MARKERS_DONE)
    remove(done)
    handlers = data["tools"]["claude_code"]["handlers"]
    wanted = [(event, name, event == "PreToolUse") for event, name in MARKERS.items()]
    wanted += [(event, name, True) for event, name in EVERY_TOOL_MARKERS.items()]
    for event, name, every_tool_only in wanted:
        path = files.state_path(name)
        entries = [entry for entry in handlers.get(event, []) if not every_tool_only or not entry["tools"]]
        coordinator_wakes = any(entry["part"] == COORDINATOR for entry in entries)
        parts = [entry["part"] for entry in entries
                 if not (coordinator_wakes and entry.get("coordinator_chat") is True)]
        if parts:
            files.write_text(path, "".join(part + "\n" for part in parts))
        else:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(path)
    mark_tool_parts(handlers.get("PreToolUse", []), TOOL_PARTS)
    mark_tool_parts(handlers.get("PostToolUse", []), POST_TOOL_PARTS)
    for name in OLD_MARKERS:
        remove(files.state_path(name))
    files.write_text(done, "")


def mark_tool_parts(entries, name):
    """Write a marker in the folder name for each tool that a running part names, and remove the others."""
    folder = files.state_path(name)
    named = {}
    for entry in entries:
        for tool in entry["tools"]:
            if TOOL_NAME.fullmatch(tool):
                named.setdefault(tool, []).append(entry["part"])
    os.makedirs(folder, mode=0o700, exist_ok=True)
    for name in os.listdir(folder):
        if name not in named:
            remove(os.path.join(folder, name))
    for tool, parts in sorted(named.items()):
        files.write_text(os.path.join(folder, tool), "".join(part + "\n" for part in parts))


def remove(path):
    """Delete a file or a folder that is in the way. A missing one is fine; any other error stops apply."""
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)


def is_fresh(data):
    if data is None or data.get("signature") != resolve.signature(data.get("watched", [])):
        return False
    (entries, damaged), set_up = links.load_record(), keys.setup_done()
    if damaged:
        return False  # an apply writes the record again
    roots = (files.state_dir(), files.PLUGIN_ROOT)

    def is_fresh_entry(entry):
        # A link of another settings folder points into that folder's plugin copy, and waits for its own apply.
        elsewhere = links.other_folder(entry)
        if elsewhere:
            return os.path.isdir(elsewhere)
        # Before setup, a link the user deleted waits for setup's own apply (see links.pin_deleted).
        # A link whose root is another folder points into an earlier state folder, or a plugin copy that moved.
        # One this copy tried to change and could not waits for the next apply, or every hook would apply again.
        return ((os.path.lexists(entry["path"]) or not set_up)
                and (entry["type"] != "link" or entry.get("root") in roots
                     or entry.get("not_written_by") == files.PLUGIN_ROOT))

    return all("state" not in entry and is_fresh_entry(entry) for entry in entries)


def ensure_fresh(session=None):
    """resolved.json, after applying first when it is stale.

    When a newer hub copy built the files, it applies nothing and returns
    this copy's own flags, resolved in memory (see own_flags).

    When this run made ~/.claude/agents, the doctor's note about it is marked
    with the session, so that session's own start does not clear it.
    """
    if uninstall.is_out():
        raise uninstall.Uninstalled(uninstall.OUT)
    data = files.read_state(resolve.RESOLVED)
    if is_fresh(data):
        return data
    if replaced():
        return own_flags()
    with files.locked():
        data = files.read_state(resolve.RESOLVED)
        if is_fresh(data):
            return data
        if not newest.newer_build():
            made_before = files.read_state(links.AGENTS_FOLDER_MADE)
            run()
            data = files.read_state(resolve.RESOLVED)
            note = files.read_state(links.AGENTS_FOLDER_MADE)
            if session and note and not made_before:
                files.write_json(files.state_path(links.AGENTS_FOLDER_MADE), dict(note, session=session))
            return data
    return own_flags()


def replaced():
    """Whether an update replaced this copy, so Claude Code marked its folder orphaned."""
    return os.path.exists(os.path.join(files.PLUGIN_ROOT, ORPHANED_MARK))


def mark_stale():
    """Make is_fresh fail for every copy, so the next copy that may build does build."""
    path = files.state_path(resolve.RESOLVED)
    try:
        data = files.read_json(path)
    except ValueError:
        return
    if isinstance(data, dict):
        files.write_json(path, dict(data, signature=None))


def own_flags():
    """What resolved.json would hold for this copy's own parts, resolved in memory and written nowhere."""
    tree = tree_module.load(files.PARTS_DIR)
    return {"version": 1, "built": resolve.now(), "signature": resolve.signature(), "texts": resolve.texts(tree),
            "tools": resolve.in_memory()}


def cost(tool):
    return files.read_state(COST, {}).get(tool, {"parts": {}, "total": {"start_text": 0}})

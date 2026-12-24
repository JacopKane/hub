"""The step's uninstall: take hub out and keep what belongs to the user.

It settles the steps an apply left half done (see links.repair), then
removes every link and copy in the record that is still as hub left it,
takes away the background jobs an older hub ran and keeps the messages its
queue held (see old_jobs.py), runs the off command of each part that runs
(see switched.py), and removes hub's own
state in ~/.local/state/claude-hub/ (resolved.json, the slots, the built copies,
the records, offers, signals and history). Before the history goes, it moves
each agent file of the user's that hub held back to its place. It keeps the user's settings in
~/.config/claude-hub/, each held file it could not move back,
keys.json and self_update.json while a value in them could not be put back,
each folder of the state that a part names under keeps_on_uninstall, and the
state folder of an earlier hub that was still there beside the new one. It
removes the link the state folder move left under the old name.

It puts back each Claude Code value hub wrote, from keys.json, but only where
the file still holds hub's value, so a value the user changed since stays.
Where hub turned on Claude Code's auto-update for its marketplace, it writes
false, which stays after the uninstall (see self_update.py).
Then it removes hub's plugins with `claude plugin uninstall`, or prints that
command when the claude program is missing or fails. The last lines name each
kept folder with the command that deletes it, then the plugin removal.

Keys the user stored stay in the keychain, or in the keyring on Linux.
uninstall prints the line that deletes each one without hub, also when the key
store is off.

First it deletes what crashed private chats left, with the sweep every chat
start runs (see private_chats.sweep), since their records go with the state.

Before it removes anything it writes a mark, uninstalled.json, that names
this copy of hub. While the mark names the copy in place, every hook does
nothing and apply changes nothing, so a session start or a tool call can not
bring hub back. The same holds for every other copy in Claude Code's plugin
cache that is older than the mark, since open chats may still run one. A new
install writes a new copy, also for the same version, and its first apply
removes the mark.
"""
import contextlib
import os
import shlex
import shutil
import subprocess

from . import files, private_chats, resolve

# Every hook asks is_out, so this module loads on every tool call. It loads the
# cleanup of old jobs and the part switch code only in run(). Keys, links and
# the part tree still load through apply.

HELD = "held"
MARK = "uninstalled.json"
MARKETPLACE = "hub"
OUT = ("hub is uninstalled, so it changes nothing. To bring it back, install the plugin again: "
       "claude plugin install hub@hub")


class Uninstalled(ValueError):
    pass


def copy_stamp():
    """What tells this copy of hub from a new install: its folder, and its manifest's inode and change time.

    A fresh copy gets a new inode and change time even at the same path.
    """
    path = os.path.join(files.PLUGIN_ROOT, ".claude-plugin", "plugin.json")
    try:
        info = os.stat(path)
    except FileNotFoundError:
        info = os.stat(files.PLUGIN_ROOT)
    return [files.PLUGIN_ROOT, info.st_ino, info.st_ctime_ns]


def older_than_mark():
    """Whether this copy sits in the plugin cache and was installed before the uninstall.

    An install writes plugin.json anew, so its change time tells. A checkout loaded with --plugin-dir
    is never written anew, so it does not count here.
    """
    from . import newest, self_update  # only after an uninstall, so a normal tool call does not load them
    if not newest.is_inside(os.path.join(self_update.plugins_folder(), "cache"), files.PLUGIN_ROOT):
        return False
    try:
        installed = os.stat(os.path.join(files.PLUGIN_ROOT, ".claude-plugin", "plugin.json")).st_ctime_ns
    except FileNotFoundError:
        return True  # Claude Code is deleting this old copy
    try:
        return installed < os.stat(files.state_path(MARK)).st_mtime_ns
    except FileNotFoundError:
        return False  # another hook of a new install just removed the mark, so hub is back


def is_out():
    """Whether hub was uninstalled and this copy is not from a later install."""
    try:
        mark = files.read_json(files.state_path(MARK))
    except ValueError:
        return True  # a broken mark still means out
    return bool(mark) and (mark.get("copy") == copy_stamp() or older_than_mark())


def clear_old_mark():
    """Remove the mark of an earlier uninstall, because this copy was installed after it."""
    if os.path.exists(files.state_path(MARK)) and not is_out():
        os.unlink(files.state_path(MARK))


def plugin_ids():
    """hub's plugins, as name@marketplace."""
    manifest = files.read_json(os.path.join(files.PLUGIN_ROOT, ".claude-plugin", "plugin.json"), {}) or {}
    return [f"{manifest.get('name', 'hub')}@{MARKETPLACE}"]


def remove_plugins(lines):
    program = shutil.which("claude")
    for plugin in plugin_ids():
        command = ["claude", "plugin", "uninstall", plugin]
        if program:
            try:
                done = subprocess.run([program, *command[1:]], capture_output=True, text=True, timeout=60)
            except (OSError, subprocess.TimeoutExpired):
                done = None
            if done is not None and done.returncode == 0:
                lines.append(f"hub removed its plugin {plugin} from Claude Code.")
                continue
        lines.append(f"To remove the plugin, run: {shlex.join(command)}")


def restore_keys(lines):
    """Put back the user's settings. Returns the names of the records that still hold a value hub could not put back."""
    from . import keys, self_update
    kept = {keys.RECORD} if keys.restore_all(lines) else set()
    lines += keys.record_problems()
    if self_update.restore(lines):
        kept.add(self_update.RECORD)
    return kept


def key_lines():
    """How to delete each stored key without hub. It loads the key store only when a key was ever stored."""
    script = os.path.join(files.PARTS_DIR, "key_store", "key_items.py")
    if not os.path.exists(files.state_path("key-names.json")) or not os.path.exists(script):
        return []
    import importlib.util
    spec = importlib.util.spec_from_file_location("hub_part_key_store_key_items", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.delete_lines()


def give_back_held(lines):
    """Move each agent file hub still holds back to its place, the newest first. A line names each one that can not go."""
    from . import history, links
    every = history.lines()
    undone = {line["undoes"] for line in every if isinstance(line.get("undoes"), str)}
    for line in reversed(every):
        if line.get("action") != "take_offer" or line.get("id") in undone:
            continue
        if not os.path.lexists(files.moved_state_path(line["held"])):
            continue  # the user moved or deleted it
        try:
            links.undo_take(line)
            lines.append(f"hub moved your agent back to {line['source']}.")
        except (links.LinkError, OSError) as error:
            lines.append(str(error))
    held = files.state_path(HELD)
    links.remove_empty_folders(held, [os.path.join("agents", "any")])


def kept_names():
    from . import keys, links, tree as tree_module
    names = {HELD, MARK, *map(os.path.basename, keys.damaged_records() + links.damaged_records())}
    try:
        tree = tree_module.load(files.PARTS_DIR)
    except tree_module.TreeError:
        return names
    for part in tree.parts:
        names.update(part.data.get("keeps_on_uninstall", []))
    return names


def sweep_private_chats():
    """Delete what crashed private chats left, as a chat start does, while their records still name the files. The
    chat that runs the uninstall is never swept. A record the sweep keeps is named later by uninstall_lines, with
    its paths. Returns one line when the sweep fails, so the uninstall goes on."""
    try:
        private_chats.sweep(private_chats.calling_session())
    except Exception as error:  # noqa: BLE001  the uninstall must go on whatever the sweep raises
        return [f"hub could not finish deleting the files of crashed private chats ({error})."]
    return []


def run():
    """Returns the lines to print."""
    from . import links, old_jobs, switched
    from . import tree as tree_module
    lines = sweep_private_chats()  # before the files lock, which each delete of the sweep takes itself
    with files.locked():
        files.write_json(files.state_path(MARK), {"copy": copy_stamp(), "time": resolve.now()})
        lines += links.record_problems()
        for entry in links.repair():
            if links.is_own(entry):
                try:
                    links.remove(entry, lines)
                except OSError as error:
                    lines.append(f"hub could not remove {entry['path']} ({error.strerror}). Delete it by hand.")
            elif os.path.lexists(entry["path"]):
                lines.append(f"hub left {entry['path']} as it is, because it changed since hub made it.")
        give_back_held(lines)
        lines += private_chats.uninstall_lines()  # before the state folder goes, which holds the records
        not_put_back = restore_keys(lines)
        lines += old_jobs.remove(give_back=False)  # the chat notices go with the state, so held messages are kept
        running = switched.running_parts(files.read_state(resolve.RESOLVED))
        try:
            parts = tree_module.load(files.PARTS_DIR).parts
        except tree_module.TreeError:
            parts = []
        for part in parts:
            if part.id in running and part.data.get("when_switched"):
                lines += switched.run(part, "off")
        stored_keys = key_lines()
        keep = kept_names() | not_put_back
        state = files.state_dir()
        for name in sorted(os.listdir(state)):
            if name in keep:
                continue
            path = os.path.join(state, name)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.unlink(path)
    lines.append("hub is out of Claude Code. It kept your files:")
    for name in sorted(keep - {HELD, MARK}):
        path = os.path.join(state, name)
        if os.path.exists(path):
            lines.append(f"  to delete {name}: rm -rf {shlex.quote(path)}")
    lines.append(f"  to delete your settings: rm -rf {shlex.quote(files.config_dir())}")
    held = os.path.join(state, HELD)
    if os.path.exists(held):
        lines.append(f"  to delete the files hub held for you: rm -rf {shlex.quote(held)}")
    old_state = files.old_state_dir()
    if files.is_old_state_link(old_state, state):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(old_state)  # the link the move left for chats that ran an earlier hub
    elif os.path.isdir(old_state) and not os.path.islink(old_state):
        old_held = os.path.join(old_state, HELD)
        if os.path.exists(old_held):
            lines.append(f"  to delete the files an earlier hub held for you: rm -rf {shlex.quote(old_held)}")
        lines.append(f"  to delete the state folder of an earlier hub: rm -rf {shlex.quote(old_state)}")
    lines += stored_keys
    remove_plugins(lines)
    return lines

#!/usr/bin/env python3
"""The computer server: Claude Code starts it in every chat from the plugin's .mcp.json.

    python3 -I -S launch.py    speaks MCP on stdin and stdout

It lists the tools from the schemas in tested-driver.json, so no daemon runs
until a chat makes its first real call. Then it starts its own cua-driver
daemon, bounded to the apps it may reach, on a socket in a private folder, with
telemetry off. Before the first call goes through, it checks the daemon's
status. The status must show bounded mode, a valid manifest approved at
start, and the fingerprint of the manifest hub wrote. The driver builds that
fingerprint from the file's bytes, so hub can compute the same value. Each
call passes step_check first. A window read that asks for no picture gets
include_screenshot false, since Claude Code keeps each returned picture on
disk with the chat. hub asks each read for the tree and the elements both,
and the chat gets back only the form it asked for. When the driver answers a
click as failed because it could not read back a stable AXSelected change,
hub reads the window again and names the rows that changed. It keeps the
driver's answer when the click named no row, such as a click by position,
when the click's read was a part read, when the new read fails, or when an
earlier step could have changed the window too. A step with no row counts
against every read of the window it names, of its app when it names no
window, and of every app when it names no pid. When the chat ends, it stops
the daemon and its whole process group and removes the folder, even when the
driver hangs.

The chat gets no tools when the part is off, on a machine that is not a Mac,
without cua-driver, with a version hub has not tested, with a block list or a
never list it cannot read, or when no app is reachable. The server still
answers, so Claude Code reports no failed server. The last three cases tell
the chat why in the server's instructions.

Every step check is a block the user turns on, and all start off. The server
reads the blocks at each call, so a block turned on or off reaches a running
chat at its next call. When that read fails, it keeps the last good one. The
force-quit block sets the manifest's terminate rule, so a change to it starts
the daemon again. On macOS older than 15 the shortcut block refuses key steps.

The daemon reaches every app with a bundle id at the top of the app folders,
plus the apps on the user's old computer-apps.json while its sha256
fingerprint holds, but no blocked app. Each app gets an entry by bundle id.
Each copy whose executable lies inside its own .app, and is not a blocked
app's executable, also gets an entry by executable, so a wrapper that links
into a terminal gets none. The scan runs at every call, so an app copied in or
deleted counts from the next call.

The daemon also reaches the processes of a reachable app. At each call it
reads the running apps from lsappinfo. A process whose executable lies inside
the app's folder belongs to the app, such as a nested helper app. A child of
such a process belongs to it too, when the child's executable lies inside an
.app bundle. Each of these processes gets an entry by executable. A process of
a blocked app, found by its bundle id or its folder, passes nothing on to its
children. A blocked app nested inside an allowed app, such as one on the
never list, is found by the bundle id of its running process and passes
nothing on either. The driver matches an entry by executable path. So when a
blocked app's process, or its child inside an .app bundle, runs the same
executable, no running process adds an entry for it. An installed app's own
executable keeps its entry. A child outside every .app bundle, such as a node
process under a terminal, gets no entry. When an app opens or quits the
manifest changes, so the daemon starts again at the next call.

The block list is hub's block-list.json here, which ships empty, minus the rows
the user lifted, plus the user's own blocks.
Both live in computer-blocked.json in hub's state folder, which the computer
block, unblock and reset commands write with a fingerprint. The user's own
computer-never.json blocks apps too. A launch_app of a blocked app is refused,
by bundle id or by name.

macOS runs each app's open-file window in a separate process and holds the
app responsible for it. The manifest lists that program by its path, so the
daemon reaches it but never opens or ends it. That one entry reaches the file
window of every app. So a call that names a file window's pid goes through
only when the chat reached its app under the current daemon. The chat reached
an app when it launched it, or when a call of a tool that takes a pid named one
of its windows and the driver answered. A call that names two different pids
reaches neither app. Window lists leave out the other file windows. step_check
checks the rows of a file window like those of any other window. When hub
cannot tell which app a process belongs to, the manifest leaves the file window
program out.
"""
import atexit
import collections
import contextlib
import hashlib
import json
import os
import platform
import plistlib
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata

HERE = os.path.dirname(os.path.realpath(__file__))
LIB = os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib")
for folder in (LIB, HERE):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import step_check  # noqa: E402

PART = "computer_control"
DRIVER_PATHS = ("/Applications/CuaDriver.app/Contents/MacOS/cua-driver",
                "~/Applications/CuaDriver.app/Contents/MacOS/cua-driver")
STATE_LIST = "computer-apps.json"
STATE_NEVER = "computer-never.json"
STATE_BLOCKED = "computer-blocked.json"
APP_FOLDERS = ("/Applications", "/System/Applications", "/System/Applications/Utilities", "~/Applications")
LSAPPINFO = "/usr/bin/lsappinfo"
LSAPPINFO_WAIT = 5  # seconds for the list of running apps
ASN = r"(ASN:0x[0-9a-fA-F]+-0x[0-9a-fA-F]+):"  # an app's id in the text of lsappinfo list
QUIET_ENV = {"CUA_DRIVER_RS_TELEMETRY_ENABLED": "false", "CUA_TELEMETRY_ENABLED": "false", "DO_NOT_TRACK": "1",
             "CUA_DRIVER_RS_UPDATE_CHECK": "false"}
START_WAIT = 15  # seconds for a new daemon to answer its status
STATUS_WAIT = 10  # seconds for one status command
STOP_WAIT = 5  # seconds for the stop command, and for each signal after it
MANIFEST_VERSION = 3
CALL_WAIT = 120  # seconds for one call
EXPIRY_GAP = 60  # a second expiry within this many seconds is refused
# The program that shows an app's open-file window. HUB_TEST_PANEL_SERVICE stands in for it in the scenarios.
PANEL_SERVICE = ("/System/Library/Frameworks/AppKit.framework/Versions/C/XPCServices/"
                 "com.apple.appkit.xpc.openAndSavePanelService.xpc/Contents/MacOS/"
                 "com.apple.appkit.xpc.openAndSavePanelService")
OTHER_APPS_PANEL = ("That file window belongs to another app, which this chat has not launched or read since the "
                    "computer tools last started. Use the file window of the app this chat works in.")
FILE_WINDOW_SCOPE = ("In a file window hub lets through only the steps the user approved: a read of the window, / or "
                     "Cmd-Shift-G to open the Go to the folder field, one full path that starts with / typed into "
                     "that field by its element_token, Return in that field or a click on its Go button, and a click "
                     "on Open only after that path was typed, or on Cancel, or Escape. Each of these three uses up the "
                     "typed path, so the next Open needs a path typed again. hub refuses every other step in "
                     "a file window, and every step but a read in a Save window. Read the whole file window first, with no "
                     "query, max_depth, max_elements or since. A window too big for a plain read clears only with a read that sets "
                     "full_output to true. Name the file window by its own pid.")
# What the daemon answers once its authorization context or its manifest's expires_after ran out.
EXPIRED = ("authorization context expired", "capability manifest expired")
BLOCKS = "computer_control.blocks."
# The read options that ask for a picture of the window. A read with none of them gets include_screenshot false.
PICTURE_OPTIONS = frozenset({"include_screenshot", "screenshot_format", "screenshot_quality", "screenshot_out_file",
                             "max_dimension", "max_image_dimension", "display_only"})


def read_text(name):
    with open(os.path.join(HERE, "text", name), encoding="utf-8") as handle:
        return handle.read().strip()


NOT_AROUND = read_text("not_around.md")
NO_APP = "No app is reachable."


def read_json(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as handle:
        return json.load(handle)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def valid_rows(rows):
    return isinstance(rows, list) and all(isinstance(row, dict) and isinstance(row.get("bundle_id"), str)
                                          and re.fullmatch(r"[A-Za-z0-9.-]+", row["bundle_id"]) for row in rows)


def listed_apps(path):
    """(data, apps) of a list file in the app list's shape, or (None, None) when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        apps = data["apps"]
        valid = valid_rows(apps)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, MemoryError):
        valid = False
    return (data, apps) if valid else (None, None)


def shipped_rows():
    """hub's own block list, read from the plugin at each call, so a row a later version ships reaches every user."""
    return read_json("block-list.json")["apps"]


def blocks_fingerprint(blocked, lifted):
    return fingerprint({"blocked": blocked, "lifted": lifted})


def user_blocks(state_folder):
    """(blocked, lifted, why not) of the user's computer-blocked.json: their own blocks, and the shipped rows they
    lifted. Both are empty while the file is not there."""
    path = os.path.join(state_folder, STATE_BLOCKED)
    if not os.path.lexists(path):
        return [], [], None
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        blocked, lifted = data["blocked"], data["lifted"]
        valid = valid_rows(blocked) and valid_rows(lifted)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, MemoryError):
        valid = False
    if not valid:
        return None, None, f"The block list in {path} cannot be read, so the computer tools stay off until it can."
    if data.get("fingerprint") != blocks_fingerprint(blocked, lifted):
        return None, None, (f"The block list in {path} does not match its fingerprint, so it was changed by hand or "
                            "broken. The computer tools stay off until the blocks and the fingerprint in that file "
                            "match, or the user runs computer reset.")
    return blocked, lifted, None


def own_never_list(state_folder):
    """({bundle id in lower case: name}, why not) from the user's own computer-never.json."""
    path = os.path.join(state_folder, STATE_NEVER)
    if not os.path.lexists(path):
        return {}, None
    _, apps = listed_apps(path)
    if apps is None:
        return None, f"The never list in {path} cannot be read, so the computer tools stay off until it can."
    return {app["bundle_id"].lower(): app.get("name") or app["bundle_id"] for app in apps}, None


def never_list(state_folder):
    """({bundle id in lower case: name}, why not) of every blocked app: hub's shipped rows but the ones the user
    lifted, the user's own blocks, and their never list."""
    blocked, lifted, why = user_blocks(state_folder)
    if why:
        return None, why
    own, why = own_never_list(state_folder)
    if own is None:
        return None, why
    gone = {row["bundle_id"].lower() for row in lifted}
    never = {row["bundle_id"].lower(): row["name"] for row in shipped_rows() if row["bundle_id"].lower() not in gone}
    never.update({row["bundle_id"].lower(): row.get("name") or row["bundle_id"] for row in blocked})
    return {**never, **own}, None


def blocked_refusal(name, state_folder):
    """The refusal of a launch of a blocked app, which says how the block comes off."""
    own, _ = own_never_list(state_folder)
    if own and name in own.values():
        return read_text("never_listed.md").format(name=name, path=os.path.join(state_folder, STATE_NEVER))
    return read_text("app_blocked.md").format(name=name, command=f"computer unblock {shlex.quote(name)}")


def never_named(never, arguments):
    """The never list's name for the app a launch_app call opens, by its bundle id, its name or the path of its
    .app, or None when the never list does not name it."""
    bundle = str(arguments.get("bundle_id") or "").lower()
    shown = os.path.basename(str(arguments.get("name") or "").rstrip("/"))
    shown = shown[:-len(".app")] if shown.lower().endswith(".app") else shown
    by_name = {str(app_name).lower(): app_name for app_name in never.values()}
    return never.get(bundle) or by_name.get(shown.lower())


def app_folders():
    test_folders = os.environ.get("HUB_TEST_APP_FOLDERS")
    return test_folders.split(os.pathsep) if test_folders else [os.path.expanduser(folder) for folder in APP_FOLDERS]


def app_info(app_path):
    """The app's Info.plist as a dict, or an empty dict when it cannot be read."""
    try:
        with open(os.path.join(app_path, "Contents", "Info.plist"), "rb") as handle:
            info = plistlib.load(handle)
    except Exception:
        # A broken file can raise an XML error, which is not a ValueError, and one bad app must not stop the server.
        return {}
    return info if isinstance(info, dict) else {}


def bundle_id(app_path, info=None):
    """The bundle id in the app's Info.plist, or None when it has no usable one."""
    found = (app_info(app_path) if info is None else info).get("CFBundleIdentifier")
    return found if isinstance(found, str) and re.fullmatch(r"[A-Za-z0-9.-]+", found) else None


def named_binary(app_path, info):
    """The real path of the executable the Info.plist names, or None when it names none."""
    name = info.get("CFBundleExecutable")
    if not isinstance(name, str) or not name or "/" in name or "\x00" in name or name in (".", ".."):
        return None
    return os.path.realpath(os.path.join(app_path, "Contents", "MacOS", name))


def installed_app(app_path):
    """{name, bundle_id, binary, inside, folder} of one .app, or None when it has no usable bundle id. inside says
    whether the real path of its executable lies inside the app's own folder, as a wrapper's link to another app's
    does not. folder is the real path of the .app."""
    info = app_info(app_path)
    bundle = bundle_id(app_path, info)
    if bundle is None:
        return None
    binary = named_binary(app_path, info)
    inside = bool(binary) and binary.startswith(os.path.realpath(app_path) + os.sep) and os.path.isfile(binary)
    return {"name": os.path.basename(app_path)[:-len(".app")], "bundle_id": bundle, "binary": binary,
            "inside": inside, "folder": os.path.realpath(app_path)}


def app_paths(folder):
    try:
        entries = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, entry) for entry in entries if entry.lower().endswith(".app")]


def installed_apps(folders):
    """Every app at the top of the app folders that has a usable bundle id, in folder order."""
    return [app for app in map(installed_app, (path for folder in folders for path in app_paths(folder))) if app]


def old_list_apps(state_folder):
    """The apps of the user's old computer-apps.json while its fingerprint holds, else none. Since every app in the
    app folders is reachable, the old list only adds apps that are elsewhere."""
    data, apps = listed_apps(os.path.join(state_folder, STATE_LIST))
    held = apps is not None and data.get("fingerprint") == fingerprint(apps)
    return [{"name": app.get("name") or app["bundle_id"], "bundle_id": app["bundle_id"], "binary": None,
             "inside": False, "folder": None} for app in apps] if held else []


def lsappinfo_field(entry, pattern):
    found = re.search(pattern, entry, re.MULTILINE)
    return found.group(1) if found else None


def lsappinfo_entry(entry):
    """(id, {pid, parent, bundle_id, executable}) of one app in the text of lsappinfo list, where parent is the id
    of the app that started it, also when macOS marks it as inferred, or None when the entry has no id or no pid."""
    app_id = lsappinfo_field(entry, r'\A".*" ' + ASN)
    pid = lsappinfo_field(entry, r"^[ \t]*pid = (\d+)")
    if app_id is None or pid is None:
        return None
    return app_id, {"pid": int(pid), "parent": lsappinfo_field(entry, r"^[ \t]*parentASN=.* " + ASN
                                                                 + r"(?:[ \t]+\(inferred\))?[ \t]*$"),
                    "bundle_id": lsappinfo_field(entry, r'^[ \t]*bundleID="(.*)"[ \t]*$'),
                    "executable": lsappinfo_field(entry, r'^[ \t]*executable path="(.*)"[ \t]*$')}


def parsed_lsappinfo(listing):
    """[{pid, parent, bundle_id, executable}] of each app in the text of lsappinfo list, in its order. parent is the
    pid of the app that started it, or None when that app is not in the list."""
    entries = [entry for entry in map(lsappinfo_entry, re.split(r"^ *\d+\) ", listing, flags=re.MULTILINE)[1:])
               if entry]
    pids = {app_id: row["pid"] for app_id, row in entries}
    return [{**row, "parent": pids.get(row["parent"])} for _, row in entries]


def usable_process(row):
    """The row with a bundle id that is a string or None, and the real path of its executable or None."""
    executable, bundle = row.get("executable"), row.get("bundle_id")
    usable = isinstance(executable, str) and executable.startswith("/") and "\x00" not in executable
    return {"pid": row["pid"], "parent": row.get("parent"), "bundle_id": bundle if isinstance(bundle, str) else None,
            "executable": os.path.realpath(executable) if usable else None}


def running_apps():
    """[{pid, parent, bundle_id, executable}] of the apps running now, read from lsappinfo at each call. lsappinfo
    lists the apps that registered with macOS. Tests name a JSON file of {pid: {bundle_id, executable, parent}} in
    HUB_TEST_RUNNING_APPS instead. When the list cannot be read it is empty, and only installed apps are reached."""
    test_table = os.environ.get("HUB_TEST_RUNNING_APPS")
    try:
        if test_table:
            with open(test_table, encoding="utf-8") as handle:
                rows = [{**row, "pid": int(pid)} for pid, row in json.load(handle).items()]
        else:
            done = subprocess.run([LSAPPINFO, "list"], capture_output=True, text=True, errors="replace",
                                  timeout=LSAPPINFO_WAIT)
            rows = parsed_lsappinfo(done.stdout) if done.returncode == 0 else []
        return [usable_process(row) for row in rows]
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError, TypeError):
        return []


def inside_folder(path, folder):
    return bool(path) and bool(folder) and path.startswith(folder + os.sep)


def in_a_bundle(path):
    """Whether the path lies inside an .app bundle's Contents folder, as a helper's or a game's executable does, and
    a node process's or a shell's does not."""
    return bool(path) and ".app/Contents/" in path


def app_folder(path):
    """The folder of the innermost .app bundle that holds the path, or None."""
    cut = path.rfind(".app/Contents/") if path else -1
    return path[:cut + len(".app")] if cut >= 0 else None


def chain_below(start, children, stop=()):
    """{pid: the start pid above it} for each start pid and every pid below it in children ({parent pid: [child
    pids]}). Each pid comes once, and no pid in stop comes at all."""
    found = {pid: pid for pid in start if pid not in stop}
    waiting = list(found)
    while waiting:
        pid = waiting.pop()
        for child in children.get(pid, ()):
            if child not in found and child not in stop:
                found[child] = found[pid]
                waiting.append(child)
    return found


def bundle_children(processes):
    """{parent pid: [child pids]} of the processes whose executable lies inside an .app bundle."""
    children = {}
    for process in processes:
        if in_a_bundle(process["executable"]):
            children.setdefault(process["parent"], []).append(process["pid"])
    return children


def owned_processes(running, allowed, never, blocked_folders):
    """({pid: bundle id in lower case of the reachable app the process belongs to}, {executables of blocked
    processes}). The roots are the processes with a reachable app's bundle id, or with their executable inside a
    reachable app's folder. A child of an owned process belongs to the same app when its executable lies inside an
    .app bundle, and so on down the chain. A process is blocked when its bundle id is blocked, or its executable lies
    inside a blocked app's folder or inside the .app of a running process with a blocked bundle id. That last case
    covers an app on the never list nested inside an allowed app. A blocked process belongs to no app and passes
    nothing on. Its children inside an .app bundle are blocked too, unless they are roots. The driver matches an
    entry by executable path, so the caller adds no entry for a running process that has a blocked process's
    executable. Otherwise the entry would reach the blocked one too. An installed app's own executable keeps its
    entry."""
    bundles = {app["bundle_id"].lower() for app in allowed}
    folders = [(app["folder"], app["bundle_id"].lower()) for app in allowed if app.get("folder")]

    def blocked_bundle(process):
        return (process["bundle_id"] or "").lower() in never

    shut_folders = [*blocked_folders, *filter(None, (app_folder(process["executable"]) for process in running
                                                     if blocked_bundle(process)))]

    def left_out(process):
        return blocked_bundle(process) or any(inside_folder(process["executable"], folder) for folder in shut_folders)

    def root_app(process):
        bundle = (process["bundle_id"] or "").lower()
        return bundle if bundle in bundles else next(
            (owner for folder, owner in folders if inside_folder(process["executable"], folder)), None)

    kept = [process for process in running if not left_out(process)]
    roots = {process["pid"]: root_app(process) for process in kept if root_app(process)}
    owners = {pid: roots[root] for pid, root in chain_below(roots, bundle_children(kept)).items()}
    executables = {process["pid"]: process["executable"] for process in running}
    blocked = chain_below([process["pid"] for process in running if left_out(process)], bundle_children(running),
                          stop=roots)
    return owners, {executables[pid] for pid in blocked if executables[pid]}


def reachable(installed, never, running=()):
    """The apps the daemon may reach, each {name, bundle_id, executables}, sorted by bundle id: every installed app
    and old-list app but the blocked ones, once per bundle id. An app's executables are the real paths of its copies'
    executables that lie inside their own .app and are no blocked app's executable, each path given once. They also
    hold the executables of the running processes that belong to the app, such as a nested helper app or a program
    it started, when their bundle id belongs to no reachable app and no blocked process runs the same
    executable."""
    blocked = [app for app in installed if app["bundle_id"].lower() in never]
    blocked_binaries = {app["binary"] for app in blocked if app["binary"]}
    allowed = [app for app in installed if app["bundle_id"].lower() not in never]
    bundles = sorted({app["bundle_id"].lower(): app for app in reversed(allowed)}.values(),
                     key=lambda app: app["bundle_id"].lower())
    paths = {app["binary"]: app["bundle_id"].lower() for app in reversed(allowed)
             if app["inside"] and app["binary"] not in blocked_binaries}
    owners, shut_out = owned_processes(running, allowed, never,
                                       [app["folder"] for app in blocked if app.get("folder")])
    reached = {app["bundle_id"].lower() for app in allowed}
    helpers = {process["executable"]: owners[process["pid"]] for process in running
               if process["pid"] in owners and process["executable"]
               and process["executable"] not in blocked_binaries | shut_out
               and (process["bundle_id"] or "").lower() not in reached}
    paths = {**helpers, **paths}
    return [{"name": app["name"], "bundle_id": app["bundle_id"],
             "executables": sorted(path for path, owner in paths.items() if owner == app["bundle_id"].lower())}
            for app in bundles]


def reachable_apps(state_folder):
    """(apps, never list, installed apps, why not) for the daemon, read again at each call."""
    never, why = never_list(state_folder)
    if never is None:
        return None, None, None, why
    installed = installed_apps(app_folders()) + old_list_apps(state_folder)
    return reachable(installed, never, running_apps()), never, installed, None


def resolved_launch(arguments, installed):
    """A launch_app call by name, the app's display name in any case or the path of its .app, as the same call by
    the app's bundle id, since the driver opens an app by name only through an entry by executable. A name that no
    installed app has passes on unchanged, and the driver refuses it."""
    if arguments.get("bundle_id") or not isinstance(arguments.get("name"), str):
        return arguments
    shown = os.path.basename(arguments["name"].rstrip("/"))
    shown = shown[:-len(".app")] if shown.lower().endswith(".app") else shown
    found = next((app for app in installed if app["name"].casefold() == shown.casefold()), None)
    if found is None:
        return arguments
    return {**{key: value for key, value in arguments.items() if key != "name"}, "bundle_id": found["bundle_id"]}


def part_flags():
    """hub's resolved flags for Claude Code. Raises when hub cannot read them."""
    from hub import resolve, uninstall
    return {} if uninstall.is_out() else resolve.current(os.getcwd())["tools"]["claude_code"]["flags"]


def part_runs(flags):
    return bool(flags.get(PART, {}).get("runs"))


def blocks_in(flags):
    """(the names of the blocks that are on, the user's words) from hub's resolved flags."""
    names = frozenset(flag_id[len(BLOCKS):] for flag_id, record in flags.items()
                      if flag_id.startswith(BLOCKS) and flag_id != BLOCKS + "words" and record.get("runs"))
    words = (flags.get(BLOCKS + "words") or {}).get("value")
    return names, tuple(words) if isinstance(words, list) and flags[BLOCKS + "words"].get("runs") else ()


def read_flags():
    """hub's resolved flags, or None when hub cannot read them, as with a settings file that does not parse."""
    try:
        return part_flags()
    except Exception:  # a broken hub gives no tools, never a failed server
        return None


def driver_path():
    paths = [os.environ["HUB_CUA_DRIVER"]] if os.environ.get("HUB_CUA_DRIVER") else DRIVER_PATHS
    return next((path for path in map(os.path.expanduser, paths) if os.access(path, os.X_OK)), None)


def driver_env():
    return {**os.environ, **QUIET_ENV}


def driver_version(driver):
    try:
        done = subprocess.run([driver, "--version"], env=driver_env(), capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (done.stdout.split() or [""])[-1]


OLDEST_MACOS = 15


def macos_major(version):
    """The major number of a macOS version such as "15.1", or 0 when it cannot be read."""
    head = str(version or "").split(".")[0]
    return int(head) if head.isascii() and head.isdigit() else 0


def readiness(flags):
    """(driver, apps, never list, why not). why not is None when the user has nothing to fix, as on Linux."""
    if (os.environ.get("HUB_TEST_SYSTEM") or platform.system()) != "Darwin" or not part_runs(flags or {}):
        return None, None, None, None
    driver = driver_path()
    if driver is None:
        return None, None, None, None
    tested = read_json("tested-driver.json")["version"]
    version = driver_version(driver)
    if version != tested:
        return None, None, None, (f"The installed cua-driver is {version or 'unreadable'}, and hub has tested only "
                                  f"{tested}. The computer tools stay off until they match.")
    apps, never, _, why = reachable_apps(state_folder())
    return (driver, apps, never, None) if apps else (None, None, None, why or NO_APP)


def state_folder():
    from hub import files
    return files.state_dir()


def old_macos_refusal():
    """Why key steps are refused on this Mac while the shortcut block is on, or None on macOS 15 or later."""
    macos = os.environ.get("HUB_TEST_MACOS_VERSION") or platform.mac_ver()[0]
    if macos_major(macos) >= OLDEST_MACOS:
        return None
    found = f"This Mac runs macOS {macos}" if macos else "hub could not read this Mac's macOS version"
    return (f"{found}. Before macOS {OLDEST_MACOS} the driver's keys to a background app can reach its menu "
            "shortcuts.")


def panel_service():
    """The real path of the program that shows open-file windows, or None when this Mac has none."""
    path = os.environ.get("HUB_TEST_PANEL_SERVICE") or PANEL_SERVICE
    return os.path.realpath(path) if os.path.isfile(path) else None


def process_facts(pid):
    """(executable path or None, the pid macOS holds responsible for it, or -1), or None when hub cannot look them
    up. HUB_TEST_PROCESSES names a JSON table of pid to executable and responsible pid, which stands in for the OS in
    the scenarios."""
    table_path = os.environ.get("HUB_TEST_PROCESSES")
    if table_path:
        try:
            with open(table_path) as handle:
                rows = json.load(handle)
        except (OSError, ValueError):
            return None
        row = (rows.get(str(pid)) if isinstance(rows, dict) else None) or {}
        return row.get("executable"), row.get("responsible", pid if row else -1)
    import ctypes
    try:
        system = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        system.proc_pidpath.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32)
        system.responsibility_get_pid_responsible_for_pid.argtypes = (ctypes.c_int,)
        system.responsibility_get_pid_responsible_for_pid.restype = ctypes.c_int
        buffer = ctypes.create_string_buffer(4096)
        size = system.proc_pidpath(pid, buffer, len(buffer))
        responsible = system.responsibility_get_pid_responsible_for_pid(pid)
    except (OSError, AttributeError, ctypes.ArgumentError):
        return None
    return (os.fsdecode(buffer.value) if size > 0 else None), responsible


def pid_number(value):
    """A pid as the driver reads it: a number, or a string of ASCII digits with an optional sign, as Rust's integer
    parse reads it after a trim. None for anything else."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    number = value.strip() if isinstance(value, str) else ""
    return int(number) if re.fullmatch(r"[+-]?[0-9]+", number) else None


def named_pids(arguments):
    """The pids a call names, at the top level and in its target."""
    target = arguments.get("target")
    named = (arguments.get("pid"), target.get("pid") if isinstance(target, dict) else None)
    return frozenset(pid for pid in map(pid_number, named) if pid is not None)


def panel_host(pid, panel):
    """The pid of the app whose file window runs at pid, or None when pid is no file window."""
    executable, responsible = (process_facts(pid) if panel else None) or (None, -1)
    return responsible if panel and executable == panel else None


def panel_entry(apps):
    """The manifest entry of the file window program, which the daemon reaches but never opens or ends. Empty when
    this Mac has no such program, an app already names it, or hub cannot tell which app a process belongs to, as
    then no call to a file window could be checked."""
    panel = panel_service()
    if panel is None or any(panel in app.get("executables", ()) for app in apps) or process_facts(os.getpid()) is None:
        return ""
    return f"    - executable: {json.dumps(panel)}\n      launch: false\n      windows: all\n      terminate: deny\n"


def manifest_text(apps, terminate="any"):
    """The manifest for the daemon. terminate is driver_launched while the force-quit block is on, else any. Each app
    has an entry by bundle id, which opens it and reaches its windows, and one entry by executable per path, which
    kill_app needs. The two kinds never share a pair of bundle id and executable, which the driver refuses. The file
    window program comes last."""
    by_bundle = "".join(f"    - bundle_id: {app['bundle_id']}\n      launch: true\n      windows: all\n"
                        f"      terminate: {terminate}\n" for app in apps)
    by_path = "".join(f"    - executable: {json.dumps(path)}\n      launch: false\n      windows: all\n"
                      f"      terminate: {terminate}\n" for app in apps for path in app.get("executables", ()))
    entries = by_bundle + by_path + panel_entry(apps)
    tools = "".join(f"    - {tool['name']}\n" for tool in read_json("tested-driver.json")["tools"])
    return (f"version: {MANIFEST_VERSION}\nexpires_after: 1h\nidle_timeout: 20m\n\nallow:\n  tools:\n{tools}\n"
            f"resources:\n  apps:\n{entries}\n  desktop:\n    display: false\n")


def manifest_fingerprint(data):
    """The fingerprint cua-driver shows in its status for a manifest with these bytes.

    The driver hashes a prefix with the manifest's version, then the file
    (cua-driver-core, session_manifest.rs, load_manifest)."""
    return hashlib.sha256(f"cua-driver-capability-manifest-v{MANIFEST_VERSION}\0".encode() + data).hexdigest()


def status_problem(text, expected_fingerprint):
    """Why the daemon's status does not show the limit hub asked for, or None."""
    if not re.search(r"permission mode: bounded\b", text):
        return "The started cua-driver daemon is not bounded, so it was stopped."
    if not re.search(r"capability manifest: configured=true, approved_at_startup=true, valid=true", text):
        return "The started cua-driver daemon has no approved app list, so it was stopped."
    found = re.search(r"capability manifest sha256: ([0-9a-f]{64})", text)
    if not found or found.group(1) != expected_fingerprint:
        return "The started cua-driver daemon names a different app list from the one hub wrote, so hub stopped it."
    return None


class Daemon:
    """One bounded daemon and the MCP connection to it."""

    def __init__(self, driver, apps, terminate="any"):
        self.driver, self.apps, self.terminate = driver, apps, terminate
        self.folder = self.process = self.proxy = None
        self.lines = queue.Queue()
        self.next_id = 0

    def start(self):
        """Start the daemon and check it. Return why that failed, or None. After a failure nothing is left running."""
        try:
            problem = self.start_and_check()
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            problem = f"The cua-driver daemon could not start ({type(error).__name__})."
        except BaseException:  # such as the exit a SIGTERM raises, which must not leave the daemon running
            self.stop()
            raise
        if problem:
            self.stop()
        return problem

    def start_and_check(self):
        self.folder = tempfile.mkdtemp(prefix="hub-computer-")
        manifest = os.path.join(self.folder, "apps.yaml")
        data = manifest_text(self.apps, self.terminate).encode("utf-8")
        with open(manifest, "wb") as handle:
            handle.write(data)
        self.socket = os.path.join(self.folder, "driver.sock")
        self.process = subprocess.Popen(
            [self.driver, "serve", "--permission-mode", "bounded", "--capability-manifest", manifest,
             "--approve-capability-manifest", "--no-overlay", "--no-automation-prompts", "--no-permissions-gate",
             "--socket", self.socket, "--pid-file", os.path.join(self.folder, "driver.pid")],
            env=driver_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True)
        text = self.wait_for_status()
        if text is None:
            return "The cua-driver daemon did not start."
        problem = status_problem(text, manifest_fingerprint(data))
        if problem:
            return problem
        self.proxy = subprocess.Popen([self.driver, "mcp", "--socket", self.socket], env=driver_env(),
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      text=True)
        threading.Thread(target=self.read_proxy, args=(self.proxy, self.lines), daemon=True).start()
        if self.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                   "clientInfo": {"name": "hub-computer", "version": "1"}}) is None:
            return "The cua-driver daemon did not answer."
        self.proxy.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        self.proxy.stdin.flush()
        return None

    def wait_for_status(self):
        deadline = time.monotonic() + START_WAIT
        while time.monotonic() < deadline and self.process.poll() is None:
            try:
                done = subprocess.run([self.driver, "status", "--socket", self.socket], env=driver_env(),
                                      capture_output=True, text=True,
                                      timeout=max(1, min(STATUS_WAIT, deadline - time.monotonic())))
            except subprocess.TimeoutExpired:
                continue
            if done.returncode == 0:
                return done.stdout
            time.sleep(0.1)
        return None

    @staticmethod
    def read_proxy(proxy, lines):
        for line in proxy.stdout:
            lines.put(line)
        lines.put(None)

    def ask(self, method, params):
        """The result of one request to the daemon, or None when it did not answer."""
        if self.proxy is None or self.proxy.poll() is not None or self.process.poll() is not None:
            return None
        self.next_id += 1
        self.proxy.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method,
                                           "params": params}) + "\n")
        self.proxy.stdin.flush()
        deadline = time.monotonic() + CALL_WAIT
        while time.monotonic() < deadline:
            try:
                line = self.lines.get(timeout=max(0.1, deadline - time.monotonic()))
            except queue.Empty:
                return None
            if line is None:
                return None
            message = json.loads(line)
            if message.get("id") == self.next_id:
                return message.get("result", {"content": [{"type": "text", "text": json.dumps(
                    message.get("error"))}], "isError": True})
        return None

    def stop(self):
        with sigterm_waits():
            self.stop_all()

    def stop_all(self):
        try:
            if self.proxy is not None:
                proxy, self.proxy = self.proxy, None
                try:
                    proxy.stdin.close()
                    proxy.wait(timeout=STOP_WAIT)
                except (OSError, subprocess.SubprocessError):
                    proxy.kill()
            if self.process is not None:
                process, self.process = self.process, None
                self.stop_daemon(process)
        finally:
            if self.folder:
                shutil.rmtree(self.folder, ignore_errors=True)
                self.folder = None

    def stop_daemon(self, process):
        """Stop the daemon with the driver's stop command, then with signals to its process group.

        On a Mac, serve starts the real daemon as a child in the same process
        group and waits for it (cua-driver, responsibility.rs). A signal to
        serve alone would leave the daemon running."""
        try:
            stopped = subprocess.run([self.driver, "stop", "--socket", self.socket], env=driver_env(),
                                     capture_output=True, timeout=STOP_WAIT).returncode == 0
            if stopped:
                process.wait(timeout=2 * STOP_WAIT)
                if not group_alive(process.pid):
                    return
        except (OSError, subprocess.SubprocessError):
            pass
        for signal_number in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(process.pid, signal_number)
            except OSError:
                return  # the group has ended
            deadline = time.monotonic() + STOP_WAIT
            while time.monotonic() < deadline:
                if process.poll() is not None and not group_alive(process.pid):
                    return
                time.sleep(0.1)


@contextlib.contextmanager
def sigterm_waits():
    """Holds a SIGTERM back until the block ends, then sends it again, so it can not cut a stop short.

    Claude Code may end the server with SIGTERM while it stops the daemon. The
    exit that SIGTERM raises would end the stop half way and leave the daemon
    running."""
    asked = []
    try:
        before = signal.signal(signal.SIGTERM, lambda *_: asked.append(True))
    except ValueError:  # not the main thread, where no handler can be set
        yield
        return
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_DFL if before is None else before)
        if asked:
            os.kill(os.getpid(), signal.SIGTERM)


def group_alive(group):
    try:
        os.killpg(group, 0)
    except OSError:
        return False
    return True


def text_first(name, arguments):
    """The arguments of a window read that names no picture option, with include_screenshot false.

    The driver takes a picture at every read by default, and Claude Code keeps each picture a tool returns on disk
    with the chat, so a read of a private window would leave its picture there. A read that asks for a picture, or
    one with include_accessibility_tree false, which must return one, goes on as the chat wrote it."""
    if name != "get_window_state" or PICTURE_OPTIONS & arguments.keys():
        return arguments
    if arguments.get("include_accessibility_tree") is False:
        return arguments
    return {**arguments, "include_screenshot": False}


def listed_tools(tools):
    """The tested tools as a chat sees them: the window read says, in its description and on include_screenshot,
    that it returns text only unless the call asks for a picture."""
    line = read_text("picture_on_ask.md")

    def listed(tool):
        properties = tool["inputSchema"].get("properties") or {}
        if tool["name"] != "get_window_state" or "include_screenshot" not in properties:
            return tool
        option = {**properties["include_screenshot"], "description": line}
        schema = {**tool["inputSchema"], "properties": {**properties, "include_screenshot": option}}
        return {**tool, "description": f"{line} {tool['description']}", "inputSchema": schema}

    return [listed(tool) for tool in tools]


def refused(reason):
    return {"content": [{"type": "text", "text": f"hub refused this step. {reason} {NOT_AROUND}"}], "isError": True}


def refused_by_driver(result):
    """The daemon's own refusal, such as an app outside the list, with hub's note added."""
    content = result.get("content") or []
    said = " ".join(item.get("text", "") for item in content)
    status = (result.get("structuredContent") or {}).get("status")
    if result.get("isError") and (status == "refused" or "outside the capability manifest" in said):
        return dict(result, content=[*content, {"type": "text", "text": NOT_AROUND}])
    return result


def pid_tools():
    """The names of the tested tools whose schema lists pid. Other tools, such as start_session, take extra fields, so
    a pid in them names no app."""
    return frozenset(tool["name"] for tool in read_json("tested-driver.json")["tools"]
                     if "pid" in (tool["inputSchema"].get("properties") or {}))


def reached_pids(name, arguments, result, panel):
    """The pids a call that the driver answered shows the chat working in: the app a launch opened, or the pids the
    call named that are no file window, when its tool takes a pid. A failed call, and a kill_app, which ends its app,
    show none. Nor does a call that names two different pids, as the driver may have checked only one of them."""
    if result.get("isError") or name == "kill_app":
        return frozenset()
    if name == "launch_app":
        pid = pid_number((result.get("structuredContent") or {}).get("pid"))
        return frozenset() if pid is None else frozenset({pid})
    pids = named_pids(arguments)
    if name not in pid_tools() or len(pids) > 1:
        return frozenset()
    return frozenset(pid for pid in pids if panel_host(pid, panel) is None)


def other_apps_panel(pid, panel, reached):
    """Whether pid is the file window of an app outside reached."""
    host = panel_host(pid, panel)
    return host is not None and host not in reached


def without_other_panels(result, panel, reached):
    """A list_windows answer without the rows, and the lines of its text, of other apps' file windows."""
    content = result.get("structuredContent") or {}
    rows = content.get("windows")
    if result.get("isError") or not isinstance(rows, list):
        return result
    hidden = [isinstance(row, dict) and other_apps_panel(pid_number(row.get("pid")), panel, reached) for row in rows]
    if not any(hidden):
        return result
    hidden_ids = {str(row.get("window_id")) for row, hide in zip(rows, hidden) if hide}

    def shows_hidden(line):
        return any(re.search(rf"\b{re.escape(window)}\b", line) for window in hidden_ids)

    texts = [dict(item, text="\n".join(line for line in item["text"].split("\n") if not shows_hidden(line)))
             if item.get("type") == "text" and isinstance(item.get("text"), str) else item
             for item in result.get("content") or []]
    kept = [row for row, hide in zip(rows, hidden) if not hide]
    return dict(result, content=texts, structuredContent=dict(content, windows=kept))


def force_quit_refused(result):
    """The driver's refusal of kill_app on an app it did not launch, with the line that names the force-quit block.
    Any other answer, such as a pid that has already ended, passes on as the driver's own."""
    if not (result.get("isError") and (result.get("structuredContent") or {}).get("status") == "refused"):
        return result
    lines = [step_check.blocked("", "force_quit"), read_text("quit_by_menu.md")]
    return dict(result, content=[*(result.get("content") or []), *({"type": "text", "text": line} for line in lines)])


# What the driver answers when it sent a press but could not read back a stable AXSelected change.
UNCONFIRMED_CLICK = "did not produce a stable AXSelected transition"


def said_text(result):
    return " ".join(item.get("text", "") for item in result.get("content") or [] if item.get("type") == "text")


def as_asked(asked, result):
    """A window read with only the tree form the chat asked for. hub asks the driver for the tree and the elements
    both, since only the elements mark a password field. Once hub has checked them, a read that asked for no form or
    for markdown keeps the tree, and a read for the elements keeps the elements. A read for both, or in full, keeps
    both."""
    content = result.get("structuredContent")
    wanted = "both" if asked.get("full_output") is True else asked.get("tree_format", "markdown")
    if not isinstance(content, dict) or wanted not in ("markdown", "elements"):
        return result
    dropped = "elements" if wanted == "markdown" else "tree_markdown"
    if wanted == "elements" and "elements" not in content:
        return result
    kept = {key: value for key, value in content.items() if key != dropped}
    return dict(result, structuredContent={**kept, "tree_format": wanted} if "tree_format" in content else kept)


def unconfirmed_click(name, result):
    """Whether the driver answered a press as failed only because it could not confirm it."""
    return name in step_check.PRESSES and result.get("isError") is True and UNCONFIRMED_CLICK in said_text(result)


def step_snapshot(arguments):
    """The snapshot_id of the read a step's element_token came from, or None for a step with no row."""
    found = step_check.TOKEN.match(str(arguments.get("element_token") or ""))
    return found.group(1) if found else None


def reads_reached(windows, arguments):
    """The snapshot_ids of the remembered reads whose window a step may have changed. A step on a row reaches the read
    its row came from. A step with no row reaches the read of the window its pid and window_id name, at the top level
    or in its target. With no window_id it reaches every read of its pid, since the driver sends it to whichever
    window of the app is in front, and with no pid either it reaches every read."""
    snapshot = step_snapshot(arguments)
    if snapshot:
        return frozenset({snapshot})
    target = arguments.get("target") if isinstance(arguments.get("target"), dict) else {}
    pid, window_id = (next((place[field] for place in (arguments, target) if place.get(field) is not None), None)
                      for field in ("pid", "window_id"))
    if window_id is not None:
        named = {"pid": pid, "window_id": window_id}
        return frozenset(snapshot for snapshot, window in windows.items()
                         if step_check.names_window(window["key"], named))
    return frozenset(snapshot for snapshot, window in windows.items() if pid is None or window["key"][0] == pid)


def read_again(window, full):
    """The arguments of a text read of a remembered window, with the elements hub checks, and in full when the
    earlier read was."""
    pid, window_id = window["key"]
    read = {"pid": pid, "window_id": window_id, "include_screenshot": False, "tree_format": "both"}
    return {**read, "full_output": True} if full else read


# A row's number in a read's tree, which a new read can give to another row.
ROW_NUMBER = re.compile(r"^\s*-\s*(\[\d+\]\s*)?")
# A row that can change with no step at all, such as a clock time or a progress or busy indicator.
LIVE_ROW = re.compile(r"\b\d{1,2}:\d{2}\b|^AX(ProgressIndicator|BusyIndicator)\b")
SHOWN_ROWS = 6


def tree_rows(tree):
    return collections.Counter(ROW_NUMBER.sub("", line).strip() for line in tree.splitlines() if line.strip())


def changed_rows(before, after):
    """The rows of the new tree that the earlier one did not have, then the earlier rows that are gone, each without
    its row number."""
    old, new = tree_rows(before), tree_rows(after)
    return [*(new - old).elements(), *("gone: " + row for row in (old - new).elements())]


def may_be_live(row):
    return LIVE_ROW.search(row.removeprefix("gone: ")) is not None


def listed(rows):
    more = len(rows) - SHOWN_ROWS
    return "; ".join(rows[:SHOWN_ROWS]) + (f"; and {more} more" if more > 0 else "")


def click_after_read(click, read, changed):
    """The answer to an unconfirmed click once hub read its window again, with the new read's rows and the driver's
    words. It reads as done when a row changed that does not change on its own, and names those rows. It reads as
    failed when nothing changed, or only rows such as a clock, which it names."""
    content = read.get("structuredContent") or {}
    shown = [row for row in changed if not may_be_live(row)]
    name = "click_changed.md" if shown else "click_live_rows.md" if changed else "click_unchanged.md"
    line = read_text(name).format(rows=listed(shown or changed), snapshot=content.get("snapshot_id"),
                                  said=said_text(click))
    texts = [item for item in read.get("content") or [] if item.get("type") == "text"]
    driver_content = {"click": click["structuredContent"]} if click.get("structuredContent") else {}
    answer = {"content": [{"type": "text", "text": line}, *texts],
              "structuredContent": {**content, **driver_content, "window_changed": bool(shown)}}
    return answer if shown else {**answer, "isError": True}


FILE_WINDOW_READS = {"get_window_state", "list_windows", "zoom", "verify_state"}
# The calls that act on no window, so they change no read.
WINDOWLESS = FILE_WINDOW_READS | {"check_permissions", "get_session", "start_session", "end_session"}
STEP_FIELDS = {"element_token", "pid", "window_id", "session", "post_action_wait", "ui_tree_revision",
               "delivery_mode"}
FIELDS_OF = {"click": {"button", "action", "count"}, "press_key": {"key", "modifiers"}, "hotkey": {"keys"},
             "type_text": {"text"}}
PRESS_DEFAULTS = {"button": "left", "action": "press", "count": 1}
NOT_IN_A_PATH = set("*?[]")
PART_READ_OPTIONS = ("query", "max_depth", "max_elements", "since")


def file_window_pids(arguments, windows, panel_windows, panel):
    """The pids of the file windows a call lands in: a pid it names, the window of its row, or a window_id that a list
    or a read showed as a file window."""
    target = arguments.get("target")
    window_ids = (arguments.get("window_id"), target.get("window_id") if isinstance(target, dict) else None)
    found = step_check.TOKEN.match(str(arguments.get("element_token") or ""))
    token_window = windows.get(found.group(1)) if found else None
    candidates = {*named_pids(arguments), *([token_window["key"][0]] if token_window else [])}
    by_id = {panel_windows[number] for number in map(pid_number, window_ids) if number in panel_windows}
    return frozenset(pid for pid in candidates if panel_host(pid, panel) is not None) | by_id


def panel_windows_in(result, panel):
    """window_id to pid of each file window a list_windows or get_window_state answer shows."""
    content = (result or {}).get("structuredContent") or {}
    rows = content.get("windows") if isinstance(content.get("windows"), list) else [content]
    pairs = ((pid_number(row.get("window_id")), pid_number(row.get("pid"))) for row in rows if isinstance(row, dict))
    return {window: pid for window, pid in pairs if window is not None and panel_host(pid, panel) is not None}


def part_reads_after(part_reads, arguments, result, rows_replaced):
    """The windows hub knows only from a part read, after one more read. A read with query, max_depth, max_elements
    or since, or one the driver cut short, marks its window, because the rows it left out can hold a Save button. A
    whole read that brings new rows clears the mark."""
    content = (result or {}).get("structuredContent") or {}
    key = (content.get("pid"), content.get("window_id"))
    if content.get("truncated") is True or any(arguments.get(option) is not None for option in PART_READ_OPTIONS):
        return part_reads | {key}
    return part_reads - {key} if rows_replaced else part_reads


def titled(row, *titles):
    return row["role"] == "AXButton" and step_check.comparable(row["title"]) in titles


def is_path_field(row):
    """The Go to the folder field: a text field in the sheet the file window shows for it."""
    return row["role"] in ("AXTextField", "AXComboBox") and row.get("in_sheet", False)


def one_full_path(text):
    """Whether text is one full path: it starts with /, and has no line break, control character or glob."""
    return (isinstance(text, str) and text.startswith("/") and not NOT_IN_A_PATH & set(text)
            and not any(unicodedata.category(letter) in ("Cc", "Zl", "Zp") for letter in text))


def plain_key(name, arguments):
    """(key, modifiers) of a key step as the driver reads them, or None."""
    found = step_check.key_and_modifiers(name, arguments)
    if not found:
        return None
    names = frozenset(step_check.SHORTCUT_MODIFIERS.get(step_check.ascii_lower(str(modifier)))
                      for modifier in found[1])
    return step_check.driver_key_name(found[0]), names


def step_worked(result):
    """Whether the driver did the step. It reports a failed one with isError, or with the effect "refused"."""
    return not result.get("isError") and (result.get("structuredContent") or {}).get("effect") != "refused"


def file_window_step(name, arguments, window, typed):
    """Whether a step that is no read stays in the approved scope of an open-file window: (allowed, typed after it).
    window is hub's memory of the window the step lands in, and typed says whether a path went into its Go to the
    folder field since that field was last opened."""
    extra = set(arguments) - STEP_FIELDS - FIELDS_OF.get(name, set())
    if window is None or extra or step_check.comparable(arguments.get("delivery_mode")) == "foreground":
        return False, typed
    rows = window["rows"].values()
    if not any(titled(row, "open") for row in rows) or any(titled(row, "save") for row in rows):
        return False, typed
    found = step_check.TOKEN.match(str(arguments.get("element_token") or ""))
    row = window["rows"].get(int(found.group(2))) if found else None
    if name == "click":
        defaults = all(arguments.get(key, value) == value for key, value in PRESS_DEFAULTS.items())
        button = row and (titled(row, "cancel") or (titled(row, "open") and typed)
                          or (titled(row, "go") and row["in_sheet"]))
        return bool(defaults and button), typed and not (row and titled(row, "open", "cancel"))
    if name == "type_text":
        text = arguments.get("text")
        return bool(row and is_path_field(row) and not typed and one_full_path(text) and os.path.isfile(text)), True
    key = plain_key(name, arguments)
    opens_field = key in (("/", frozenset()), ("g", frozenset({"cmd", "shift"})))
    if name not in step_check.KEYS or key is None or step_check.modifier_refusal(name, arguments) is not None:
        return False, typed
    if opens_field:
        return not (row and row["role"] in ("AXTextField", "AXComboBox", "AXTextArea")), False
    if key[0] in ("return", "enter") and not key[1]:
        return bool(row and is_path_field(row)), typed
    return key[0] in ("escape", "esc") and not key[1], False


class Server:
    def __init__(self):
        flags = read_flags()
        self.blocks, self.words = blocks_in(flags or {})
        self.driver, self.apps, self.never, self.why_not = readiness(flags)
        self.tools = listed_tools(read_json("tested-driver.json")["tools"]) if self.driver else []
        self.schemas = {tool["name"]: tool["inputSchema"] for tool in self.tools}
        self.daemon = None
        self.terminate = None
        self.found = None  # the reachable apps read at the start of the current call
        self.windows = {}
        self.secret_windows = set()  # kept when the daemon starts again and the rows of its reads are gone
        self.reached = frozenset()  # the pids of the apps this chat works in, under the current daemon
        self.last_expiry = None
        self.panel_windows = {}  # window_id to pid of each file window a list or a read showed
        self.typed_paths = frozenset()  # the file windows whose Go to the folder field got a path since it opened
        self.part_reads = frozenset()  # the windows hub read only in part, so their rows may miss a Save button
        self.full_reads = frozenset()  # the windows whose last read with rows was a full_output read
        self.used_reads = frozenset()  # the snapshot_ids a step has acted on since their read

    def instructions(self):
        if self.driver:
            names = list(dict.fromkeys(str(name) for name in self.never.values()))
            return read_text("instructions.md").format(blocked=", ".join(names) or "none")
        return f"The computer tools are off. {self.why_not}" if self.why_not else None

    def answer(self, message):
        method, params = message.get("method"), message.get("params") or {}
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                      "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": "hub-computer", "version": "1"}}
            text = self.instructions()
            return dict(result, instructions=text) if text else result
        if method == "tools/list":
            return {"tools": self.tools}
        if method == "tools/call":
            return self.call(params.get("name"), params.get("arguments") or {})
        return {} if method == "ping" else None

    def call(self, name, arguments):
        if not self.driver:
            return refused("The computer tools are off. " + (self.why_not or ""))
        flags = read_flags()
        if flags is not None:  # a failed read keeps the last good one
            self.blocks, self.words = blocks_in(flags)
        reason = step_check.refusal(self.windows, name, arguments, self.schemas, self.secret_windows,
                                    self.blocks, self.words)
        if not reason and "shortcuts" in self.blocks and name in step_check.KEYS and old_macos_refusal():
            reason = step_check.blocked(old_macos_refusal(), "shortcuts")
        if reason:
            return refused(reason)
        self.found = reachable_apps(state_folder())
        _, never, installed, _ = self.found
        if name == "launch_app" and installed is not None:
            arguments = resolved_launch(arguments, installed)
        barred = never_named(never if never is not None else self.never, arguments) if name == "launch_app" else None
        if barred:
            return refused(blocked_refusal(barred, state_folder()))
        asked = arguments
        arguments = step_check.with_elements(name, text_first(name, arguments), self.windows)
        why = self.ensure_daemon()
        if why:
            return refused(why)
        panel = panel_service()
        if any(other_apps_panel(pid, panel, self.reached) for pid in named_pids(arguments)):
            return refused(OTHER_APPS_PANEL)
        in_file_window = file_window_pids(arguments, self.windows, self.panel_windows, panel)
        if in_file_window:
            allowed, typed_change = self.file_window_check(name, arguments, in_file_window)
            if not allowed:
                return refused(FILE_WINDOW_SCOPE)
        acted_on = frozenset() if name in WINDOWLESS else reads_reached(self.windows, arguments)
        result, why = self.relay(name, arguments)
        if why:
            return refused(why)
        read_used = step_snapshot(arguments) in self.used_reads
        self.used_reads = self.used_reads | acted_on
        if in_file_window and typed_change and step_worked(result):
            self.typed_paths = typed_change(self.typed_paths)
        self.panel_windows = {**self.panel_windows, **panel_windows_in(result, panel)}
        self.reached = self.reached | reached_pids(name, arguments, result, panel)
        if name == "list_windows":
            result = without_other_panels(result, panel, self.reached)
        if name == "get_window_state":
            self.remember_read(arguments, result)
            result = as_asked(asked, result)
        if unconfirmed_click(name, result):
            result = self.click_checked(arguments, result, read_used)
        if name == "kill_app" and self.terminate == "driver_launched":
            result = force_quit_refused(result)
        return refused_by_driver(result)

    def file_window_check(self, name, arguments, panel_pids):
        """(allowed, a change to typed_paths or None) for a call that lands in a file window. It must name that window's
        own pid and no other. A read goes through, and any other step only in an open-file window this server read."""
        if named_pids(arguments) != panel_pids or len(panel_pids) != 1:
            return False, None
        if name in FILE_WINDOW_READS:
            return True, None
        found = step_check.TOKEN.match(str(arguments.get("element_token") or ""))
        window = self.windows.get(found.group(1)) if found else step_check.window_of(self.windows, arguments)
        if window is None or window["key"][0] not in panel_pids or window["key"] in self.part_reads:
            return False, None
        allowed, typed = file_window_step(name, arguments, window, window["key"] in self.typed_paths)
        return allowed, lambda typed_paths: typed_paths | {window["key"]} if typed else typed_paths - {window["key"]}

    def relay(self, name, arguments):
        """(result, why not) of one call through the daemon, starting it again once when its time ran out."""
        why = self.ensure_daemon()
        if why:
            return None, why
        result = self.daemon.ask("tools/call", {"name": name, "arguments": arguments})
        if result is None:
            self.stop()
            return None, "The cua-driver daemon stopped answering, so it was stopped."
        if not (result.get("isError") and any(reply in json.dumps(result) for reply in EXPIRED)):
            return result, None
        now = time.monotonic()
        if self.last_expiry is not None and now - self.last_expiry < EXPIRY_GAP:
            return None, "The daemon's time ran out twice within a minute, so hub did not start it again."
        self.last_expiry = now
        self.stop()
        return self.relay(name, arguments)

    def ensure_daemon(self):
        """Why the call can not go through, or None. A change to the reachable apps since the daemon started, such as
        an app copied into an app folder or a block, starts it again."""
        apps, _, _, why = self.found or reachable_apps(state_folder())
        if not apps:
            self.stop()
            return why or NO_APP
        terminate = "driver_launched" if "force_quit" in self.blocks else "any"
        if self.daemon is not None and manifest_text(apps, terminate) == manifest_text(self.apps, self.terminate):
            return None
        self.stop()
        self.apps, self.terminate = apps, terminate
        # Held before it starts, so a stop at exit reaches a daemon that a SIGTERM caught half started.
        self.daemon = Daemon(self.driver, self.apps, self.terminate)
        why = self.daemon.start()
        if why is None:
            self.windows, self.reached = {}, frozenset()
        else:
            self.daemon = None
        return why

    def stop(self):
        with sigterm_waits():
            if self.daemon is not None:
                daemon, self.daemon = self.daemon, None
                daemon.stop()

    def remember_read(self, arguments, result):
        windows = step_check.remember(self.windows, result)
        self.part_reads = part_reads_after(self.part_reads, arguments, result, windows is not self.windows)
        if windows is not self.windows:
            content = result["structuredContent"]
            key = (content.get("pid"), content.get("window_id"))
            full = arguments.get("full_output") is True
            self.full_reads = self.full_reads | {key} if full else self.full_reads - {key}
            self.used_reads = self.used_reads - {content["snapshot_id"]}
        self.windows = windows
        self.secret_windows |= step_check.secret_windows(self.windows)

    def click_checked(self, arguments, click, read_used):
        """An unconfirmed click, checked by reading its window again and comparing the rows. The driver's answer stays
        when the click named no row, such as a click by position, since a text read would take away the picture the
        next click by position needs. It stays too when hub never read the window or read only part of it, when an
        earlier step could have changed the window since that read, or when the new read failed."""
        window = self.windows.get(step_snapshot(arguments))
        if (read_used or window is None or not isinstance(window.get("tree"), str)
                or window["key"] in self.part_reads):
            return click
        full = window["key"] in self.full_reads
        read_arguments = read_again(window, full)
        read, why = self.relay("get_window_state", read_arguments)
        tree = ((read or {}).get("structuredContent") or {}).get("tree_markdown")
        if why or read.get("isError") or not isinstance(tree, str):
            return click
        self.remember_read(read_arguments, read)
        shown = as_asked({"full_output": True} if full else {}, read)
        return click_after_read(click, shown, changed_rows(window["tree"], tree))


def main():
    server = Server()
    atexit.register(server.stop)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict) or "id" not in message:
            continue
        result = server.answer(message)
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        reply.update({"result": result} if result is not None else
                     {"error": {"code": -32601, "message": f"no method {message.get('method')}"}})
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()
    server.stop()


if __name__ == "__main__":
    main()

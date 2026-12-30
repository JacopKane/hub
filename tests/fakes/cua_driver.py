#!/usr/bin/env python3
"""A stand-in for the cua-driver program, for the computer part's scenarios.

It speaks the commands hub's launcher uses: --version, serve, status, mcp, stop
and telemetry status. It never reaches a real window or app.

serve records its arguments and the telemetry settings of its environment in
$FAKE_CUA_DIR/serve.jsonl, listens on its --socket, and stays up until stop or
SIGTERM. Then it removes the socket. Its state file in $FAKE_CUA_DIR holds its
pid, permission mode and the fingerprint of its manifest, which status prints.
The fingerprint matches the real driver's, the sha256 of
"cua-driver-capability-manifest-v<version>\0" followed by the file's bytes.

serve refuses to start on a manifest whose app entries repeat a pair of
bundle id and executable, in the real driver's words (cua-driver-core
session_manifest.rs, 1323-1326 at cua-driver-rs-v0.79.3).

The made-up processes it knows are in the JSON file $FAKE_CUA_APPS, a table of
pid to the bundle id and the executable path the OS would attest for it. It is
read at each call, so an app a scenario adds mid-chat is known at once. Without
it, only Calculator and TextEdit run, at the pids of the real reads. A row may
also give the process's name, the pid macOS holds responsible for it (its own
pid when left out), its windows, each a window_id and a title, and the fixture
its window read answers with, such as open_panel for an app's file window.
list_windows answers with those windows in the shape tested-driver.json gives:
by pid, the windows of that pid and of the processes it is responsible for, as
the file window an app opens runs in a process of its own; without a pid, the
windows of every process the manifest grants, filtered by app name. hub's skill
says the real daemon refuses a list without a pid. The fake answers one, so a
scenario can show that hub still drops another app's file window from a list.

mcp --socket S answers MCP calls on stdin from the real window reads in
tests/fixtures/computer_control, and records each call in calls.jsonl, keys and
clicks in the foreground included. A call outside the manifest the daemon was
started with is refused the way the real daemon refuses it, following the
driver's source at cua-driver-rs-v0.79.3:
- launch_app by bundle_id needs an entry with that bundle id and launch: true.
  By name or path it needs an entry whose executable is that same absolute path,
  so a launch by an app's name is always refused (session_manifest.rs 180-240).
- A read, a click or a key on a pid goes through when an entry's bundle id is
  the pid's, or an entry's executable is the pid's executable path. A window
  needs an entry with windows: all, the default (394-397, 411-417, 426-455).
- kill_app matches only an entry by executable, or a pid the manifest lists
  under processes: terminate. Under terminate: any it goes through, and under
  driver_launched only when the same session label launched that pid (325-359,
  0793_tool.rs 2397-2404 and 4013-4017). The record of launches is kept per
  session label within one connection, and a call that names no session uses
  the connection's own implicit session (tested-driver.json, start_session).
Like the real driver, it reads a window_id written as a string of ASCII digits
as that number at any depth, but a pid only at the top level, and it refuses a
window target whose pid is not a number. It refuses an input call, such as a
click, that names no pid or window_id at the top level as desktop-wide input,
as the real daemon does under a manifest with display: false, even when the
call has an element_token. A made-up app's window read is the TextEdit read
with that app's pid and window_id.

The reads were taken with the default tree_format "markdown", so they hold the
tree only. A read asked for with tree_format "both" or "elements", or with
full_output, also gets an elements list with one entry per row of the tree:
its element_index, element_token and role. The elements a fixture lists itself,
such as a subrole or a placeholder, take the place of that row's entry. A read
for the elements alone leaves out the tree. Like the real driver, a read also
carries a picture of the window as image content unless it passes
include_screenshot false, and a read that passes both include_screenshot and
include_accessibility_tree false is an error. A click by x and y on a window
whose last read in this connection had no picture is refused with
screenshot_context_missing, as the driver's zoom and click texts say
(tested-driver.json).

A process with "typing" in $FAKE_CUA_APPS answers each type_text as failed, with
"error" or "effect_refused".

These settings change its answers, as a broken or changed driver would:
  FAKE_CUA_VERSION       the version it prints (0.79.3 by default)
  FAKE_CUA_STATUS_MODE   the permission mode status prints (the real one by default)
  FAKE_CUA_STATUS_SHA    the manifest fingerprint status prints (the real driver's by default)
  FAKE_CUA_SHA_FROM      which daemon of one launcher, counted from 1, is the first to print
                         FAKE_CUA_STATUS_SHA (1 by default), so a restarted daemon can name another
  FAKE_CUA_EXPIRE_AFTER  after this many calls to one daemon, each call answers that its time ran out
  FAKE_CUA_EXPIRED_BY    "manifest" makes that answer say the capability manifest expired, as a newer
                         driver does, in place of the authorization context
  FAKE_CUA_TEXTEDIT      the TextEdit reads to give, in order, repeating the last one: read (default),
                         save_sheet, made_up_rows, query, apple_menu_open, secure_field, placeholder_field or
                         closed, which answers that the window is gone, such as "made_up_rows,query"
  FAKE_CUA_NO_ELEMENTS   every read leaves out the elements list, whatever tree_format asks for
  FAKE_CUA_CLICK_UNSTABLE every click still counts as pressed, but answers as failed in the driver's words when
                         it cannot read back a stable AXSelected change (the cua-driver 0.79.3 program's text).
                         "1" makes every click answer so, and a list of Calculator keys, such as "Add,Three",
                         only the clicks on those keys
  FAKE_CUA_CLOCK         each Calculator read shows a clock row one minute later than the read before
  FAKE_CUA_STATUS_HANG   status hangs for a minute and prints nothing
  FAKE_CUA_STOP_HANG     stop hangs for a minute and stops nothing
  FAKE_CUA_HANDOFF       serve starts the daemon as its child in the same process group and waits for it,
                         as the real driver does on a Mac. It ends at SIGTERM without passing the signal on
"""
import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time

FIXTURES = os.environ["FAKE_CUA_FIXTURES"]
RECORDS = os.environ["FAKE_CUA_DIR"]
CALCULATOR_PID, TEXTEDIT_PID = 49167, 59418
RECORDED_APPS = {CALCULATOR_PID: {"bundle_id": "com.apple.calculator", "executable": None},
                 TEXTEDIT_PID: {"bundle_id": "com.apple.TextEdit", "executable": None}}
# The tools the real driver checks as desktop input (cua-driver-core authorization.rs, DESKTOP_INPUT_OPERATIONS).
INPUTS = {"click", "double_click", "right_click", "drag", "scroll", "move_cursor", "mouse_button_down",
          "mouse_button_up", "mouse_drag", "parallel_mouse_drag", "type_text", "press_key", "hotkey", "set_value",
          "bring_to_front", "set_window_frame"}
CLICKS = {"click", "double_click", "right_click"}
EXPIRED = {"content": [{"type": "text", "text": "Permission denied: authorization context expired"}],
           "isError": True, "structuredContent": {"code": "tool_invocation_failed", "exit_code": 1}}
# The answer once the capability manifest's expires_after has passed (session_manifest.rs, validate_for_mode).
MANIFEST_EXPIRED = {"content": [{"type": "text", "text": "Policy loading error: capability manifest expired"}],
                    "isError": True, "structuredContent": {"code": "tool_invocation_failed", "exit_code": 1}}
# A window's picture as a read returns it: the 8 bytes that start every PNG file, in base64.
PICTURE = {"type": "image", "data": "iVBORw0KGgo=", "mimeType": "image/png"}


def record(name, data):
    os.makedirs(RECORDS, exist_ok=True)
    with open(os.path.join(RECORDS, name), "a") as handle:
        handle.write(json.dumps(data) + "\n")


def option(args, name, default=None):
    return args[args.index(name) + 1] if name in args else default


def state_path(socket_path):
    return os.path.join(RECORDS, "daemon-" + hashlib.sha256(socket_path.encode()).hexdigest()[:12] + ".json")


def daemon(socket_path):
    """The state of the live daemon on this socket, or None."""
    try:
        with open(state_path(socket_path)) as handle:
            data = json.load(handle)
        os.kill(data["pid"], 0)
    except (OSError, ValueError):
        return None
    return data


def ascii_number(field):
    """The number a string of ASCII digits holds, spaces around it allowed, or None."""
    text = field.strip() if isinstance(field, str) else ""
    return int(text) if text and all("0" <= letter <= "9" for letter in text) else None


def window_ids_read(value):
    """The value with each window_id or *_window_id written as ASCII digits read as its number, at any depth.

    The real driver does this in cua-driver-contract window_id.rs, normalize_window_id_args."""
    if isinstance(value, dict):
        return {key: ascii_number(field) if (key == "window_id" or key.endswith("_window_id"))
                and ascii_number(field) is not None else window_ids_read(field) for key, field in value.items()}
    return [window_ids_read(item) for item in value] if isinstance(value, list) else value


def numbers_read(arguments):
    """The arguments as the real driver reads them: window ids at any depth, and a pid only at the top level.

    A pid inside target stays a string (cua-driver-core tool.rs, coerce_string_scalars)."""
    arguments = window_ids_read(arguments)
    pid = ascii_number(arguments.get("pid")) if isinstance(arguments, dict) else None
    return {**arguments, "pid": pid} if pid is not None else arguments


def asks_picture(arguments):
    """Whether a window read takes a picture. The real driver takes one by default, and screenshot_out_file forces
    one even with include_screenshot false (include_screenshot, tested-driver.json)."""
    return arguments.get("include_screenshot") is not False or bool(arguments.get("screenshot_out_file"))


def asks_nothing(arguments):
    """Whether a window read turns off both the picture and the tree, which the real driver answers as an error."""
    return arguments.get("include_accessibility_tree") is False and not asks_picture(arguments)


def nothing_asked():
    return {"content": [{"type": "text", "text": "include_screenshot and include_accessibility_tree cannot both be "
                                                 "false"}], "isError": True}


def screenshot_context_missing():
    """The answer to a click by x and y with no picture of the window in this session (zoom, tested-driver.json)."""
    return {"content": [{"type": "text", "text": "screenshot_context_missing: no current snapshot contains a "
                                                 "screenshot owned by this session. Call get_window_state with "
                                                 "include_screenshot true first."}],
            "isError": True, "structuredContent": {"code": "screenshot_context_missing"}}


def by_position(name, arguments):
    """Whether a call is a click at x and y, not on a row."""
    return name in CLICKS and arguments.get("x") is not None and not arguments.get("element_token")


def pictured_window(pictured, arguments):
    """Whether the window a click names had a picture at its last read. It matches by pid, and also by window_id when
    the click names one."""
    return any(pid == arguments.get("pid") and arguments.get("window_id") in (None, window_id)
               for pid, window_id in pictured)


def with_picture(answer, arguments):
    """The read with the window's picture as image content, unless the call asked for none. With screenshot_out_file
    the driver writes the picture to that file instead, and the answer names the file."""
    if not asks_picture(arguments):
        return answer
    if arguments.get("screenshot_out_file"):
        return {**answer, "structuredContent": {**answer["structuredContent"],
                                                "screenshot_file_path": arguments["screenshot_out_file"]}}
    return {**answer, "content": [*answer.get("content", []), PICTURE]}


def shaped_read(answer, arguments):
    """A window read in the tree_format the call asks for, with its picture as the call asks. A screenshot-only read
    has an empty tree and no elements, and keeps its snapshot_id, as the real driver answers it."""
    return with_picture(tree_shaped(answer, arguments), arguments)


def tree_shaped(answer, arguments):
    content = answer["structuredContent"]
    if arguments.get("include_accessibility_tree") is False:
        return {**answer, "structuredContent": {**{key: value for key, value in content.items() if key != "elements"},
                                                "tree_markdown": ""}}
    full = arguments.get("full_output") is True
    tree_format = "both" if full else arguments.get("tree_format", "markdown")
    tree_only = {key: value for key, value in content.items() if key != "elements"}
    if tree_format == "markdown" or os.environ.get("FAKE_CUA_NO_ELEMENTS"):
        return {**answer, "structuredContent": tree_only}
    listed = {element["element_index"]: element for element in content.get("elements", [])}
    snapshot = content["snapshot_id"]
    elements = [listed.get(int(number), {"element_index": int(number), "element_token": f"{snapshot}:{number}",
                                         "role": role})
                for number, role in re.findall(r"^\s*- \[(\d+)\] (AX\w+)", content["tree_markdown"], re.MULTILINE)]
    shaped = {**tree_only, "elements": elements, "tree_format": tree_format}
    if tree_format == "elements":
        shaped = {key: value for key, value in shaped.items() if key != "tree_markdown"}
    return {**answer, "structuredContent": shaped}


# A click the driver sent but could not confirm, in the words of the cua-driver 0.79.3 program. The answer's shape
# around those words is made up.
UNSTABLE_CLICK = {"content": [{"type": "text", "text": "coordinate click did not produce a stable AXSelected "
                                                       "transition; last_readback=false; retry after a fresh snapshot"}],
                  "isError": True}


def unstable_click(key):
    """Whether the click on this pressed key answers as one the driver could not confirm."""
    unstable = [name for name in os.environ.get("FAKE_CUA_CLICK_UNSTABLE", "").split(",") if name]
    return unstable == ["1"] or key in unstable


def with_tree(answer, tree):
    return {**answer, "structuredContent": {**answer["structuredContent"], "tree_markdown": tree}}


def calculator_shown(answer, pressed, reads):
    """The Calculator read with the last digit pressed in its display, and the clock row FAKE_CUA_CLOCK asks for."""
    tree = answer["structuredContent"]["tree_markdown"]
    digit = next((DIGITS[key] for key in reversed(pressed) if key in DIGITS), None)
    if digit and '= "\u200e0"' in tree:
        tree = tree.replace('= "\u200e0"', f'= "\u200e{digit}"')
    if os.environ.get("FAKE_CUA_CLOCK"):
        tree += f'\n    - AXStaticText = "10:{reads:02d}"'
    return with_tree(answer, tree)


def with_typed(answer, typed):
    """The read with the text typed into each row, as a value on that row."""
    tree = answer["structuredContent"]["tree_markdown"]
    for row, words in typed.items():
        tree = re.sub(rf"^(\s*- \[{row}\] AX\w+)", lambda found: f'{found.group(1)} = "{words}"', tree,
                      flags=re.MULTILINE)
    return with_tree(answer, tree)


DIGITS = {"Two": "2", "Three": "3"}


def fixture(name):
    with open(os.path.join(FIXTURES, name + ".json")) as handle:
        return json.load(handle)


def failed_typing(how):
    """A type_text that typed nothing: the recorded refusal, an error, or, for "effect_refused", the recorded answer
    with effect "refused" and no isError. The last one is made up from the effect the type_text text names."""
    if how != "effect_refused":
        return fixture("outside_manifest")
    answer = fixture("type_text")
    return dict(answer, structuredContent=dict(answer["structuredContent"], effect="refused"))


def desktop_input_refused():
    """The refusal of input that names no window by a top-level pid or window_id. hub's manifest has display: false,
    and the driver builds the input resource from those two fields before it reads an element_token."""
    return refusal("desktop-wide input is outside the capability manifest")


def manifest_sha(manifest):
    """The fingerprint the real driver prints (cua-driver-core session_manifest.rs, load_manifest)."""
    with open(manifest, "rb") as handle:
        data = handle.read()
    version = re.search(rb"^version:\s*(\d+)", data, re.MULTILINE).group(1)
    return hashlib.sha256(b"cua-driver-capability-manifest-v" + version + b"\0" + data).hexdigest()


def yaml_scalar(value):
    """A plain, single-quoted or double-quoted YAML scalar as its text."""
    if value[:1] == '"':
        return json.loads(value)
    if value[:1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def manifest_apps(text):
    """The app entries under resources: apps:, each a dict of its keys, such as bundle_id, executable, launch,
    windows and terminate."""
    section = re.search(r"^  apps:\n((?:    .*\n|[ \t]*\n)*)", text, re.MULTILINE)
    entries = re.split(r"^    - ", section.group(1), flags=re.MULTILINE)[1:] if section else []
    return [{key: yaml_scalar(value) for key, value in re.findall(r"^\s*(\w+):[ \t]*(.*?)[ \t]*$", entry,
                                                                   re.MULTILINE)}
            for entry in entries]


def terminable_pids(text):
    """The pids under resources: processes: terminate:, as a flow list or one item per line."""
    section = re.search(r"^  processes:\n    terminate:[ \t]*(\[.*?\]|\n(?:      - .*\n)*)", text, re.MULTILINE)
    return {int(number) for number in re.findall(r"\d+", section.group(1))} if section else set()


def repeated_identity(apps):
    """Whether two app entries share a pair of bundle id and executable, which the real driver refuses."""
    identities = [(app.get("bundle_id"), app.get("executable")) for app in apps]
    return len(identities) != len(set(identities))


def running_apps():
    """{pid: {"bundle_id", "executable"}} of the made-up processes, read from $FAKE_CUA_APPS at each call."""
    path = os.environ.get("FAKE_CUA_APPS")
    if not path or not os.path.exists(path):
        return RECORDED_APPS
    with open(path) as handle:
        return {int(pid): app for pid, app in json.load(handle).items()}


def serve(args):
    if os.environ.get("FAKE_CUA_HANDOFF") and not os.environ.get("FAKE_CUA_OUTER"):
        child = subprocess.Popen([os.path.realpath(__file__), "serve", *args],
                                 env={**os.environ, "FAKE_CUA_OUTER": str(os.getpid()),
                                      "FAKE_CUA_LAUNCHER": str(os.getppid())})
        return child.wait()
    socket_path = option(args, "--socket")
    manifest = option(args, "--capability-manifest")
    launcher = int(os.environ.get("FAKE_CUA_LAUNCHER") or os.getppid())
    keys = ("CUA_DRIVER_RS_TELEMETRY_ENABLED", "CUA_TELEMETRY_ENABLED", "DO_NOT_TRACK", "CUA_DRIVER_RS_UPDATE_CHECK")
    record("serve.jsonl", {"args": args, "pid": os.getpid(), "parent": launcher,
                           "outer": int(os.environ.get("FAKE_CUA_OUTER") or os.getpid()),
                           "env": {key: os.environ.get(key) for key in keys},
                           "manifest": open(manifest).read() if manifest else None})
    if manifest and repeated_identity(manifest_apps(open(manifest).read())):
        print("application resources repeat an identity", file=sys.stderr)
        return 1
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(socket_path)
    listener.listen(1)
    sha = manifest_sha(manifest) if manifest else ""
    with open(os.path.join(RECORDS, "serve.jsonl")) as handle:
        started = sum(1 for line in handle if json.loads(line)["parent"] == launcher)
    if os.environ.get("FAKE_CUA_STATUS_SHA") and started >= int(os.environ.get("FAKE_CUA_SHA_FROM", "1")):
        sha = os.environ["FAKE_CUA_STATUS_SHA"]
    with open(state_path(socket_path), "w") as handle:
        json.dump({"pid": os.getpid(), "mode": option(args, "--permission-mode", "standard"), "sha": sha,
                   "manifest": manifest, "socket": socket_path}, handle)

    def end(*_):
        listener.close()
        for path in (socket_path, state_path(socket_path)):
            if os.path.exists(path):
                os.unlink(path)
        sys.exit(0)

    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGINT, end)
    while True:
        time.sleep(0.2)


def status(args):
    if os.environ.get("FAKE_CUA_STATUS_HANG"):
        time.sleep(60)
        return 1
    socket_path = option(args, "--socket")
    data = daemon(socket_path)
    if data is None:
        print("Cua Driver daemon is not running", file=sys.stderr)
        return 1
    mode = os.environ.get("FAKE_CUA_STATUS_MODE") or data["mode"]
    print("Cua Driver daemon is running")
    print(f"  socket: {socket_path}")
    print(f"  pid: {data['pid']}")
    print(f"  permission mode: {mode} (trusted_startup_configuration)")
    print("  capability manifest: configured=true, approved_at_startup=true, valid=true")
    print(f"  capability manifest sha256: {data['sha']}")
    return 0


def stop(args):
    if os.environ.get("FAKE_CUA_STOP_HANG"):
        time.sleep(60)
        return 1
    data = daemon(option(args, "--socket"))
    if data is None:
        print("Cua Driver daemon is not running", file=sys.stderr)
        return 1
    os.kill(data["pid"], signal.SIGTERM)
    print("Cua Driver daemon shutting down.")
    return 0


def manifest_text(manifest):
    with open(manifest) as handle:
        return handle.read()


def launch_granted(apps, field, value):
    """Whether a launch_app field may open value: a bundle_id by an entry's bundle id, a name or path only by an
    entry's executable, as an absolute path (session_manifest.rs, authorize_launch)."""
    if field == "bundle_id":
        return any(app.get("launch") == "true" and app.get("bundle_id") == value for app in apps)
    return os.path.isabs(value) and any(app.get("launch") == "true" and app.get("executable") == value
                                        for app in apps)


def pid_granted(apps, process, whole_window):
    """Whether an entry grants this process by its bundle id or its executable path
    (session_manifest.rs, resource_matches_application). A window needs an entry with windows: all."""
    return bool(process) and any(
        (not whole_window or app.get("windows", "all") == "all")
        and ((app.get("bundle_id") is not None and app.get("bundle_id") == process.get("bundle_id"))
             or (app.get("executable") is not None and app.get("executable") == process.get("executable")))
        for app in apps)


def kill_granted(apps, process, driver_owned):
    """Whether an entry by executable lets kill_app end this process (session_manifest.rs, process_control)."""
    grants = {"deny": False, "driver_launched": driver_owned, "any": True}
    return bool(process) and any(app.get("executable") is not None
                                 and app.get("executable") == process.get("executable")
                                 and grants.get(app.get("terminate"), False) for app in apps)


def refusal(detail):
    """A refusal of the bounded daemon, in the shape and words of outside_manifest.json, with its own detail."""
    answer = fixture("outside_manifest")
    old = answer["structuredContent"]["refusal"]["message"].split(": ", 1)[1]
    answer["content"][0]["text"] = answer["content"][0]["text"].replace(old, detail)
    answer["structuredContent"]["refusal"]["message"] = answer["structuredContent"]["refusal"]["message"].replace(
        old, detail)
    return answer


def launch_refused(field, value):
    answer = fixture("launch_refused")
    answer["content"][0]["text"] = f"Permission denied: launch_app {field} '{value}' is outside the capability manifest"
    return answer


def launched_answer(pid, process):
    """The answer to a launch, the recorded TextEdit launch with the pid and bundle id of the app it opened."""
    answer = fixture("launch_textedit")
    if pid is None or pid == TEXTEDIT_PID:
        return answer
    bundle = process["bundle_id"]
    answer["content"][0]["text"] = answer["content"][0]["text"].replace(str(TEXTEDIT_PID), str(pid))
    answer["structuredContent"] = {**answer["structuredContent"], "pid": pid, "bundle_id": bundle}
    return answer


def made_up_read(answer, pid, window_id):
    """A read of a made-up app's window: the TextEdit read, or the read its row names, with that app's pid and
    window_id."""
    content = answer["structuredContent"]
    return {**answer, "structuredContent": {**content, "pid": pid,
                                            "window_id": window_id if window_id is not None else content["window_id"]}}


def window_list(apps, running, pid, app):
    """The answer to list_windows from the windows the made-up processes give."""
    rows = []
    for owner, process in running.items():
        host = process.get("responsible", owner)
        name = process.get("name") or ""
        if pid is not None and pid not in (owner, host):
            continue
        if pid is None and not pid_granted(apps, process, True):
            continue
        if app and app.lower() not in name.lower() and app != process.get("bundle_id"):
            continue
        rows += [{"app_name": name, "layer": 0, "pid": owner, "title": window.get("title", ""),
                  "window_id": window["window_id"], "z_index": None} for window in process.get("windows", [])]
    lines = [f"- {row['title'] or '(no title)'} [window_id: {row['window_id']}, pid: {row['pid']}]" for row in rows]
    said = "Windows:\n" + "\n".join(lines) if lines else "No windows."
    return {"content": [{"type": "text", "text": said}], "structuredContent": {"windows": rows}}


class Windows:
    """The answers of one MCP connection, from the real reads."""

    def __init__(self, data):
        self.data = data
        self.calls = 0
        self.pressed = []
        self.launched = {}  # session label, or None for the connection's implicit session: the pids it launched
        self.textedit_reads = os.environ.get("FAKE_CUA_TEXTEDIT", "read").split(",")
        self.pictured = frozenset()  # the (pid, window_id) pairs whose last read had a picture
        self.typed = {}  # TextEdit row number: the text typed into it
        self.calculator_reads = 0

    def launch(self, apps, running, arguments):
        """launch_app as the bounded daemon checks it, recording the pid under the call's session label."""
        fields = [field for field in ("bundle_id", "aumid", "name", "path", "launch_path")
                  if arguments.get(field) is not None]
        if not fields:
            return {"content": [{"type": "text", "text": "Permission denied: bounded launch requires a bundle_id or "
                                                         "an absolute application path"}], "isError": True}
        for field in fields:
            value = str(arguments[field]).strip()
            if not launch_granted(apps, "bundle_id" if field in ("bundle_id", "aumid") else field, value):
                return launch_refused(field, value)
        named = {arguments.get(field) for field in fields}
        pid = next((pid for pid, process in running.items()
                    if process.get("bundle_id") in named or process.get("executable") in named), None)
        session = arguments.get("session")
        self.launched = {**self.launched, session: self.launched.get(session, frozenset()) | {pid}}
        return launched_answer(pid, running.get(pid))

    def kill(self, apps, manifest, running, pid, session):
        """kill_app as the bounded daemon checks it: by an entry's executable, or a pid the manifest lists."""
        owned = pid in self.launched.get(session, frozenset())
        if pid in terminable_pids(manifest) or kill_granted(apps, running.get(pid), owned):
            return {"content": [{"type": "text", "text": "kill_app done"}]}
        return refusal(f"process pid {pid} is outside the capability manifest")

    def answer(self, name, arguments):
        self.calls += 1
        limit = os.environ.get("FAKE_CUA_EXPIRE_AFTER")
        if limit and self.calls > int(limit):
            return MANIFEST_EXPIRED if os.environ.get("FAKE_CUA_EXPIRED_BY") == "manifest" else EXPIRED
        manifest = manifest_text(self.data["manifest"])
        apps, running = manifest_apps(manifest), running_apps()
        target = arguments.get("target")
        if isinstance(target, dict) and target.get("kind") == "window" and (
                not isinstance(target.get("pid"), int) or isinstance(target.get("pid"), bool)):
            return {"content": [{"type": "text", "text": "window target requires a positive 32-bit pid"}],
                    "isError": True, "structuredContent": {"code": "invalid_action_target"}}
        pid = arguments.get("pid")
        if name == "launch_app":
            return self.launch(apps, running, arguments)
        if name == "kill_app":
            return self.kill(apps, manifest, running, pid, arguments.get("session"))
        if pid is not None and not pid_granted(apps, running.get(pid), arguments.get("window_id") is not None):
            return fixture("outside_manifest")
        if name in INPUTS and pid is None and arguments.get("window_id") is None:
            return desktop_input_refused()
        if name == "get_window_state":
            if asks_nothing(arguments):
                return nothing_asked()
            window = (pid, arguments.get("window_id"))
            self.pictured = self.pictured | {window} if asks_picture(arguments) else self.pictured - {window}
            return self.window_read(pid, arguments)
        typing = (running.get(pid) or {}).get("typing")
        if name == "type_text" and typing:
            return failed_typing(typing)
        if by_position(name, arguments) and not pictured_window(self.pictured, arguments):
            return screenshot_context_missing()
        if name == "list_windows":
            return window_list(apps, running, pid, arguments.get("app"))
        if name == "click":
            row = (arguments.get("element_token") or ":").split(":")[1]
            self.pressed.append({"23": "Two", "25": "Add", "24": "Three", "29": "Equals"}.get(row, row))
            return UNSTABLE_CLICK if unstable_click(self.pressed[-1]) else fixture("click")
        if name in ("type_text", "set_value"):
            found = re.match(r"^s[0-9a-f]{8}:(\d+)$", str(arguments.get("element_token") or ""))
            if pid in (None, TEXTEDIT_PID) and (found or arguments.get("x") is None):
                # Typing with no row goes to TextEdit's text area, row 10, which has the focus.
                row = found.group(1) if found else "10"
                self.typed = {**self.typed, row: arguments.get("text") or arguments.get("value") or ""}
            return fixture("type_text")
        if name in ("hotkey", "press_key"):
            return fixture("hotkey")
        return {"content": [{"type": "text", "text": f"{name} done"}]}

    def window_read(self, pid, arguments):
        """The read of the window the call names, from the real reads, with its picture as the call asks."""
        named_read = (running_apps().get(pid) or {}).get("read")
        if named_read:
            return shaped_read(made_up_read(fixture(named_read), pid, arguments.get("window_id")), arguments)
        if pid == CALCULATOR_PID:
            self.calculator_reads += 1
            read = fixture("calculator_after" if self.pressed[-4:] == ["Two", "Add", "Three", "Equals"]
                           else "calculator_read")
            return shaped_read(calculator_shown(read, self.pressed, self.calculator_reads), arguments)
        read = self.textedit_reads.pop(0) if len(self.textedit_reads) > 1 else self.textedit_reads[0]
        if read == "closed":
            return fixture("stale_window")
        answer = shaped_read(with_typed(fixture("textedit_" + read), self.typed), arguments)
        return answer if pid in (None, TEXTEDIT_PID) else made_up_read(answer, pid, arguments.get("window_id"))


def mcp(args):
    socket_path = option(args, "--socket")
    data = daemon(socket_path) if socket_path else None
    if data is None:
        print("Cua Driver daemon is not running", file=sys.stderr)
        return 1
    windows = Windows(data)
    for line in sys.stdin:
        message = json.loads(line)
        method = message.get("method")
        if "id" not in message:
            continue
        if method == "initialize":
            result = {"protocolVersion": message["params"]["protocolVersion"], "capabilities": {"tools": {}},
                      "serverInfo": {"name": "cua-driver", "version": "0.79.3"}}
        elif method == "tools/call":
            params = message["params"]
            record("calls.jsonl", {"name": params["name"], "arguments": params.get("arguments", {})})
            result = windows.answer(params["name"], numbers_read(params.get("arguments", {})))
        else:
            result = {}
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}) + "\n")
        sys.stdout.flush()
    return 0


def main(args):
    if args[:1] == ["--version"]:
        print("cua-driver " + os.environ.get("FAKE_CUA_VERSION", "0.79.3"))
        return 0
    if args[:2] == ["telemetry", "status"]:
        off = os.environ.get("DO_NOT_TRACK") == "1"
        print(json.dumps({"enabled": not off, "source": "do_not_track" if off else "default"}))
        return 0
    commands = {"serve": serve, "status": status, "stop": stop, "mcp": mcp}
    if args and args[0] in commands:
        return commands[args[0]](args[1:]) or 0
    print("unknown command", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

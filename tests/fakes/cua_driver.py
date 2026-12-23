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

mcp --socket S answers MCP calls on stdin from the real window reads in
tests/fixtures/computer_control, and records each call in calls.jsonl. A call
outside the manifest the daemon was started with is refused the way the real
daemon refuses it. Like the real driver, it reads a window_id written as a
string of ASCII digits as that number at any depth, but a pid only at the top
level, and it refuses a window target whose pid is not a number. It refuses
an input call, such as a click, that names no pid or window_id at the top
level as desktop-wide input, as the real daemon does under a manifest with
display: false, even when the call has an element_token. While the manifest
says terminate: driver_launched, it refuses kill_app on an app that its own
launch_app did not start.

The reads were taken with the default tree_format "markdown", so they hold the
tree only. A read asked for with tree_format "both" or "elements", or with
full_output, also gets an elements list with one entry per row of the tree:
its element_index, element_token and role. The elements a fixture lists itself,
such as a subrole or a placeholder, take the place of that row's entry. A read
for the elements alone leaves out the tree.

These settings change its answers, as a broken or changed driver would:
  FAKE_CUA_VERSION       the version it prints (0.79.3 by default)
  FAKE_CUA_STATUS_MODE   the permission mode status prints (the real one by default)
  FAKE_CUA_STATUS_SHA    the manifest fingerprint status prints (the real driver's by default)
  FAKE_CUA_SHA_FROM      which daemon of one launcher, counted from 1, is the first to print
                         FAKE_CUA_STATUS_SHA (1 by default), so a restarted daemon can name another
  FAKE_CUA_EXPIRE_AFTER  after this many calls to one daemon, each call answers that its time ran out
  FAKE_CUA_TEXTEDIT      the TextEdit reads to give, in order, repeating the last one: read (default),
                         save_sheet, made_up_rows, query, apple_menu_open, secure_field or placeholder_field,
                         such as "made_up_rows,query"
  FAKE_CUA_NO_ELEMENTS   every read leaves out the elements list, whatever tree_format asks for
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
PIDS = {"com.apple.calculator": CALCULATOR_PID, "com.apple.TextEdit": TEXTEDIT_PID}
# The tools the real driver checks as desktop input (cua-driver-core authorization.rs, DESKTOP_INPUT_OPERATIONS).
INPUTS = {"click", "double_click", "right_click", "drag", "scroll", "move_cursor", "mouse_button_down",
          "mouse_button_up", "mouse_drag", "parallel_mouse_drag", "type_text", "press_key", "hotkey", "set_value",
          "bring_to_front", "set_window_frame"}
EXPIRED = {"content": [{"type": "text", "text": "Permission denied: authorization context expired"}],
           "isError": True, "structuredContent": {"code": "tool_invocation_failed", "exit_code": 1}}
# The answer once the capability manifest's expires_after has passed (session_manifest.rs, validate_for_mode).
MANIFEST_EXPIRED = {"content": [{"type": "text", "text": "Policy loading error: capability manifest expired"}],
                    "isError": True, "structuredContent": {"code": "tool_invocation_failed", "exit_code": 1}}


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


def shaped_read(answer, arguments):
    """A window read in the tree_format the call asks for. A screenshot-only read has an empty tree and no elements,
    and keeps its snapshot_id, as the real driver answers it."""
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


def fixture(name):
    with open(os.path.join(FIXTURES, name + ".json")) as handle:
        return json.load(handle)


def desktop_input_refused():
    """The refusal of input that names no window by a top-level pid or window_id. hub's manifest has display: false,
    and the driver builds the input resource from those two fields before it reads an element_token."""
    answer = fixture("outside_manifest")
    detail = "desktop-wide input is outside the capability manifest"
    old = answer["structuredContent"]["refusal"]["message"].split(": ", 1)[1]
    answer["content"][0]["text"] = answer["content"][0]["text"].replace(old, detail)
    answer["structuredContent"]["refusal"]["message"] = answer["structuredContent"]["refusal"]["message"].replace(
        old, detail)
    return answer


def manifest_sha(manifest):
    """The fingerprint the real driver prints (cua-driver-core session_manifest.rs, load_manifest)."""
    with open(manifest, "rb") as handle:
        data = handle.read()
    version = re.search(rb"^version:\s*(\d+)", data, re.MULTILINE).group(1)
    return hashlib.sha256(b"cua-driver-capability-manifest-v" + version + b"\0" + data).hexdigest()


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


def listed_bundles(manifest):
    with open(manifest) as handle:
        return re.findall(r"bundle_id:\s*(\S+)", handle.read())


def only_launched_end(manifest):
    """Whether the manifest lets kill_app end only the apps this daemon launched."""
    with open(manifest) as handle:
        return "terminate: driver_launched" in handle.read()


def terminate_refused(pid):
    """The refusal of kill_app on an app the daemon did not launch, in the shape of the driver's other refusals.
    The real driver's words for it are not recorded yet."""
    message = ("protected resource is outside the capability manifest: "
               f"terminate pid {pid} was not launched by cua-driver")
    return {"content": [{"type": "text", "text": message}], "isError": True,
            "structuredContent": {"status": "refused",
                                  "refusal": {"code": "bounded_resource_outside_manifest", "message": message}}}


class Windows:
    """The answers of one MCP connection, from the real reads."""

    def __init__(self, data):
        self.data = data
        self.calls = 0
        self.pressed = []
        self.launched = set()
        self.textedit_reads = os.environ.get("FAKE_CUA_TEXTEDIT", "read").split(",")

    def answer(self, name, arguments):
        self.calls += 1
        limit = os.environ.get("FAKE_CUA_EXPIRE_AFTER")
        if limit and self.calls > int(limit):
            return MANIFEST_EXPIRED if os.environ.get("FAKE_CUA_EXPIRED_BY") == "manifest" else EXPIRED
        allowed = {PIDS[bundle] for bundle in listed_bundles(self.data["manifest"]) if bundle in PIDS}
        target = arguments.get("target")
        if isinstance(target, dict) and target.get("kind") == "window" and (
                not isinstance(target.get("pid"), int) or isinstance(target.get("pid"), bool)):
            return {"content": [{"type": "text", "text": "window target requires a positive 32-bit pid"}],
                    "isError": True, "structuredContent": {"code": "invalid_action_target"}}
        pid = arguments.get("pid")
        if name == "launch_app":
            bundle = arguments.get("bundle_id", "")
            if bundle not in listed_bundles(self.data["manifest"]):
                answer = fixture("launch_refused")
                answer["content"][0]["text"] = answer["content"][0]["text"].replace("com.apple.Notes", bundle)
                return answer
            self.launched.add(PIDS.get(bundle))
            return fixture("launch_textedit")
        if pid is not None and pid not in allowed:
            return fixture("outside_manifest")
        if name in INPUTS and pid is None and arguments.get("window_id") is None:
            return desktop_input_refused()
        if name == "get_window_state":
            if pid == CALCULATOR_PID:
                return shaped_read(fixture("calculator_after" if self.pressed[-4:] == ["Two", "Add", "Three", "Equals"]
                                           else "calculator_read"), arguments)
            read = self.textedit_reads.pop(0) if len(self.textedit_reads) > 1 else self.textedit_reads[0]
            return shaped_read(fixture("textedit_" + read), arguments)
        if name == "click":
            row = (arguments.get("element_token") or ":").split(":")[1]
            self.pressed.append({"23": "Two", "25": "Add", "24": "Three", "29": "Equals"}.get(row, row))
            return fixture("click")
        if name in ("type_text", "set_value"):
            return fixture("type_text")
        if name in ("hotkey", "press_key"):
            return fixture("hotkey")
        if name == "kill_app" and pid not in self.launched and only_launched_end(self.data["manifest"]):
            return terminate_refused(pid)
        return {"content": [{"type": "text", "text": f"{name} done"}]}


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

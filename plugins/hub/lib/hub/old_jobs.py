"""Takes away what older versions of hub left behind: background jobs and held messages.

hub used to run the queue's flush as a job: a launchd agent on macOS, a
systemd user timer on Linux, or a plain loop process. Each job called a shim
in hub's state folder, and a record in the state folder listed the jobs. hub
no longer runs anything outside Claude Code's own hooks, so apply and
uninstall call remove() to take all of that away. When nothing is left,
remove() costs one glob and one lexists call per old file.

For each recorded job it unloads the job and deletes its files. The queue's
flush job is also found by its own plist or systemd units when no record
names it, so it goes even when the state folder does not hold its record.
Then remove() deletes the shim, an empty bin folder, the record, the job
logs and the job lock. The names below are the ones older versions wrote.

hub also had a message queue, which held a message to an idle chat for a few
minutes in its own state folder. remove() gives each message still held back
to the chat that sent it, through hub's chat notices, with the whole text to
send again. A message it can not give back, and the copies the queue saved
of messages it gave up on, go to hub's held folder, which uninstall keeps.
At uninstall every held message goes there, since the chat notices go with
hub's state. Apply then deletes the queue's folder (apply.REMOVED_PARTS_STATE).
"""
import contextlib
import glob
import json
import os
import re
import shutil
import signal
import subprocess

from . import chat_notices, files, sessions

RECORD = "jobs.json"
BIN = "bin"
SHIM = os.path.join(BIN, "hubctl")
FLUSH_JOB = "queue-flush"  # the one job older versions ran
LOCK = "jobs.lock"
LOGS = "logs"
LOG_NAME = re.compile(r"^job-[a-z][a-z0-9-]*\.log$")
JOB_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
LAUNCHD_LABEL = "hubctl.{name}"
LAUNCH_AGENTS = os.path.join("Library", "LaunchAgents")
SYSTEMD_UNIT = "hubctl-{name}.{suffix}"
TOOL_TIMEOUT = 10
QUEUE_HELD = os.path.join("queue", "held")  # one file of messages for each chat they waited for
QUEUE_SAVED = os.path.join("queue", "undelivered.jsonl")  # copies of the messages the queue gave up on
QUEUE_KEPT = os.path.join("held", "queue-undelivered.jsonl")
# What the sender of a held message reads at its next start or turn. Like the other texts in lib, it lives
# here, beside the one step that sends it.
HANDED_BACK = ("Your message to {name} waited in hub's message queue, which hub no longer has, so it was not "
               "delivered. Send it again. The text:\n\n{body}")


def left_behind():
    """The old files that still exist in the state folder."""
    names = (RECORD, SHIM, LOCK, LOGS)
    return [files.state_path(name) for name in names if os.path.lexists(files.state_path(name))]


def remove(give_back=True):
    """Returns the lines to print. With give_back false, as at uninstall, each held message is kept, not sent."""
    lines = held_messages(give_back)
    if not left_behind() and not found_jobs([]):
        return lines
    recorded = recorded_jobs()
    entries = recorded + found_jobs(recorded)
    for name, entry in entries:
        unload(name, entry)
    for path in left_behind():
        delete(path)
    with contextlib.suppress(OSError):
        os.rmdir(files.state_path(BIN))  # only when empty, so a user's own file there stays
    return [f"hub removed the background job {name} that an older version ran" for name, _entry in entries] + lines


def held_messages(give_back):
    """Give each message the removed queue still holds back to its sender, or keep it. Returns the lines to print."""
    paths = sorted(glob.glob(files.state_path(os.path.join(QUEUE_HELD, "*.jsonl"))))
    items = [item for path in paths for item in queue_lines(path)]
    left = [item for item in items if not (give_back and handed_back(item))]
    saved = queue_lines(files.state_path(QUEUE_SAVED))
    for item in saved + left:
        files.append_line(files.state_path(QUEUE_KEPT), item)
    for path in [*paths, files.state_path(QUEUE_SAVED)]:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
    return went_back_line(len(items) - len(left)) + kept_line(len(left))


def went_back_line(number):
    if not number:
        return []
    senders = "the chat that sent it" if number == 1 else "the chats that sent them"
    return [f"{count(number)} the removed message queue held went back to {senders}"]


def kept_line(number):
    if not number:
        return []
    them = "it" if number == 1 else "them"
    return [f"{count(number)} the removed message queue held could not go back to a chat. "
            f"hub kept {them} in {files.state_path(QUEUE_KEPT)}"]


def queue_lines(path):
    """Each line of one of the queue's files, read back as the queue wrote it, or kept as text when it can not be."""
    try:
        with open(path, encoding="utf-8") as handle:
            texts = [line.rstrip("\n") for line in handle if line.strip()]
    except FileNotFoundError:
        return []
    return [read_queue_line(text) for text in texts]


def read_queue_line(text):
    try:
        item = json.loads(text)
    except ValueError:
        return {"unreadable_line": text}
    return item if isinstance(item, dict) else {"unreadable_line": text}


def handed_back(item):
    """Leave the sender a notice with the whole message. Returns whether it was left."""
    body, name = item.get("body"), item.get("receiver_name") or "another chat"
    if not isinstance(body, str):
        return False
    try:
        return chat_notices.leave(item.get("sender_session"), HANDED_BACK.format(name=name, body=body))
    except OSError:
        return False  # kept for the user instead


def count(number):
    return "1 message" if number == 1 else f"{number} messages"


def found_jobs(recorded):
    """[(name, entry)] for the queue's flush job when no record names it but its plist or units are left.
    Found this way it has no stop command, since only the record held one."""
    if any(name == FLUSH_JOB for name, _entry in recorded):
        return []
    if os.path.lexists(launchd_plist(FLUSH_JOB)):
        return [(FLUSH_JOB, {"backend": "launchd"})]
    service, timer = systemd_units(FLUSH_JOB)
    if os.path.lexists(service) or os.path.lexists(timer):
        return [(FLUSH_JOB, {"backend": "systemd", "every_seconds": os.path.lexists(timer)})]
    return []


def recorded_jobs():
    """[(name, entry)] for each well-formed entry of the old record."""
    try:
        data = files.read_json(files.state_path(RECORD), {})
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    return sorted((name, entry) for name, entry in data.items()
                  if isinstance(name, str) and JOB_NAME.match(name) and isinstance(entry, dict))


def launchd_plist(name):
    return os.path.join(files.home(), LAUNCH_AGENTS, LAUNCHD_LABEL.format(name=name) + ".plist")


def systemd_units(name):
    folder = os.path.join(files.config_base(), "systemd", "user")
    return [os.path.join(folder, SYSTEMD_UNIT.format(name=name, suffix=suffix)) for suffix in ("service", "timer")]


def unload(name, entry):
    backend = entry.get("backend")
    if backend == "launchd":
        # Asked even when the plist is gone, since launchd may still hold the job. A job it does not hold fails.
        run_tool(["launchctl", "bootout", f"gui/{os.getuid()}/{LAUNCHD_LABEL.format(name=name)}"])
        delete(launchd_plist(name))
    elif backend == "systemd":
        suffix = "timer" if entry.get("every_seconds") else "service"
        run_tool(["systemctl", "--user", "disable", "--now", SYSTEMD_UNIT.format(name=name, suffix=suffix)])
        for path in systemd_units(name):
            delete(path)
        run_tool(["systemctl", "--user", "daemon-reload"])
    elif backend == "loop":
        stop_loop(entry.get("pid"), entry.get("start"))


def stop_loop(pid, start):
    if isinstance(pid, int) and sessions.alive(pid, start):
        with contextlib.suppress(OSError):
            os.killpg(pid, signal.SIGTERM)


def run_tool(args):
    program = shutil.which(args[0])
    if program is None:
        return
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run([program, *args[1:]], stdin=subprocess.DEVNULL, capture_output=True, timeout=TOOL_TIMEOUT)


def delete(path):
    """Delete an old file, or the logs folder when it holds only job logs."""
    if os.path.isdir(path) and not os.path.islink(path):
        for name in os.listdir(path):
            if LOG_NAME.match(name):
                delete(os.path.join(path, name))
        with contextlib.suppress(OSError):
            os.rmdir(path)
        return
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)

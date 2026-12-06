#!/usr/bin/env -S python3 -I
"""Gap steps: jobs that run while the calling chat is down, before a restart brings it back.

restart.py starts `run` after the calling chat has exited and before its
resume. A step runs only when all of these hold:
  - its file steps/<id>.json still has the hash that was approved, every file
    it lists still has its own hash, and this runner is one of those files
  - permissions.allow in Claude Code's settings.json holds the exact rule for
    it. The rule is the approval
  - it names the stopped chat and that chat's session id
  - its id is in neither done/ nor revoked/
Each command runs in its own process group with only the step's env, under a
time limit. No step process outlives the run: a group left behind is killed,
and every group is written to a groups file for the sweep. An armed step
whose file has a needs field that is not a map, or a time limit that is not
a positive whole number, counts as not armed. Every command skips it and
names it on stderr, so it never runs.

  arm ID HASH         queue a step. Refused unless every check above passes
  run --stopped NAME --session ID [--out DIR]
                      run the steps armed for NAME, in arm order. Writes
                      DIR/gap-result.json, prints one line and exits 0
  revoke ID           write revoked/ID and drop the step from armed/. It never
                      edits a settings file. It prints the rule line that a
                      settings change should remove
  budget --stopped NAME   print the sum of the time limits of the steps armed for NAME
  rule ID             print the exact allow rule line
  list [--stopped NAME] [--json]   print the armed steps, one line each
  sweep --out DIR --since EPOCH [--runner PID]
                      kill what is left of the gap: the runner's group, then
                      every group in DIR/gap-groups, but only processes started
                      at or after EPOCH, so a reused group id is left alone.
                      Prints "none left" and exits 0, or "left: IDS" and exits
                      3. An unreadable groups file counts as left

This file uses the standard library only and imports no hub file, so its
hash pins every check above. restart.py loads it by path. It uses
command_allowed for its own leftovers command, so that check has one copy,
and armed and listed for the plan. The restart part's handler uses
reminders.

The state folder is restart/gap in hub's state folder. Claude Code's
settings are settings.json in CLAUDE_CONFIG_DIR, or else ~/.claude.
HUB_GAP_GRACE sets the seconds between SIGTERM and SIGKILL (default 5).
"""
import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import time

SELF = os.path.abspath(__file__)
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(SELF)))
CONFIG_NAME_FILE = os.path.join(PLUGIN_ROOT, "lib", "hub", "config_name")
GRACE = float(os.environ.get("HUB_GAP_GRACE") or 5)
REMIND_EVERY = 30 * 60  # a chat an armed step waits for is reminded once per arm, then at most this often


class Refused(Exception):
    pass


# where things live, rebuilt here so this file imports no hub file

def config_name():
    with open(CONFIG_NAME_FILE, encoding="utf-8") as handle:
        return handle.read().strip()


def state_folder():
    """restart/gap in hub's state folder, as files.state_path("restart/gap") gives it."""
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, config_name(), "restart", "gap")


def claude_folder():
    """Claude Code's config folder, as links.claude_dir() gives it."""
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def folder(name):
    return os.path.join(state_folder(), name)


# the allow check, the one copy restart.py also uses

def allow_rule_in(settings, command):
    """Whether Claude Code settings allow exactly Bash(<command>). Any other rule, wider or narrower, does not count."""
    permissions = settings.get("permissions") if isinstance(settings, dict) else None
    allow = permissions.get("allow") if isinstance(permissions, dict) else None
    return isinstance(allow, list) and f"Bash({command})" in allow


def claude_settings():
    """Claude Code's settings.json as a dict, or {} when it is missing or unreadable."""
    try:
        with open(os.path.join(claude_folder(), "settings.json"), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def command_allowed(command):
    """Whether permissions.allow in Claude Code's settings.json holds exactly Bash(<command>)."""
    return allow_rule_in(claude_settings(), command)


# steps

def step_hash(step):
    return hashlib.sha256(json.dumps(step, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def file_hash(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def arm_command(step_id, digest):
    return f"python3 -I {SELF} arm {step_id} {digest}"


def rule_for(step_id, digest):
    return f"Bash({arm_command(step_id, digest)})"


def valid_id(step_id):
    return bool(step_id) and "/" not in step_id and not step_id.startswith(".")


def load_step(step_id):
    if not valid_id(step_id):
        raise Refused(f"bad step id {step_id!r}")
    path = os.path.join(folder("steps"), step_id + ".json")
    try:
        with open(path, encoding="utf-8") as handle:
            step = json.load(handle)
    except (OSError, ValueError) as error:
        raise Refused(f"its step file {path} can not be read ({error})")
    if not isinstance(step, dict) or step.get("id") != step_id:
        raise Refused(f"its step file does not name step {step_id}")
    return step


def finished_in(step_id):
    """done or revoked when the step may never run again, else None."""
    return next((where for where in ("done", "revoked")
                 if any(os.path.exists(os.path.join(folder(where), step_id + ending)) for ending in ("", ".json"))),
                None)


def commands_problem(commands):
    if not isinstance(commands, list) or not commands or not all(
            isinstance(command, list) and command and all(isinstance(word, str) for word in command)
            for command in commands):
        return "the step has no list of commands"
    relative = next((command[0] for command in commands if not os.path.isabs(command[0])), None)
    return f"a command does not start with an absolute path ({relative})" if relative else None


def limit_ok(limit):
    """Whether a time limit is a positive whole number of seconds."""
    return isinstance(limit, int) and not isinstance(limit, bool) and limit > 0


def malformed(step):
    """Why an armed step's file can not even be listed, or None. Such a step counts as not armed and never runs."""
    if not isinstance(step.get("needs"), dict):
        return "its needs field is not a map"
    if not limit_ok(step.get("limit_seconds")):
        return "its time limit is not a positive whole number"
    return None


def shape_problem(step):
    """Why the step's own fields are not usable, or None."""
    needs, env = step.get("needs"), step.get("env")
    if not isinstance(needs, dict) or not needs.get("name") or not needs.get("session"):
        return "the step does not name a chat and its session id"
    if commands_problem(step.get("commands")):
        return commands_problem(step.get("commands"))
    if not isinstance(env, dict) or not all(isinstance(key, str) and isinstance(value, str)
                                            for key, value in env.items()):
        return "the step env is not a map of strings"
    if not limit_ok(step.get("limit_seconds")):
        return "the step has no time limit"
    if not isinstance(step.get("files"), dict) or SELF not in step["files"]:
        return (f"the step does not list this runner ({SELF}) in its files, so it was armed for another hub "
                "version. Write it again for this version and arm it again")
    return None


def files_problem(listed):
    for path, wanted in listed.items():
        try:
            got = file_hash(path)
        except OSError:
            return f"a listed file is missing ({path})"
        if got != wanted:
            return f"a listed file changed ({path})"
    return None


def check(step, digest, name=None, session=None):
    """Raise Refused with the reason unless the step may arm or run."""
    step_id = step["id"]
    where = finished_in(step_id)
    if where:
        raise Refused(f"step {step_id} is in {where}/ and never runs again")
    if step_hash(step) != digest:
        raise Refused("its step file does not match the approved hash")
    if not command_allowed(arm_command(step_id, digest)):
        raise Refused(f"the exact allow rule is not in settings.json ({rule_for(step_id, digest)})")
    problem = shape_problem(step) or files_problem(step["files"])
    if problem:
        raise Refused(problem)
    if name is not None and step["needs"]["name"] != name:
        raise Refused(f"the step is for {step['needs']['name']}, not {name}")
    if session is not None and step["needs"]["session"] != session:
        raise Refused(f"the step is for session {step['needs']['session']}, not {session}")


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(temporary, path)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def step_or_none(step_id):
    try:
        return load_step(step_id)
    except Refused:
        return None


def skip_note(line):
    print(line, file=sys.stderr)


def armed(name=None, on_skip=skip_note):
    """The armed steps, oldest arm first, as (queue record, step or None).

    A step whose file is malformed is left out, so it never runs, and on_skip
    gets one line that names it and why.
    """
    try:
        entries = sorted(entry for entry in os.listdir(folder("armed")) if entry.endswith(".json"))
    except OSError:
        return []
    records = [read_json(os.path.join(folder("armed"), entry)) for entry in entries]
    records = [record for record in records if isinstance(record, dict) and isinstance(record.get("id"), str)]
    pairs = [(record, step_or_none(record["id"])) for record in records]
    problems = {record["id"]: malformed(step) for record, step in pairs if step is not None and malformed(step)}
    for step_id, why in problems.items():
        on_skip(f"gap step {step_id} is skipped, {why}")
    wanted = [(record, step) for record, step in pairs if record["id"] not in problems
              and (name is None or (step is not None and step["needs"].get("name") == name))]
    return sorted(wanted, key=lambda pair: (pair[0].get("armed_at", 0), pair[0]["id"]))


def move(step_id, where, data):
    write_json(os.path.join(folder(where), step_id + ".json"), data)
    remove(os.path.join(folder("armed"), step_id + ".json"))


def remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


# running

def group_alive(group):
    """Whether group still holds a process that runs. A zombie has exited and only waits for its parent,
    and a PID 1 in a container may never reap it."""
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    states = group_states(group)
    # No /proc, or a /proc that lists none of a group the kernel still knows, can not show it ended
    return not states or any(state != "Z" for state in states)


def stat_fields(raw):
    """State, parent and group from the bytes of a /proc stat line, or None when it can not be read.

    The process name in brackets may hold any bytes, so it is decoded with replacements.
    """
    _name, close, rest = raw.decode("utf-8", "replace").rpartition(")")
    fields = rest.split()[:3]
    return fields if close and len(fields) == 3 else None


def process_fields(entry):
    """State, parent and group of one /proc entry, or None when it is gone or unreadable."""
    try:
        with open(f"/proc/{entry}/stat", "rb") as handle:
            return stat_fields(handle.read())
    except OSError:
        return None


def group_states(group):
    """The state letter of each process in group, from /proc. None without /proc, as on macOS,
    where launchd reaps an orphan at once."""
    if not os.path.isdir("/proc"):
        return None
    fields = (process_fields(entry) for entry in os.listdir("/proc") if entry.isdigit())
    return [found[0] for found in fields if found and found[2] == str(group)]


def kill_group(group, first=signal.SIGTERM):
    """Send first, then SIGKILL after the grace time if the group still holds a process. True when it is empty."""
    for sent, wait in ((first, GRACE), (signal.SIGKILL, 1.0)):
        try:
            os.killpg(group, sent)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        end = time.time() + wait
        while time.time() < end:
            if not group_alive(group):
                return True
            time.sleep(0.05)
    return not group_alive(group)


class Groups:
    """The groups file: one line per live step process group, 'GROUP START_EPOCH'."""

    def __init__(self, path):
        self.path, self.lines = path, []
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.write()

    def write(self):
        temporary = self.path + ".tmp"
        with open(temporary, "w") as handle:
            handle.write("".join(line + "\n" for line in self.lines))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.path)

    def add(self, group, start):
        self.lines = [*self.lines, "%d %d" % (group, int(start))]
        self.write()

    def drop(self, group):
        self.lines = [line for line in self.lines if not line.startswith("%d " % group)]
        self.write()


STOP = {"asked": False}


def on_term(_signum, _frame):
    STOP["asked"] = True


def run_command(command, step, env, log, groups, deadline):
    """Run one command in its own process group. Returns None when it went well, else why not."""
    try:
        child = subprocess.Popen(command, cwd=env.get("HOME") or os.path.expanduser("~"), env=env,
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                 start_new_session=True, close_fds=True)
    except OSError as error:
        return f"could not start {command[0]} ({error})"
    group = child.pid
    groups.add(group, time.time())
    reason = None
    while child.poll() is None:
        if STOP["asked"]:
            reason = "stopped by the restart"
        elif time.time() >= deadline:
            reason = f"ran past its limit of {step['limit_seconds']} s"
        if reason:
            kill_group(group)
            child.wait()
            break
        time.sleep(0.05)
    if reason is None:
        end = time.time() + 0.5
        while group_alive(group) and time.time() < end:
            time.sleep(0.05)
        if group_alive(group):
            kill_group(group, signal.SIGKILL)
            reason = "it left a process behind, which was killed"
        elif child.returncode != 0:
            reason = f"{os.path.basename(command[0])} exited {child.returncode}"
    if not group_alive(group):
        groups.drop(group)
    return reason


def run_step(step, run_dir, groups, name, session):
    """Run the step's commands in order. Returns (ok, reason)."""
    env = {**step["env"], "GAP_STEP_ID": step["id"], "GAP_STEP_STOPPED_NAME": name,
           "GAP_STEP_STOPPED_SESSION": session}
    deadline = time.time() + step["limit_seconds"]
    with open(os.path.join(run_dir, step["id"] + ".log"), "ab") as log:
        for command in step["commands"]:
            # A stop that came while the last command was ending must not start the next one
            if STOP["asked"]:
                log.write(b"gap step: stopped by the restart\n")
                return False, "stopped by the restart"
            log.write(("$ %s\n" % " ".join(command)).encode())
            log.flush()
            reason = run_command(command, step, env, log, groups, deadline)
            if reason:
                log.write(("gap step: %s\n" % reason).encode())
                return False, reason
    return True, ""


def run_one(record, step, run_dir, groups, args):
    """One armed step: checked, run and filed. Returns its result."""
    step_id = record["id"]
    started = time.time()
    if STOP["asked"]:
        return {"id": step_id, "status": "not started", "reason": "the restart stopped the gap first"}
    try:
        if step is None:
            raise Refused("its step file is gone")
        check(step, record.get("hash", ""), args.stopped, args.session)
    except Refused as error:
        move(step_id, "failed", {"id": step_id, "refused": str(error), "at": time.time()})
        return {"id": step_id, "status": "refused", "reason": str(error)}
    if step.get("once"):
        # Out of armed/ before it starts, so a runner cut off mid-step never starts it again without a new arm
        move(step_id, "failed", {"id": step_id, "status": "failed", "reason": "started, did not finish",
                                 "at": time.time()})
    ok, reason = run_step(step, run_dir, groups, args.stopped, args.session)
    result = {"id": step_id, "status": "ok" if ok else "failed", "reason": reason,
              "seconds": int(time.time() - started), "log": os.path.join(run_dir, step_id + ".log")}
    if step.get("once"):
        move(step_id, "done" if ok else "failed", {**result, "at": time.time()})
        if ok:
            remove(os.path.join(folder("failed"), step_id + ".json"))
    return result


def cmd_run(args):
    signal.signal(signal.SIGTERM, on_term)
    run_dir = os.path.join(folder("runs"), time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}")
    os.makedirs(run_dir, exist_ok=True)
    out = args.out or run_dir
    groups = Groups(os.path.join(out, "gap-groups"))
    queue = armed(args.stopped)
    results = []
    for record, step in queue:
        results = [*results, run_one(record, step, run_dir, groups, args)]
        # Each result is on disk at once, so a gap cut off later still reports the steps that ended
        write_json(os.path.join(out, "gap-result.json"), {"stopped": args.stopped, "steps": results})
    write_json(os.path.join(out, "gap-result.json"), {"stopped": args.stopped, "steps": results})
    print("; ".join(f"{result['id']} {result['status']}" for result in results) or
          f"No gap steps armed for {args.stopped}")
    return 0


# the sweep

def seconds_of(elapsed):
    """ps etime, [[dd-]hh:]mm:ss, in seconds."""
    days, _, clock = elapsed.rpartition("-")
    seconds = 0
    for unit in clock.split(":"):
        seconds = seconds * 60 + int(unit)
    return seconds + int(days or 0) * 86400


def step_pids(groups, since):
    """Processes in the given groups that started at or after since (from ps etime, whole seconds)."""
    program = "/bin/ps" if os.path.exists("/bin/ps") else "ps"
    listed = subprocess.run([program, "-A", "-o", "pid=,pgid=,etime=,stat="], capture_output=True, text=True,
                            timeout=15, check=True)
    now = time.time()
    rows = [line.split() for line in listed.stdout.splitlines()]
    # etime counts whole seconds on both ends, so it can read up to one second high. Allow that second
    return [int(row[0]) for row in rows
            if len(row) >= 4 and row[0].isdigit() and row[1].isdigit() and int(row[1]) in groups
            and not row[3].startswith("Z") and now - seconds_of(row[2]) >= since - 1]


def signal_until_gone(groups, since, sent, wait):
    pids = step_pids(groups, since)
    for pid in pids:
        try:
            os.kill(pid, sent)
        except OSError:
            pass
    end = time.time() + (wait if pids else 0)
    while time.time() < end and step_pids(groups, since):
        time.sleep(0.1)


def cmd_sweep(args):
    try:
        with open(os.path.join(args.out, "gap-groups"), encoding="utf-8") as handle:
            groups = [int(line.split()[0]) for line in handle.read().splitlines() if line.strip()]
    except (OSError, ValueError, IndexError) as error:
        print(f"left: unknown, the groups file can not be read ({error})")
        return 3
    runner = [args.runner] if args.runner else []
    try:
        # The runner first: on SIGTERM it stops its own step and records why
        signal_until_gone(runner, args.since, signal.SIGTERM, 2 * GRACE)
        signal_until_gone(groups + runner, args.since, signal.SIGTERM, GRACE)
        signal_until_gone(groups + runner, args.since, signal.SIGKILL, 1)
        left = sorted({str(group) for group in groups + runner if step_pids([group], args.since)})
    except Exception as error:  # it can not tell, so they count as left
        print(f"left: {', '.join(map(str, groups + runner)) or 'unknown'} (the sweep failed: {error})")
        return 3
    if left:
        print("left: " + ", ".join(left))
        return 3
    print("none left")
    return 0


# the reminder

def reminder_due(record, last, now):
    """Whether a chat an armed step waits for gets a reminder: once per arm, then at most every REMIND_EVERY."""
    if not isinstance(last, dict) or last.get("armed_at") != record.get("armed_at"):
        return True
    return now - float(last.get("at") or 0) >= REMIND_EVERY


def reminders(session, now=None):
    """The ids of armed steps that wait for this session and are due a reminder. Records each reminder given."""
    now = time.time() if now is None else now
    waiting = [record for record, step in armed() if step is not None and step["needs"].get("session") == session]
    due = [record for record in waiting
           if reminder_due(record, read_json(os.path.join(folder("reminded"), record["id"] + ".json")), now)]
    for record in due:
        write_json(os.path.join(folder("reminded"), record["id"] + ".json"),
                   {"armed_at": record.get("armed_at"), "at": now})
    return [record["id"] for record in due]


# the other commands

def cmd_arm(args):
    try:
        step = load_step(args.id)
        check(step, args.hash)
    except Refused as error:
        print(f"Not armed, {error}", file=sys.stderr)
        return 1
    write_json(os.path.join(folder("armed"), args.id + ".json"),
               {"id": args.id, "hash": args.hash, "armed_at": time.time()})
    remove(os.path.join(folder("reminded"), args.id + ".json"))
    print(f"Armed gap step {args.id} for {step['needs']['name']}")
    return 0


def cmd_revoke(args):
    if not valid_id(args.id):
        print("bad step id", file=sys.stderr)
        return 2
    step = step_or_none(args.id)
    rule = rule_for(args.id, step_hash(step)) if step else f"Bash({arm_command(args.id, '<hash>')})"
    os.makedirs(folder("revoked"), exist_ok=True)
    open(os.path.join(folder("revoked"), args.id), "a").close()
    remove(os.path.join(folder("armed"), args.id + ".json"))
    print(f"Revoked gap step {args.id}. It never runs again. settings.json was not changed. A settings change "
          f"may remove this line from permissions.allow: {rule}")
    return 0


def cmd_budget(args):
    print(sum(step["limit_seconds"] for _, step in armed(args.stopped)
              if isinstance(step.get("limit_seconds"), int)))
    return 0


def cmd_rule(args):
    try:
        print(rule_for(args.id, step_hash(load_step(args.id))))
    except Refused as error:
        print(error, file=sys.stderr)
        return 1
    return 0


def listed(record, step):
    return {"id": record["id"], "name": (step or {}).get("needs", {}).get("name"),
            "limit_seconds": (step or {}).get("limit_seconds", 0), "armed_at": record.get("armed_at", 0),
            "step_file": step is not None}


def cmd_list(args):
    rows = [listed(record, step) for record, step in armed(args.stopped)]
    if args.json:
        print(json.dumps(rows))
        return 0
    for row in rows:
        print(f"{row['id']} for {row['name']}, limit {row['limit_seconds']} s, armed "
              f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(row['armed_at']))}"
              if row["step_file"] else f"{row['id']} (its step file is gone)")
    return 0


def parser():
    top = argparse.ArgumentParser(prog="gap_steps.py", description=__doc__.splitlines()[0])
    verbs = top.add_subparsers(dest="verb", required=True)
    arm = verbs.add_parser("arm")
    arm.add_argument("id")
    arm.add_argument("hash")
    run = verbs.add_parser("run")
    run.add_argument("--stopped", required=True)
    run.add_argument("--session", required=True)
    run.add_argument("--out")
    verbs.add_parser("revoke").add_argument("id")
    verbs.add_parser("budget").add_argument("--stopped", required=True)
    verbs.add_parser("rule").add_argument("id")
    listing = verbs.add_parser("list")
    listing.add_argument("--stopped")
    listing.add_argument("--json", action="store_true")
    sweep = verbs.add_parser("sweep")
    sweep.add_argument("--out", required=True)
    sweep.add_argument("--since", type=float, required=True)
    sweep.add_argument("--runner", type=int)
    return top


def main(argv):
    args = parser().parse_args(argv)
    return {"arm": cmd_arm, "run": cmd_run, "revoke": cmd_revoke, "budget": cmd_budget, "rule": cmd_rule,
            "list": cmd_list, "sweep": cmd_sweep}[args.verb](args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

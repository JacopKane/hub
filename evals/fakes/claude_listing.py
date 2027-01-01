#!/usr/bin/env -S python3 -S
"""Stand-in for `claude` that serves `claude agents --json` from a file the test writes.

It skips Python's site step (-S) and answers a listing before its other imports, so on a busy machine a listing
stays under hub's 1.5 s limit more often.

$HUB_FAKE_LISTING holds {"rows": [...], "delay": seconds, "exit": code}, and "raw" prints
its text in place of the rows. "then" holds the listing for every later call, which replaces this one as soon
as one call has read its rows.
Each listing call adds a line to the same path plus ".calls" once it has read its rows. `--version`
prints the same path plus ".version" when the test wrote one. A `--bg` launch
adds {"args", "cwd"} as one JSON line to the same path plus ".launches" and
starts nothing, so a test can see how a chat was brought back. "background" in
the listing holds {session: pid} for chats that ran in the background before.
A `--bg --resume` of one shows it live under that pid. As Claude Code 2.1.346
does, it wakes the same session when it gets no flags, and with flags it
starts a copy with a new session id and prints the copy's short id. Every other
call goes to the recorded replay beside this file (claude-replay), so a test
still never reaches a real sign-in or a live chat. A call with --session-id goes to the fake chat that
$HUB_FAKE_CHAT names (claude_chat.py), when a test sets it, under the same pid.

With HUB_FAKE_BG=1 a `--bg` or `--background` launch without --resume starts a background chat as the lab saw
Claude Code do it, and `stop <short>` and `rm <short>` act on one. The chat gets a new id, its short id is the
first 8 characters, and nothing stays running. Its env is this process's env without CLAUDE_HUB_PRIVATE_CHAT and
CLAUDE_CODE_SKIP_PROMPT_HISTORY, plus the "env" of the last --settings (inline JSON or a file's path), plus
CLAUDE_JOB_DIR=<Claude folder>/jobs/<short>. With `--worktree <name>` it adds the worktree
<repo>/.claude/worktrees/<name> on the branch worktree-<name>, locks it with a reason that names its pid, and runs
there. It writes jobs/<short>/state.json with no worktreePath, runs every SessionStart hook of $HUB_FAKE_PLUGIN
with the source "startup" and prints "backgrounded · <short>". When "started_background" in the listing maps the
launch's -n name to a pid, the listing gets a new idle background row with that name, the new id and that pid
(listed_live). `stop` runs SessionEnd with the reason "other" for
that chat, after $HUB_FAKE_STOP_DELAY seconds when set, and `rm` deletes jobs/<short> and `git worktree remove`s
the worktree its state.json names in worktreePath, if any, and deletes the branch it names in worktreeBranch
(remove_background). Each call adds one JSON line to the same path
plus ".bg.jsonl": {"started", "short", "args", "env", "cwd", "answers"}, {"stopped", "args", "answers"} or
{"removed", "args"}. A `-p` or `--print` run without --session-id runs as a foreground chat in the caller's shell
(print_run) and adds {"printed", "args", "env", "cwd", "files", "answers"}.
"""
import json
import os
import sys
import time


def answer_listing():
    path = os.environ["HUB_FAKE_LISTING"]
    with open(path) as handle:
        listing = json.load(handle)
    if "then" in listing:  # the rows are read, so the next call already gets the listing that follows
        with open(path + ".new", "w") as handle:
            json.dump(listing["then"], handle)
        os.replace(path + ".new", path)
    with open(path + ".calls", "a") as handle:  # counted once the rows are read, so a test can wait on the count
        handle.write("call\n")
    time.sleep(listing.get("delay", 0))
    if listing.get("exit"):
        print("claude agents: failed", file=sys.stderr)
        sys.exit(listing["exit"])
    if "raw" in listing:  # a reply that is not a list, or not JSON at all
        sys.stdout.write(listing["raw"])
    else:
        print(json.dumps(listing["rows"]))
    sys.exit(0)


if sys.argv[1:] == ["agents", "--json"]:  # answered before the other imports, which only the other calls need
    answer_listing()

import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import uuid  # noqa: E402

PRIVATE_VARIABLES = ("CLAUDE_HUB_PRIVATE_CHAT", "CLAUDE_CODE_SKIP_PROMPT_HISTORY")


def claude_folder():
    return os.path.realpath(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.environ["HOME"], ".claude"))


def background_log(entry):
    with open(os.environ["HUB_FAKE_LISTING"] + ".bg.jsonl", "a") as handle:
        handle.write(json.dumps(entry) + "\n")


def background_chats():
    try:
        with open(os.environ["HUB_FAKE_LISTING"] + ".bg.jsonl") as handle:
            return [json.loads(line) for line in handle if '"started"' in line]
    except FileNotFoundError:
        return []


def settings_env(arguments):
    """The "env" of the last --settings, which is inline JSON or a file's path. Only the last one counts."""
    last = None
    for place, word in enumerate(arguments):
        if word == "--settings" and place + 1 < len(arguments):
            last = arguments[place + 1]
        elif word.startswith("--settings="):
            last = word.split("=", 1)[1]
    if last is None:
        return {}
    if not last.lstrip().startswith("{"):
        with open(last) as handle:
            last = handle.read()
    return {key: str(value) for key, value in json.loads(last).get("env", {}).items()}


def run_hooks(event, session, cwd, env, **fields):
    """Run every hook of the event in the plugin's hooks.json, one after the other, and return what each printed."""
    plugin = os.environ["HUB_FAKE_PLUGIN"]
    with open(os.path.join(plugin, "hooks", "hooks.json")) as handle:
        groups = json.load(handle)["hooks"].get(event, [])
    transcript = os.path.join(claude_folder(), "projects", re.sub(r"[^A-Za-z0-9]", "-", cwd), session + ".jsonl")
    data = json.dumps({"session_id": session, "transcript_path": transcript, "cwd": cwd,
                       "permission_mode": "default", "hook_event_name": event, **fields})
    hook_env = dict(env, CLAUDE_PLUGIN_ROOT=plugin, CLAUDE_PROJECT_DIR=cwd)
    answers = []
    for hook in (hook for group in groups for hook in group["hooks"]):
        done = subprocess.run(["sh", "-c", hook["command"]], cwd=cwd, env=hook_env, input=data,
                              capture_output=True, text=True, timeout=60)
        answers.append({"command": hook["command"], "code": done.returncode, "stdout": done.stdout,
                        "stderr": done.stderr})
    return answers


def add_worktree(cwd, name):
    """Add and lock <repo>/.claude/worktrees/<name> on the branch worktree-<name>, and return its path."""
    repo = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True, text=True,
                          check=True).stdout.strip()
    path = os.path.join(repo, ".claude", "worktrees", name)
    subprocess.run(["git", "worktree", "add", path, "-b", f"worktree-{name}"], cwd=repo, capture_output=True,
                   check=True)
    subprocess.run(["git", "worktree", "lock", "--reason", f"claude session {name} (pid {os.getpid()})", path],
                   cwd=repo, capture_output=True, check=True)
    return os.path.realpath(path)


def start_background(arguments):
    session = str(uuid.uuid4())
    short = session[:8]
    job = os.path.join(claude_folder(), "jobs", short)
    env = {key: value for key, value in os.environ.items() if key not in PRIVATE_VARIABLES}
    env.update(settings_env(arguments), CLAUDE_JOB_DIR=job)
    cwd = os.path.realpath(os.getcwd())
    if "--worktree" in arguments[:-1]:
        cwd = add_worktree(cwd, arguments[arguments.index("--worktree") + 1])
    os.makedirs(job, exist_ok=True)
    with open(os.path.join(job, "state.json"), "w") as handle:
        json.dump({"sessionId": session, "cwd": cwd}, handle)
    answers = run_hooks("SessionStart", session, cwd, env, source="startup")
    background_log({"started": session, "short": short, "args": arguments, "env": env, "cwd": cwd,
                    "answers": answers})
    listed_live(session, launched_name(arguments), cwd)
    print(f"backgrounded · {short}")


def launched_name(arguments):
    """The -n or --name value of the launch, or None."""
    for place, word in enumerate(arguments[:-1]):
        if word in ("-n", "--name"):
            return arguments[place + 1]
    return next((word.split("=", 1)[1] for word in arguments if word.startswith("--name=")), None)


def listed_live(session, name, cwd):
    """Add a new idle background row for the chat when "started_background" in the listing names a pid for its -n
    name. It is always a new row, never a copy of an old one, which could be interactive."""
    path = os.environ.get("HUB_FAKE_LISTING")
    if not path or not os.path.exists(path):
        return
    with open(path) as handle:
        listing = json.load(handle)
    pid = listing.get("started_background", {}).get(name)
    if name is None or pid is None:
        return
    row = {"cwd": cwd, "kind": "background", "startedAt": int(time.time() * 1000), "sessionId": session,
           "name": name, "pid": pid, "status": "idle"}
    listing["rows"] = listing["rows"] + [row]
    with open(path + ".new", "w") as handle:
        json.dump(listing, handle)
    os.replace(path + ".new", path)


def stop_background(short):
    time.sleep(float(os.environ.get("HUB_FAKE_STOP_DELAY") or 0))  # a stop that takes this many seconds
    chat = next((entry for entry in reversed(background_chats()) if entry["short"] == short), None)
    answers = run_hooks("SessionEnd", chat["started"], chat["cwd"], chat["env"], reason="other") if chat else []
    background_log({"stopped": short, "args": sys.argv[1:], "answers": answers})
    if chat is None:
        print(f"no background session {short}", file=sys.stderr)
        sys.exit(1)


def print_run(arguments):
    """A `claude -p` run in the caller's shell: a new id, the shell's env plus the "env" of the last --settings (the
    shell's own env alone is logged as "process_env"), the files of a new chat, SessionStart with the source "startup", one reply line and SessionEnd with the reason
    "other"."""
    session = str(uuid.uuid4())
    env = dict(os.environ, **settings_env(arguments))
    cwd = os.path.realpath(os.getcwd())
    files = [os.path.join(claude_folder(), "session-env", session, "sessionstart-hook-0.sh"),
             os.path.join(claude_folder(), "debug", session + ".txt")]
    for path in files:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write("print run\n")
    answers = run_hooks("SessionStart", session, cwd, env, source="startup")
    print(f"printed · {session}")
    answers += run_hooks("SessionEnd", session, cwd, env, reason="other")
    background_log({"printed": session, "args": arguments, "env": env, "process_env": dict(os.environ), "cwd": cwd,
                    "files": files, "answers": answers})


def job_worktree(job):
    """(worktreePath, worktreeBranch, cwd) of a job's state.json, each None when it is missing."""
    try:
        with open(os.path.join(job, "state.json")) as handle:
            state = json.load(handle)
        return state.get("worktreePath"), state.get("worktreeBranch"), state.get("cwd")
    except (OSError, ValueError, AttributeError):
        return None, None, None


def remove_background(short):
    """As Claude Code 2.1.357 did in the lab: delete jobs/<short>, and first `git worktree remove` the worktree its
    state.json names in worktreePath, with no force flag, and delete the branch it names in worktreeBranch. git
    takes a worktree whose only extra files are ignored. The lab saw only a branch with no commit of its own go, so
    the fake takes the worst case and deletes the branch whatever it holds."""
    background_log({"removed": short, "args": sys.argv[1:]})
    job = os.path.join(claude_folder(), "jobs", short)
    worktree, branch, cwd = job_worktree(job)
    if isinstance(worktree, str) and os.path.isdir(worktree):
        subprocess.run(["git", "-C", worktree, "worktree", "remove", worktree], capture_output=True)
    if isinstance(worktree, str) and isinstance(branch, str) and isinstance(cwd, str) and os.path.isdir(cwd):
        subprocess.run(["git", "-C", cwd, "branch", "-D", branch], capture_output=True)
    shutil.rmtree(job, ignore_errors=True)


if os.environ.get("HUB_FAKE_BG") == "1":
    arguments = sys.argv[1:]
    if len(arguments) == 2 and arguments[0] in ("stop", "rm"):
        (stop_background if arguments[0] == "stop" else remove_background)(arguments[1])
        sys.exit(0)
    if {"--bg", "--background"} & set(arguments) and "--resume" not in arguments:
        start_background(arguments)
        sys.exit(0)
    if {"-p", "--print"} & set(arguments) and "--session-id" not in arguments:
        print_run(arguments)
        sys.exit(0)

if "--bg" in sys.argv[1:]:
    with open(os.environ["HUB_FAKE_LISTING"] + ".launches", "a") as handle:
        handle.write(json.dumps({"args": sys.argv[1:], "cwd": os.getcwd()}) + "\n")
    with open(os.environ["HUB_FAKE_LISTING"]) as handle:
        listing = json.load(handle)
    session, flags = next(((word, sys.argv[place + 1:]) for place, word in enumerate(sys.argv)
                           if sys.argv[place - 1] == "--resume"), (None, []))
    if session in listing.get("background", {}):
        old = next((row for row in listing["rows"] if row["sessionId"] == session),
                   {"cwd": os.getcwd(), "kind": "background", "sessionId": session, "name": listing["names"][session]})
        live = dict(old, pid=listing["background"][session], status="idle")
        if flags:
            live["sessionId"] = f"{os.getpid():08x}" + session[8:]
            print(f"note: background session {session[:8]} keeps its own saved options, so the flags you passed "
                  f"started a copy as {live['sessionId'][:8]}.")
        listing["rows"] = [row for row in listing["rows"] if row["sessionId"] != live["sessionId"]] + [live]
        with open(os.environ["HUB_FAKE_LISTING"] + ".new", "w") as handle:
            json.dump(listing, handle)
        os.replace(os.environ["HUB_FAKE_LISTING"] + ".new", os.environ["HUB_FAKE_LISTING"])
    sys.exit(0)
if "--session-id" in sys.argv[1:] and os.environ.get("HUB_FAKE_CHAT"):
    os.execv(sys.executable, [sys.executable, os.environ["HUB_FAKE_CHAT"], *sys.argv[1:]])
version_file = os.environ.get("HUB_FAKE_LISTING", "") + ".version"
if sys.argv[1:] == ["--version"] and os.path.exists(version_file):
    with open(version_file) as handle:
        sys.stdout.write(handle.read())
    sys.exit(0)
replay = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude-replay")
os.execv(sys.executable, [sys.executable, replay, *sys.argv[1:]])

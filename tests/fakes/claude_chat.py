#!/usr/bin/env python3
"""Stand-in for an interactive `claude --session-id <id>` chat, for the private chat scenarios.

evals/fakes/claude_listing.py hands a call with --session-id to this file when $HUB_FAKE_CHAT names it, so the process the
launcher starts is this one, under the same pid. It does what the lab saw Claude Code 2.1.355 do, with no model
and no sign-in. Its Claude folder is $CLAUDE_CONFIG_DIR or ~/.claude, and its temp root is claude-<uid> in
$CLAUDE_CODE_TMPDIR, which a test must set, so nothing lands in the real temp folder.

At start it adds one JSON line to $HUB_FAKE_LISTING.chats.jsonl with its arguments, its environment, its pid and
how it found SIGHUP, SIGTERM and SIGINT ("default", "ignored" or "handled"). It writes the files Claude Code
writes for a new chat, session-env/<id>/, debug/<id>.txt and <temp root>/<project>/<id>/. Then it runs every
SessionStart hook of the plugin in $HUB_FAKE_PLUGIN, as its hooks/hooks.json starts them, and prints
{"fake": "ready", "id", "pid", "answers"}.

Then it reads one JSON command per line on stdin and prints one {"fake": ...} line for each:

- {"prompt": text} sends UserPromptSubmit. Without CLAUDE_CODE_SKIP_PROMPT_HISTORY=1 it also adds the prompt to
  the chat's transcript and to history.jsonl, as Claude Code does. With it, it writes neither.
- {"tool": name, "input": {...}} sends PreToolUse, runs the tool and sends PostToolUse. "response" is the tool's
  answer, "agent_id" and "agent_type" mark a call from a subagent, and every other key not listed here goes into
  both hook inputs as it is, such as "mcp_server". A Write writes its file, keeps a copy in file-history/<id>/ and
  answers {"type": "create"} for a new file and {"type": "update"} for one that was there. With "large": true it
  saves a 500 KB output under projects/<project>/<folder>/tool-results/, where <folder> is one random name for
  the whole process, as the lab saw for the chat and its subagents alike. A Bash call names that file in
  tool_response.persistedOutputPath, unless "path_in_response" is false. An mcp__ tool's answer is the error text
  whose first line names the file and ends in a full stop, and a test gives mcp_server as the lab saw it, such as
  {"name": "big", "source": "user"}. "report_path" names the output by that path, as given, and saves it
  at the path's normal form. The reply holds the file's path and the tool's answer. A Bash call with "run": true
  runs its command with sh in the chat's env and folder, and answers with its stdout and stderr. The command is the
  one in PreToolUse's updatedInput when a hook gave one, else the original, and PostToolUse gets that input too.
  So a `claude --bg` inside it reaches claude_listing.py and runs its own hooks.
- {"clear": true} does what /clear does: SessionEnd with the reason "clear", then a new chat under a new id in the
  same process, with the files of a new chat and SessionStart with the source "clear". It prints
  {"fake": "cleared", "id", "answers"}.
- {"exit": reason} sends SessionEnd with that reason, adds {"ended", "reason", "code"} to the same log and
  exits 0, after $HUB_FAKE_EXIT_DELAY seconds when set, as a chat that takes a while to shut down.

With `--worktree <name>` it first adds and locks <repo>/.claude/worktrees/<name> on the branch worktree-<name>
and runs there, as claude_listing.py does for a background chat.

On SIGHUP it sends SessionEnd with the reason "other" and exits 129, as Claude Code did when its tab closed.
When stdin closes it exits 0 and sends nothing.

With $HUB_FAKE_SESSION_END_TIMEOUT set to a number of seconds, a SessionEnd hook that runs longer is killed with
its whole process group at that point, as Claude Code ends a hook at its timeout. Its answer then has the code
"timeout".
"""
import json
import os
import re
import signal
import subprocess
import sys
import uuid

LARGE = ("plum " * 99 + "plum\n") * 1_000  # 500 KB in 1,000 lines


class Hangup(Exception):
    pass


def disposition(number):
    handler = signal.getsignal(number)
    if handler == signal.SIG_IGN:
        return "ignored"
    if handler in (signal.SIG_DFL, signal.default_int_handler):
        return "default"
    return "handled"


def argument_after(flag):
    arguments = sys.argv[1:]
    return arguments[arguments.index(flag) + 1] if flag in arguments[:-1] else None


def project_name(path):
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def add_worktree(name):
    """What `claude --worktree <name>` does first: add <repo>/.claude/worktrees/<name> on the branch
    worktree-<name>, lock it with a reason that names this pid, and run there, as claude_listing.py does for a
    background chat."""
    repo = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                          check=True).stdout.strip()
    path = os.path.join(repo, ".claude", "worktrees", name)
    subprocess.run(["git", "worktree", "add", path, "-b", f"worktree-{name}"], cwd=repo, capture_output=True,
                   check=True)
    subprocess.run(["git", "worktree", "lock", "--reason", f"claude session {name} (pid {os.getpid()})", path],
                   cwd=repo, capture_output=True, check=True)
    os.chdir(path)


session = argument_after("--session-id")
if argument_after("--worktree"):
    add_worktree(argument_after("--worktree"))
cwd = os.path.realpath(os.getcwd())
claude = os.path.realpath(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.environ["HOME"], ".claude"))
temp_root = os.path.join(os.path.realpath(os.environ["CLAUDE_CODE_TMPDIR"]), f"claude-{os.getuid()}")
project = project_name(cwd)
output_folder = os.path.join(claude, "projects", project, str(uuid.uuid4()), "tool-results")
saves_history = os.environ.get("CLAUDE_CODE_SKIP_PROMPT_HISTORY") != "1"
log_path = os.environ["HUB_FAKE_LISTING"] + ".chats.jsonl"
plugin = os.environ["HUB_FAKE_PLUGIN"]
calls = 0


def log(entry):
    with open(log_path, "a") as handle:
        handle.write(json.dumps(entry) + "\n")


def reply(kind, **fields):
    sys.stdout.write(json.dumps({"fake": kind, **fields}) + "\n")
    sys.stdout.flush()


def write_file(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)


def append_line(path, entry):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as handle:
        handle.write(json.dumps(entry) + "\n")


def matches(matcher, tool_name):
    if tool_name is None or not matcher:
        return True
    if re.fullmatch(r"[\w|]+", matcher):
        return tool_name in matcher.split("|")
    return re.search(matcher, tool_name) is not None


def hook_commands(event, tool_name=None):
    with open(os.path.join(plugin, "hooks", "hooks.json")) as handle:
        groups = json.load(handle)["hooks"].get(event, [])
    return [hook["command"] for group in groups if matches(group.get("matcher", ""), tool_name)
            for hook in group["hooks"]]


def hook_input(event, **fields):
    return {"session_id": session, "transcript_path": os.path.join(claude, "projects", project, session + ".jsonl"),
            "cwd": cwd, "permission_mode": "default", "hook_event_name": event, **fields}


def send(event, tool_name=None, **fields):
    """Run every hook of the event at once, as Claude Code does, and return what each printed."""
    env = dict(os.environ, CLAUDE_PLUGIN_ROOT=plugin, CLAUDE_PROJECT_DIR=cwd,
               CLAUDE_CODE_CHILD_NOTES_DIR=os.path.join(temp_root, project, session, "started"))
    data = json.dumps(hook_input(event, **({"tool_name": tool_name} if tool_name else {}), **fields))
    limit = os.environ.get("HUB_FAKE_SESSION_END_TIMEOUT") if event == "SessionEnd" else None
    started = [(command, subprocess.Popen(["sh", "-c", command], cwd=cwd, env=env, stdin=subprocess.PIPE,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                          start_new_session=limit is not None))
               for command in hook_commands(event, tool_name)]
    answers = []
    for command, process in started:
        if limit is not None:
            try:
                out, err = process.communicate(data, timeout=float(limit))
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                answers.append({"command": command, "code": "timeout", "answer": {}, "stderr": ""})
                continue
        else:
            out, err = process.communicate(data, timeout=60)
        try:
            parsed = json.loads(out) if out.strip() else {}
        except ValueError:
            parsed = {"text": out}
        answers.append({"command": command, "code": process.returncode, "answer": parsed, "stderr": err})
    return answers


def random_letters(count, letters="abcdefghijklmnopqrstuvwxyz"):
    return "".join(letters[byte % len(letters)] for byte in os.urandom(count))


def output_name(name):
    """The file name Claude Code 2.1.357 gave a large output: b and eight letters or digits for Bash, as in
    bc2my33tr.txt, and the tool's name with dashes and twelve letters for an MCP tool, as in
    mcp-big-dump-kcrouiazkfkr.txt."""
    if name.startswith("mcp__"):
        return f"{re.sub(r'_+', '-', name)}-{random_letters(12)}.txt"
    if name == "Bash":
        return f"b{random_letters(8, 'abcdefghijklmnopqrstuvwxyz0123456789')}.txt"
    return f"{project_name(name.lower())}-{uuid.uuid4().hex[:12]}.txt"


def mcp_answer(path):
    """Claude Code's answer for a large MCP output, as the lab saw it in PostToolUse: a string whose first line
    names the file and ends in a full stop. The real text goes on with about 1,500 more characters of reading
    advice, which the lab log cut."""
    return (f"Error: result ({len(LARGE):,} characters across {LARGE.count(chr(10)):,} lines) exceeds maximum "
            f"allowed tokens. Output has been saved to {path}.\nFormat: Plain text\nUse offset and limit parameters "
            "to read specific portions of the file, search within it for specific content, and jq to make "
            "structured queries.\nREQUIREMENTS FOR SUMMARIZATION/ANALYSIS/REVIEW:\n")


def large_output(name, options):
    """Save a large output where Claude Code saves it, and return (the path it reports, the path it saved)."""
    if "report_path" in options:
        return options["report_path"], os.path.normpath(options["report_path"])
    path = os.path.join(output_folder, output_name(name))
    return path, path


def run_tool(name, tool_input, options):
    """The tool's answer and the large output's path, if it saved one."""
    if name == "Write":
        path = tool_input["file_path"]
        kind = "update" if os.path.exists(path) else "create"
        write_file(path, tool_input.get("content", ""))
        write_file(os.path.join(claude, "file-history", session, f"{uuid.uuid4().hex[:16]}@v1"),
                   tool_input.get("content", ""))
        return {"type": kind, "filePath": path, "content": tool_input.get("content", ""), "structuredPatch": []}, None
    if name == "Bash" and options.get("run"):
        # Claude Code's Bash tool runs bash or zsh, where time is a keyword. A plain sh, such as dash, has no time.
        done = subprocess.run(["bash", "-c", tool_input["command"]], cwd=cwd, env=os.environ, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=120)
        return {"stdout": done.stdout, "stderr": done.stderr, "interrupted": False, "isImage": False}, None
    response = options.get("response", {"stdout": "done", "stderr": "", "interrupted": False, "isImage": False})
    if not options.get("large"):
        return response, None
    reported, saved = large_output(name, options)
    write_file(saved, LARGE)
    if name.startswith("mcp__"):
        return mcp_answer(reported), saved
    if options.get("path_in_response", True):
        response = dict(response, stdout=LARGE[:2000], persistedOutputPath=reported)
    return response, saved


def updated_input(answers):
    """The updatedInput a PreToolUse hook gave, or None."""
    for answer in answers:
        output = answer["answer"].get("hookSpecificOutput") if isinstance(answer["answer"], dict) else None
        if isinstance(output, dict) and "updatedInput" in output:
            return output["updatedInput"]
    return None


def tool_call(command):
    global calls
    calls += 1
    name, tool_input = command["tool"], command.get("input", {})
    known = {"tool", "input", "response", "large", "path_in_response", "report_path", "run"}
    extra = {key: value for key, value in command.items() if key not in known}
    shared = dict(tool_input=tool_input, tool_use_id=f"toolu_fake{calls:018d}", **extra)
    before = send("PreToolUse", name, **shared)
    if command.get("run"):
        tool_input = updated_input(before) or tool_input
        shared["tool_input"] = tool_input
    response, saved = run_tool(name, tool_input, command)
    after = send("PostToolUse", name, tool_response=response, **shared)
    reply("tool", path=saved, response=response, answers=before + after)


def prompt(text):
    answers = send("UserPromptSubmit", prompt=text)
    if saves_history:
        append_line(os.path.join(claude, "projects", project, session + ".jsonl"),
                    {"type": "user", "sessionId": session, "message": {"role": "user", "content": text}})
        append_line(os.path.join(claude, "history.jsonl"), {"display": text, "project": cwd, "sessionId": session})
    reply("prompt", answers=answers)


def end(reason, code):
    send("SessionEnd", reason=reason)
    log({"ended": session, "reason": reason, "code": code})
    import time

    time.sleep(float(os.environ.get("HUB_FAKE_EXIT_DELAY") or 0))
    sys.exit(code)


def files_of_a_new_chat():
    write_file(os.path.join(claude, "session-env", session, "sessionstart-hook-0.sh"), "")
    write_file(os.path.join(claude, "debug", session + ".txt"), "startup\n")
    write_file(os.path.join(temp_root, project, session, "tasks", "started.output"), "")


def clear():
    """/clear: SessionEnd with the reason "clear" for the chat, then a new chat under a new id in the same process,
    with its own large-output folder, as the lab saw. Its SessionStart has the source "clear"."""
    global session, output_folder
    ended = send("SessionEnd", reason="clear")
    session = str(uuid.uuid4())
    output_folder = os.path.join(claude, "projects", project, str(uuid.uuid4()), "tool-results")
    files_of_a_new_chat()
    reply("cleared", id=session, answers=ended + send("SessionStart", source="clear"))


def on_hangup(*_):
    raise Hangup()


log({"started": session, "args": sys.argv[1:], "env": dict(os.environ), "pid": os.getpid(),
     "signals": {name: disposition(getattr(signal, name)) for name in ("SIGHUP", "SIGTERM", "SIGINT")}})
signal.signal(signal.SIGHUP, on_hangup)
files_of_a_new_chat()
reply("ready", id=session, pid=os.getpid(), answers=send("SessionStart", source="startup"))
try:
    while True:
        line = sys.stdin.readline()
        if not line:
            sys.exit(0)
        command = json.loads(line)
        if "exit" in command:
            end(command["exit"], 0)
        elif "prompt" in command:
            prompt(command["prompt"])
        elif "clear" in command:
            clear()
        else:
            tool_call(command)
except Hangup:
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    end("other", 129)

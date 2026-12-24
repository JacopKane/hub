#!/usr/bin/env python3
"""private-chat: start a Claude Code chat that hub keeps nothing of and deletes when it ends.

    ~/.local/state/claude-hub/private-chat
    ~/.local/state/claude-hub/private-chat --model sonnet --add-dir ../notes "first prompt"

It takes only a model, a permission mode, added folders, a worktree name and one first prompt, and refuses every
other flag, so
nothing can resume, fork or print a chat, or turn Remote Control back on. It writes the record
<state>/private_chats/<id>.json as "starting" and starts `claude --session-id <id>` with Remote Control off at
start, CLAUDE_HUB_PRIVATE_CHAT=<id> and CLAUDE_CODE_SKIP_PROMPT_HISTORY=1 in claude's environment only. The
chat's first SessionStart arms the record (private_chats.arm). After claude exits, a record that never armed is
dropped and every file kept. A running or deleted one leads to the checked delete (private_chats.delete).

SIGHUP, SIGTERM and SIGINT get a Python handler that does nothing, so a closed tab does not stop this launcher
before claude ends, and claude starts with them at their defaults. It never kills claude and never stops waiting.
"""
import os
import signal
import subprocess
import sys
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
                                "lib"))

from hub import files, links, private_chats, sessions  # noqa: E402

SIGNALS = (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)
WITH_VALUE = ("--model", "--permission-mode", "--add-dir", "--worktree")
NPM_WRAPPER = "cli-wrapper.cjs"
REMOTE_CONTROL_OFF = '{"remoteControlAtStartup": false}'
TEXT = os.path.join(files.PARTS_DIR, "core", "text")
FLAG_REFUSED = ("private-chat refused {flag}, so no chat started. It takes only --model, --permission-mode, "
                "--add-dir, --worktree and one first prompt.")


class Refused(Exception):
    pass


def claude_arguments(words):
    """claude's arguments for the launcher's own, the first prompt first. Raises Refused for anything else."""
    options, prompts, index = [], [], 0
    while index < len(words):
        word = words[index]
        name, equals, value = word.partition("=")
        if name in WITH_VALUE and equals and value:
            options += [name, value]
        elif word in WITH_VALUE and index + 1 < len(words) and not words[index + 1].startswith("-"):
            options += [word, words[index + 1]]
            index += 1
        elif word.startswith("-") or prompts:
            raise Refused(FLAG_REFUSED.format(flag=name if word.startswith("-") else "a second prompt"))
        else:
            prompts.append(word)
        index += 1
    return prompts, options


def is_npm_wrapper():
    """Whether the claude on PATH runs through node's cli-wrapper.cjs, so node sits between claude and this
    launcher and the chat could never be armed."""
    import shutil

    found = shutil.which("claude")
    return bool(found) and os.path.basename(os.path.realpath(found)) == NPM_WRAPPER


def text(name):
    return (files.read_text(os.path.join(TEXT, name)) or "").strip()


def say(line):
    """Print a line, and ignore a tab that closed."""
    try:
        print(line, flush=True)
    except OSError:
        pass


def wait(child):
    while True:
        try:
            return child.wait()
        except InterruptedError:
            continue


def at_defaults():
    for number in SIGNALS:
        signal.signal(number, signal.SIG_DFL)


def temp_root():
    """The realpath of Claude Code's temp root, claude-<uid> in CLAUDE_CODE_TMPDIR or /tmp. The arm takes the
    one Claude Code reports, when it reports one for this chat."""
    folder = os.environ.get("CLAUDE_CODE_TMPDIR") or "/tmp"
    return os.path.join(os.path.realpath(folder), f"claude-{os.getuid()}")


def run(words):
    try:
        prompts, options = claude_arguments(words)
    except Refused as refusal:
        print(refusal, file=sys.stderr)
        return 2
    if is_npm_wrapper():
        print(text("private_chat_npm.md"), file=sys.stderr)
        return 1
    for number in SIGNALS:
        signal.signal(number, lambda *_: None)
    session = str(uuid.uuid4())
    claude_dir = os.path.realpath(links.claude_dir())
    own = sessions.process_info(os.getpid()) or {}
    record = {"id": session, "state": private_chats.STARTING, "claude_dir": claude_dir, "temp_dir": temp_root(),
              "launcher_pid": os.getpid(), "launcher_start": own.get("start")}
    with files.locked(), files.locked(private_chats.LOCK):
        files.write_json(private_chats.record_path(session), record)
    env = dict(os.environ, **{private_chats.VARIABLE: session, private_chats.SKIP_HISTORY: "1"})
    try:
        child = subprocess.Popen(["claude", *prompts, "--session-id", session, "--settings", REMOTE_CONTROL_OFF,
                                  *options], env=env, preexec_fn=at_defaults)
    except OSError as error:  # no chat ran, so its starting record goes and nothing is deleted
        private_chats.end_of_launch(session, claude_dir, None)
        print(f"private-chat could not start claude ({error.strerror or error}).", file=sys.stderr)
        return 127
    start = (sessions.process_info(child.pid) or {}).get("start")
    code = wait(child)
    state, lines = private_chats.end_of_launch(session, claude_dir, (child.pid, start))
    for line in [*lines, *([text("private_chat_kept.md")] if state == private_chats.STARTING else [])]:
        say(line)
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))

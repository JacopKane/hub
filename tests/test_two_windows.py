"""One chat open in two windows: what one window does leaves the other window's work alone.

Claude Code lets one session run in two terminals at once. Each window is its
own process, and both send the same session id and transcript path. Here each
window is a stand-in chat process (tests/fakes/chat_process.py) with its own
inbox, and each of its hook events runs through sh as its own child, as
Claude Code runs a hook. The events are the captured payloads under
hook_input/claude_code, fed to the real dispatcher. The checks read the chat
board, the task list's files and the restart part's own job lookup.
"""
import json
import os
import subprocess
import sys
import threading

import pytest

from chats import Chats
from conftest import load_fixture
from steps import and_, given, then, when

CHAT = "GARDEN"
AGENT = "a2a7db315f2641a17"  # the agent in PostToolUse.Agent.background.json
SHELL = "bda1d6dpj"  # the shell in PostToolUse.Bash.background.json
QUESTION = "toolu_lab0002"  # the dialog in PreToolUse.AskUserQuestion.json


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def transcript(home):
    path = os.path.join(home.root, ".claude", "projects", "demo", CHAT + ".jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        open(path, "w").close()
    return path


def payload(home, *fixture, **changes):
    """A captured hook input, as this chat's window sends it."""
    data = load_fixture("claude_code", *fixture)
    data.update(session_id=CHAT, cwd=home.work, transcript_path=transcript(home), session_title=CHAT)
    data.update(changes)
    return data


def send(home, window, event, *fixture, **changes):
    """Send one hook event from inside the window's process, and check that hub logged no error."""
    data = payload(home, *fixture, **changes) if fixture else payload(home, "UserPromptSubmit.json", **changes)
    data["hook_event_name"] = event
    code, out, err = window.hook(event, data)
    assert code == 0, out + err
    assert home.errors() == ""


def close(home, window):
    """The window closes: Claude Code sends its SessionEnd while the process still runs, then the process ends."""
    send(home, window, "SessionEnd", "UserPromptSubmit.json", reason="prompt_input_exit")
    window.end()


def open_two_windows(home, chats):
    """GARDEN starts in a first window, then the same session opens in a second one."""
    home.install()
    first = chats.start(CHAT, title=CHAT, live=True, inbox=True, commands=True, window="first")
    second = chats.start(CHAT, title=CHAT, live=True, inbox=True, commands=True, window="second")
    return first, second


def at_once(home, *steps):
    """Run each step in its own thread at the same moment, and check that each one finished without an error."""
    failures = []

    def run(step):
        try:
            step()
        except Exception as error:  # the main thread reports it
            failures.append(error)

    threads = [threading.Thread(target=run, args=(step,)) for step in steps]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    assert failures == []
    assert not any(thread.is_alive() for thread in threads)
    assert home.errors() == ""


def add_row(home, window, text):
    """The chat adds a row to its board line, as its Bash tool runs `hub board task add`."""
    code, out, err = window.run([sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"),
                                 "board", "task", "add", text])
    assert code == 0, out + err


def card(home):
    """GARDEN's card on the board, or None when the board has no card for it."""
    board = json.loads(home.step("board", "--json").stdout)
    return next((card for card in board["cards"] if card["session"] == CHAT), None)


def task(home, task_id):
    with open(os.path.join(home.state, "task_list", "tasks", task_id + ".json")) as handle:
        return json.load(handle)


def task_states(home):
    folder = os.path.join(home.state, "task_list", "tasks")
    found = {}
    for name in sorted(os.listdir(folder)):
        if name.endswith(".json"):
            with open(os.path.join(folder, name)) as handle:
                data = json.load(handle)
            found[data["id"]] = (data["state"], data["outcome"])
    return found


def restart_view(home):
    """What the restart part reads before it stops a chat: its running jobs, and whether it has an open task."""
    restart = os.path.join(home.plugin, "parts", "restart")
    code = (f"import json, sys; sys.path.insert(0, {restart!r}); import restart; "
            f"print(json.dumps([restart.running_jobs({CHAT!r}), {CHAT!r} in restart.open_task_sessions()]))")
    done = subprocess.run([sys.executable, "-I", "-c", code], env=home.env, cwd=home.work, capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    jobs, busy = json.loads(done.stdout)
    return jobs, busy


def record(home):
    path = os.path.join(home.state, "sessions", CHAT + ".json")
    if not os.path.exists(path):
        return None
    with open(path) as handle:
        return json.load(handle)


def test_the_older_window_closes_and_the_card_the_rows_and_the_running_agent_stay(home, chats):
    with given("GARDEN runs in two windows, the first one starts a background shell, the second one a background "
               "agent, and GARDEN adds a row"):
        first, second = open_two_windows(home, chats)
        send(home, first, "PostToolUse", "tasks", "PostToolUse.Bash.background.json")
        send(home, second, "PostToolUse", "tasks", "PostToolUse.Agent.background.json")
        add_row(home, second, "Water the beds")
    with then("hub's record lists both windows"):
        assert sorted(entry["pid"] for entry in record(home)["windows"]) == sorted([first.pid, second.pid])
    with when("the first window, the older one, closes"):
        close(home, first)
    with then("GARDEN's card stays on the board, with its row"):
        shown = card(home)
        assert shown is not None and shown["state"] != "offline"
        assert [row["text"] for row in shown["tasks"]] == ["Water the beds"]
    with and_("the second window's agent runs on, so restart still names it and does not count GARDEN as idle"):
        assert task_states(home)[AGENT] == ("running", None)
        assert restart_view(home) == ([AGENT], True)
    with and_("the shell of the window that closed closes as gone, since it ended with its window"):
        assert task_states(home)[SHELL] == ("done", "gone")


def test_the_newer_window_closes_first_and_then_the_last_window_closes(home, chats):
    with given("GARDEN runs in two windows, the first one starts a background agent, and GARDEN adds a row"):
        first, second = open_two_windows(home, chats)
        send(home, first, "PostToolUse", "tasks", "PostToolUse.Agent.background.json")
        add_row(home, second, "Water the beds")
    with when("the second window, the newer one, closes first"):
        close(home, second)
    with then("hub keeps GARDEN's record, now for the first window that still runs"):
        kept = record(home)
        assert kept is not None and kept["pid"] == first.pid
        assert [entry["pid"] for entry in kept["windows"]] == [first.pid]
    with and_("GARDEN's card stays on the board, with its row"):
        shown = card(home)
        assert shown is not None and shown["state"] != "offline"
        assert [row["text"] for row in shown["tasks"]] == ["Water the beds"]
    with and_("the agent runs on, so restart still names it and does not count GARDEN as idle"):
        assert task_states(home)[AGENT] == ("running", None)
        assert restart_view(home) == ([AGENT], True)

    with when("the first window closes too, the last one of GARDEN"):
        close(home, first)
    with then("the record and the card go"):
        assert record(home) is None
        assert card(home) is None
    with and_("the agent closes as gone, and restart finds no running job"):
        assert task_states(home)[AGENT] == ("done", "gone")
        assert restart_view(home) == ([], False)


def test_a_reply_end_or_a_typed_prompt_in_one_window_leaves_the_other_windows_work_until_that_window_crashes(
        home, chats):
    with given("GARDEN runs in two windows, and the first one starts a background shell and agent and asks"):
        first, second = open_two_windows(home, chats)
        send(home, first, "PostToolUse", "tasks", "PostToolUse.Bash.background.json")
        send(home, first, "PostToolUse", "tasks", "PostToolUse.Agent.background.json")
        send(home, first, "PreToolUse", "tasks", "PreToolUse.AskUserQuestion.json")
        assert task_states(home) == {AGENT: ("running", None), SHELL: ("running", None),
                                     QUESTION: ("waiting_on_you", None)}
    with when("the second window ends a reply, with no background task of its own, and the user types in it"):
        send(home, second, "Stop", "tasks", "Stop.session_crons.json", session_crons=[])
        send(home, second, "UserPromptSubmit", "UserPromptSubmit.json")
    with then("the first window's shell, agent and question stay open"):
        assert task_states(home) == {AGENT: ("running", None), SHELL: ("running", None),
                                     QUESTION: ("waiting_on_you", None)}
    with and_("restart still names both jobs and does not count GARDEN as idle"):
        assert restart_view(home) == ([AGENT, SHELL], True)
    with and_("each task keeps the window it opened in"):
        assert {task(home, task_id)["owner"]["window"] for task_id in (AGENT, SHELL, QUESTION)} == {
            f"{first.pid}@{entry['start']}" for entry in record(home)["windows"] if entry["pid"] == first.pid}

    with when("the first window ends a reply that lists its shell and its agent"):
        send(home, first, "Stop", "tasks", "Stop.background_tasks.json")
    with then("both still run, and its unanswered question closes as gone, as a reply end in one window does"):
        assert task_states(home) == {AGENT: ("running", None), SHELL: ("running", None),
                                     QUESTION: ("done", "gone")}

    with when("the first window's process ends with no SessionEnd, as a crash does, and the second one ends a reply"):
        first.end()
        send(home, second, "Stop", "tasks", "Stop.session_crons.json", session_crons=[])
    with then("the crashed window's shell and agent close as gone"):
        assert task_states(home) == {AGENT: ("done", "gone"), SHELL: ("done", "gone"), QUESTION: ("done", "gone")}
        assert restart_view(home) == ([], False)
    with and_("GARDEN's card stays for the window that still runs"):
        assert card(home) is not None


def test_both_windows_close_at_once_and_no_task_is_left_running(home, chats):
    with given("GARDEN runs in two windows, the first one runs an agent and the second one a background shell"):
        first, second = open_two_windows(home, chats)
        send(home, first, "PostToolUse", "tasks", "PostToolUse.Agent.background.json")
        send(home, second, "PostToolUse", "tasks", "PostToolUse.Bash.background.json")
        assert task_states(home) == {AGENT: ("running", None), SHELL: ("running", None)}
    with when("both windows close at the same moment"):
        at_once(home, *[lambda window=window: send(home, window, "SessionEnd", "UserPromptSubmit.json",
                                                   reason="prompt_input_exit") for window in (first, second)])
        first.end()
        second.end()
    with then("no task is left running, and restart finds no running job"):
        assert task_states(home) == {AGENT: ("done", "gone"), SHELL: ("done", "gone")}
        assert restart_view(home) == ([], False)
    with and_("the record and the card go, since neither window still runs"):
        assert record(home) is None
        assert card(home) is None

"""Behavior scenarios for a private chat: hub keeps nothing of it, and its guards act as in any chat.

A chat is private while hub's record for its id, claude-hub/private_chats/<id>.json under the XDG state folder,
has the state "running". The launcher and its arm come later, so here the test writes that record, as the arm
will, and starts the chat with the launcher's variable, CLAUDE_HUB_PRIVATE_CHAT. The chats are real stand-in
processes (tests/fakes/chat_process.py) that run their hooks and commands as their own children. The only fakes
sit at the outermost seam: Claude Code's chat listing, the files Claude Code itself writes, the keychain and
cua-driver. GARDEN is the private chat and SHED a normal one beside it. Every name, site and key is made up.
"""
import hashlib
import json
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading

import pytest

from chats import FAKES, Chats
from conftest import DASH, PLUGIN, REPO
from steps import and_, given, then, when
from test_computer_apps import (APP_WORDS as UNBLOCK_NEEDS_WORDS, BLOCKED_FILE, apps_folder, blocked_names,
                                blocks_log, command_line as computer_command)
from test_computer_control import fake_driver
from test_key_remove import ASK, NAME, WORDS as KEY_WORDS, command_line as key_command, hold_keys
from test_state_files import CHAT_TOOL_CALL, project, transcript, typed
from test_start_text_and_links import hooks_in_order

GARDEN = "00000000-0000-4000-8000-00000000a001"
SHED = "00000000-0000-4000-8000-00000000b002"
CHILD = "00000000-0000-4000-8000-00000000c003"  # a claude started from GARDEN's shell
STRAY = "00000000-0000-4000-8000-00000000d004"  # a chat that has the variable but no record
VARIABLE = "CLAUDE_HUB_PRIVATE_CHAT"
PROMPT = "plan the plum tree move for garden.example.com"
SECRETS = [b"plum", b"garden.example.com", GARDEN.encode()]
NOT_STORED = "Not stored, because this chat is private"
# The notice's crash lines: the sweep at the next chat start deletes the chat, and keeps one with background chats
# or a worktree, or that /clear made, for the doctor to name.
CRASH_LINE = ("the next chat that starts deletes this chat's files and the large tool outputs of the chats started "
              "from its shell.")
KEPT_LINE = ("If this chat came from `/clear` or still had background chats or a worktree, hub keeps its files, and "
             "hub's doctor names it.")
PLUM_PAGE = "https://claude.ai/artifact/00000000"
PLUM_SLUG = "00000000-0000-4000-8000-0000000a1e01"
SHED_PAGE = "https://claude.ai/artifact/000000000"
GUARDS = {"state_files", "setup_guard", "computer_control", "key_store", "knowledge_only"}
# The one-line texts of a private chat and the values each one fills in. The clear check, the launcher, uninstall
# and the doctor print the last five once their steps land, so the texts can be reviewed first.
ONE_LINE_TEXTS = {"private_chat_refusal.md": set(), "private_chat_cleared.md": set(),
                  "private_chat_kept.md": set(), "private_chat_npm.md": set(),
                  "private_chat_uninstall.md": {"id", "claude_dir", "temp_dir"},
                  "private_chat_cleared_left.md": {"id", "record"}}
# Every command a private chat runs as a read: the cli's own reads and the views of board and tasks.
READS = [["show"], ["screen", "--json"], ["screen", "--json", "--band"], ["doctor"], ["offers"], ["alarms"],
         ["board"], ["board", "chats"], ["board", "tasks"], ["board", "show", "SHED"], ["board", "roadmap"],
         ["board", "--json"], ["board", "tasks", "--json"], ["board", "--all"], ["tasks"], ["tasks", "--json"]]
APP_WORDS = {GARDEN: ("Water Plan", "please unblock Water Plan for the computer tools"),
             SHED: ("Seed Planner", "please unblock Seed Planner for the computer tools")}
DRIVER_IN_BASH = "computer_control.blocks.driver_in_bash"  # with it on, cua-driver in the shell is refused


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


# hub's record of a private chat, written here as the arm will write it

def record_path(home, session):
    return os.path.join(home.env["XDG_STATE_HOME"], "claude-hub", "private_chats", session + ".json")


def start_of(home, pid):
    """The process's start time, read the way hub reads it, so a record names the process as the arm would."""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from hub import sessions; "
            "print(sessions.process_info(int(sys.argv[2]))['start'])")
    return home.run([sys.executable, "-I", "-c", code, os.path.join(home.plugin, "lib"), str(pid)]).stdout.strip()


def write_record(home, session, state, chat=None):
    record = {"id": session, "state": state, "claude_dir": os.path.realpath(os.path.join(home.root, ".claude"))}
    if chat is not None:
        record.update(pid=chat.pid, start=start_of(home, chat.pid))
    home.write_json(record_path(home, session), record)


def start_with_variable(home, chats, session, title):
    """A chat the launcher started: its process and every command it runs carry the launcher's variable."""
    home.env[VARIABLE] = session
    try:
        return chats.start(session, title=title, live=True, commands=True)
    finally:
        del home.env[VARIABLE]


def start_private(home, chats, session=GARDEN, title="GARDEN"):
    write_record(home, session, "running")
    chat = start_with_variable(home, chats, session, title)
    write_record(home, session, "running", chat)
    return chat


# what the chat runs and what hub keeps

def step_args(home, *args):
    return [sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"), *args]


def in_shell(home, chat, *args):
    """A command in the chat's own shell, with no CLAUDE_CODE_SESSION_ID, so hub finds the chat by its processes."""
    code, out, err = chat.run(step_args(home, *args))
    return code, out + err


def run_in_chat(home, command, session):
    """A command as a chat's tool call runs it, with the chat's session id in the environment."""
    import subprocess
    return subprocess.run(["bash", "-c", command], cwd=home.work, capture_output=True, text=True, timeout=60,
                          stdin=subprocess.DEVNULL,
                          env={**home.env, "AI_AGENT": CHAT_TOOL_CALL, "CLAUDE_CODE_SESSION_ID": session})


def hook_in_shell(home, chats, chat, session, event, **extra):
    """A hook that a process in the chat's shell starts, such as a claude run from there."""
    data = dict(chats.input(session, event, **extra), session_id=session)
    path = os.path.join(home.root, f"hook-{session}-{event}.json")
    with open(path, "w") as handle:
        json.dump(data, handle)
    dispatch = os.path.join(home.plugin, "lib", "hub", "dispatch.py")
    code, out, err = chat.run(["sh", "-c", f"'{sys.executable}' -I '{dispatch}' {event} < '{path}'"])
    assert code == 0, err
    return out


def kept_files(home, skip=()):
    """{path: sha256} of every file hub keeps, in its state and settings folders."""
    found = {}
    for root in (home.state, home.config):
        for folder, _, names in os.walk(root):
            for name in names:
                path = os.path.join(folder, name)
                if path in skip or name.endswith(".lock"):
                    continue
                with open(path, "rb") as handle:
                    found[path] = hashlib.sha256(handle.read()).hexdigest()
    return found


def files_that_name(home, needles, allowed=()):
    """The files under hub's state and settings folders that hold any of the needles, with the needle found."""
    found = []
    for path in kept_files(home):
        if path in allowed:
            continue
        with open(path, "rb") as handle:
            data = handle.read()
        found += [(path, needle.decode()) for needle in needles if needle in data]
    return found


def tasks_of(home, name):
    return home.step("board", "show", name).stdout


def claude_code_session_file(home, chat, session, name):
    """What Claude Code writes for a running chat in a terminal that the user named and connected to the phone."""
    home.write_json(os.path.join(home.root, ".claude", "sessions", f"{chat.pid}.json"), {
        "pid": chat.pid, "sessionId": session, "cwd": home.work, "kind": "interactive", "entrypoint": "cli",
        "status": "idle", "name": name, "nameSource": "user", "bridgeSessionId": "bridge-garden-1"})


def doctor_failures(home):
    """The doctor's line that counts the errors of the last day for each part, with each error's type."""
    return [line for line in home.step("doctor", check=False).stdout.splitlines() if "in the last day" in line]


def title_record(session, name):
    return {"type": "custom-title", "customTitle": name, "sessionId": session}


FAILS_WITH_THE_COMMAND = ("def handle(event, hook_input, flags, answer):\n"
                          "    raise RuntimeError('planted failure in ' + hook_input.get('tool_input', {}).get('command', ''))\n")
# Added to the end of the setup guard's handler, so its reader fails on the command's last word and the guard's
# own catch writes the error.
GUARD_FAILS_ON_THE_COMMAND = ("\n\ndef verdict(command, folder, personal_skills):\n"
                              "    raise KeyError(command.split()[-1])\n")


# scenarios

def test_a_private_day_beside_a_normal_chat_keeps_nothing_of_the_private_one(home, chats):
    with given("hub in a fresh HOME, SHED started as always, and GARDEN started by the launcher with its record"):
        home.install(demo_refusal=True)
        shed = chats.start(SHED, title="SHED", live=True, commands=True)
        garden = start_private(home, chats)
        record = record_path(home, GARDEN)
        rows = [chats.row("SHED", pid=os.getpid(), session=SHED), chats.row("GARDEN", pid=garden.pid, session=GARDEN)]
        chats.set_listing(rows)
    with then("GARDEN's start notice names the delete, what stays and that the next chat start deletes it after a "
              "crash, for sam and the model"):
        with open(os.path.join(home.root, f"start-{GARDEN}.json.answer.json")) as handle:
            answer = json.load(handle)
        for shown in (answer.get("systemMessage", ""), answer.get("hookSpecificOutput", {}).get("additionalContext", "")):
            for word in ("/clear", "/branch", "/background", "/fork", "Remote Control", "history.jsonl",
                         CRASH_LINE):
                assert word in shown, (word, shown)
            assert "by hand" not in shown and GARDEN not in shown, shown
            background_line = next(line for line in shown.splitlines() if "/background" in line)
            assert "is not private" in background_line and "may" not in background_line.split(), background_line
    with when("GARDEN gets the prompt, runs an agent, saves tool output and writes a plan file"):
        chats.send(GARDEN, "UserPromptSubmit", prompt=PROMPT)
        chats.tool(GARDEN, "Agent", {"description": "plum check", "prompt": PROMPT, "subagent_type": "general-purpose"})
        chats.tool(GARDEN, "Bash", {"command": "echo plum"}, agent_id="agent-plum-1", agent_type="general-purpose")
        chats.send(GARDEN, "PostToolUse", "Bash", {"command": "cat notes.txt"},
                   tool_response={"stdout": "the plum tree goes to garden.example.com", "stderr": ""})
        chats.tool(GARDEN, "Write", {"file_path": os.path.join(home.root, ".claude", "plans", "plum-move.md"),
                                     "content": PROMPT})
        chats.send(GARDEN, "Stop")
    with and_("from its own shell GARDEN runs mail send SHED and board task add water"):
        before = kept_files(home, skip={os.path.join(home.state, "sessions", "listing.json")})
        mailed = in_shell(home, garden, "mail", "send", "SHED", "plum move", "--body", PROMPT)
        task = in_shell(home, garden, "board", "task", "add", "water")
    with then("both say they were not stored, and no file changed"):
        assert NOT_STORED in mailed[1], mailed
        assert NOT_STORED in task[1], task
        assert kept_files(home, skip={os.path.join(home.state, "sessions", "listing.json")}) == before
    with and_("SHED, the chat GARDEN was started from, got no task in GARDEN's name"):
        assert "water" not in tasks_of(home, "SHED")
    with when("GARDEN runs board, tasks and show from its shell"):
        reads = [in_shell(home, garden, *words) for words in (["board"], ["tasks"], ["show"])]
    with then("each prints as usual"):
        assert [code for code, _ in reads] == [0, 0, 0], reads
        assert all(NOT_STORED not in text for _, text in reads)
    with when("SHED calls ListAgents and gets a result that lists GARDEN, then opens the board and the closed chats"):
        chats.send(SHED, "PostToolUse", "ListAgents", {}, tool_response={"agents": rows})
        home.step("board")
        transcript(chats, GARDEN, [typed(PROMPT), title_record(GARDEN, "GARDEN")])
        closed = home.step("chats", "find", "GARDEN", "--json").stdout
    with then("the closed chats never offer the running GARDEN"):
        assert GARDEN not in closed and "GARDEN" not in closed
    with when("GARDEN's band reads the screen while Claude Code shows it named and connected in a terminal"):
        claude_code_session_file(home, garden, GARDEN, "GARDEN")
        code, out, err = garden.run(step_args(home, "screen", "--json", "--band"))
    with then("the band gets no phone name and no chat color for GARDEN"):
        assert code == 0, err
        band = json.loads(out)
        assert band.get("phone_name") is None and band.get("chat_color") is None, band
    with when("with that file in place, GARDEN runs show, screen and every other read, from its shell and with its id"):
        reads = [in_shell(home, garden, *words) for words in READS]
        with_id = [garden.run(["env", f"CLAUDE_CODE_SESSION_ID={GARDEN}", *step_args(home, *words)])
                   for words in (["show"], ["screen", "--json"])]
    with then("each prints as usual, and no file of hub's names GARDEN's id, besides its record"):
        assert [code for code, _ in reads] == [0] * len(READS), reads
        assert [found[0] for found in with_id] == [0, 0], with_id
        assert files_that_name(home, [GARDEN.encode()], allowed={record}) == []
    with when("SHED, named in a terminal the same way, runs show and screen from its shell"):
        claude_code_session_file(home, shed, SHED, "SHED")
        shown = [in_shell(home, shed, *words) for words in (["show"], ["screen", "--json"])]
    with then("hub claims a color for SHED, as for any chat, and compares it with no entry for GARDEN"):
        assert [code for code, _ in shown] == [0, 0], shown
        colors = home.state_file("chat-colors.json")
        assert SHED in colors.get("chats", {}) and GARDEN not in json.dumps(colors), colors
    with when("a part that marks itself as running in a private chat fails on GARDEN's command that names the plum"):
        home.edit_manifest("demo_refusal", lambda data: data.update(in_private_chat="runs"))
        with open(os.path.join(home.plugin, "parts", "demo_refusal", "handler.py"), "w") as handle:
            handle.write(FAILS_WITH_THE_COMMAND)
        home.step("apply")
        home.send("claude_code", "PreToolUse",
                  chats.input(GARDEN, "PreToolUse", "Bash", {"command": "echo plum garden.example.com"}),
                  errors_expected=True)
    with then("the error log keeps the time, the step and the error type, and none of the chat's words"):
        errors = home.errors()
        assert "RuntimeError" in errors and "Traceback" not in errors, errors
        assert "plum" not in errors and "garden.example.com" not in errors and GARDEN not in errors
    with and_("no file of hub's names the prompt, the site or GARDEN's id, except GARDEN's own record"):
        assert files_that_name(home, SECRETS, allowed={record}) == []
    with and_("the record still says running"):
        with open(record) as handle:
            assert json.load(handle)["state"] == "running"
    with and_("the doctor counts the error for the part, with its type"):
        failures = doctor_failures(home)
        assert len(failures) == 1 and "failed 1 time " in failures[0], failures
        assert "demo_refusal 1 (RuntimeError)" in failures[0], failures


def test_guards_act_the_same_in_a_private_chat_and_keep_nothing_of_a_refusal(home, chats):
    with given("hub with cua-driver, a folder of apps and three stored keys, SHED as always and GARDEN private"):
        home.install()
        home.switch_on(DRIVER_IN_BASH)
        fake_driver(home)
        apps_folder(home)
        hold_keys(home)
        chats.start(SHED, title="SHED")
        garden = start_private(home, chats)
        chats.set_listing([chats.row("SHED", session=SHED), chats.row("GARDEN", pid=garden.pid, session=GARDEN)])
        for session in (SHED, GARDEN):
            transcript(chats, session, [typed("check the tests")])
    answers = {}
    for session in (SHED, GARDEN):
        with when(f"{session} writes a new notes file, tries cua-driver in the shell and removes a key unasked"):
            signals_before, kept_before = len(home.signals()), kept_files(
                home, skip={os.path.join(home.state, "sessions", "listing.json")})
            notes = chats.tool(session, "Write", {"file_path": os.path.join(project(home), "findings.md"), "content": "a"})
            driver = chats.tool(session, "Bash", {"command": "open -a CuaDriver"})
            assert chats.tool(session, "Bash", {"command": key_command(home, NAME, KEY_WORDS)}).ran
            removal = run_in_chat(home, key_command(home, NAME, KEY_WORDS), session)
            answers[session] = (notes.refused, notes.reason, driver.refused, driver.reason, removal.returncode,
                                removal.stderr.strip().endswith(ASK))
            kept_after = kept_files(home, skip={os.path.join(home.state, "sessions", "listing.json")})
        if session == GARDEN:
            with then("GARDEN is refused just as SHED was"):
                assert answers[GARDEN] == answers[SHED]
                assert answers[GARDEN][0] and answers[GARDEN][2] and answers[GARDEN][4] == 1 and answers[GARDEN][5]
            with and_("nothing of GARDEN's refusals is kept: no signal and no file"):
                assert len(home.signals()) == signals_before
                assert kept_after == kept_before
        else:
            with then("SHED's refusals are logged as signals, as always"):
                assert len(home.signals()) > signals_before
    with given("sam blocked both apps, and every unblock needs the user's words"):
        for session in (SHED, GARDEN):
            blocked = home.step("computer", "block", APP_WORDS[session][0], check=False)
            assert blocked.returncode == 0, blocked
        home.switch_on(UNBLOCK_NEEDS_WORDS)
    for session in (SHED, GARDEN):
        app, words = APP_WORDS[session]
        with when(f"sam's own words in {session} ask to remove the key and to unblock {app}"):
            hold_keys(home)
            transcript(chats, session, [typed(KEY_WORDS)])
            assert chats.tool(session, "Bash", {"command": key_command(home, NAME, KEY_WORDS)}).ran
            removal = run_in_chat(home, key_command(home, NAME, KEY_WORDS), session)
            transcript(chats, session, [typed(words)])
            unblock = computer_command(home, "unblock", app, "--words", words)
            assert chats.tool(session, "Bash", {"command": unblock}).ran
            unblocked = run_in_chat(home, unblock, session)
        with then(f"both work in {session}, although GARDEN's row is hidden from hub's listing"):
            assert removal.returncode == 0, removal
            assert NAME not in home.state_file("key-names.json")["keys"]
            assert unblocked.returncode == 0, unblocked
            assert app not in blocked_names(home)
        notes = os.path.join(project(home), f"{app.lower().replace(' ', '-')}-notes.md")
        allow_words = f"allow {notes} for the {app.lower()} notes"
        with when(f"sam's own words in {session} name a notes file to allow"):
            transcript(chats, session, [typed(allow_words)])
            allow = shlex.join([*step_args(home, "allow-file", notes), "--words", allow_words])
            assert chats.tool(session, "Bash", {"command": allow}).ran
            allowed = run_in_chat(home, allow, session)
        with then(f"the path is allowed in {session}"):
            assert allowed.returncode == 0, allowed
            history = [line for line in home.history() if line.get("flag") == "state_files.allowed"]
            assert notes in history[-1]["new"]
        with open(os.path.join(home.state, BLOCKED_FILE)) as handle:
            block_file = handle.read()
        if session == GARDEN:
            with and_("the block file's log and hub's history keep the change but not GARDEN's words or its id"):
                assert blocks_log(home)[-1]["change"] == "unblocked" and blocks_log(home)[-1]["name"] == app
                assert words not in block_file and GARDEN not in block_file, block_file
                assert "reason" in history[-1] and history[-1]["reason"] == "", history[-1]
                assert files_that_name(home, [words.encode(), allow_words.encode(), GARDEN.encode()],
                                       allowed={record_path(home, GARDEN)}) == []
        else:
            with and_("SHED's words go to the block file's log and hub's history, as always"):
                assert blocks_log(home)[-1]["words"] == words
                assert history[-1]["reason"] == allow_words


def test_the_setup_guard_logs_only_the_error_type_in_a_private_chat_and_the_full_trace_elsewhere(home, chats):
    with given("hub with setup_guard's repo set, SHED as always and GARDEN private, and a guard that fails"):
        home.install()
        home.step("set", "setup_guard.hub_repo", "example/hub")
        chats.start(SHED, title="SHED")
        start_private(home, chats)
        with open(os.path.join(home.plugin, "parts", "setup_guard", "handler.py"), "a") as handle:
            handle.write(GUARD_FAILS_ON_THE_COMMAND)
    with when("the guard fails on GARDEN's git command that names the plum"):
        answer = home.send("claude_code", "PreToolUse",
                           chats.input(GARDEN, "PreToolUse", "Bash", {"command": "git commit -m plum"}),
                           errors_expected=True)
    with then("the call runs, and the error log keeps the time, the guard and the error type, and no chat words"):
        assert not answer.refused
        errors = home.errors()
        assert "setup_guard" in errors and "KeyError" in errors and "Traceback" not in errors, errors
        assert "plum" not in errors and GARDEN not in errors, errors
    with and_("the doctor counts it for the guard as a KeyError"):
        failures = doctor_failures(home)
        assert len(failures) == 1 and "setup_guard 1 (KeyError)" in failures[0], failures
    with when("the guard fails the same way on SHED's git command that names the pear"):
        before = len(home.errors())
        home.send("claude_code", "PreToolUse",
                  chats.input(SHED, "PreToolUse", "Bash", {"command": "git commit -m pear"}), errors_expected=True)
    with then("the log keeps the full trace, with the word, as always"):
        added = home.errors()[before:]
        assert "setup_guard" in added and "Traceback" in added and "KeyError: 'pear'" in added, added
    with and_("the doctor counts both errors for the guard as a KeyError"):
        failures = doctor_failures(home)
        assert len(failures) == 1 and "setup_guard 2 (KeyError)" in failures[0], failures


def test_nothing_outside_the_one_private_chat_is_kept_from_being_stored(home, chats):
    with given("hub, SHED as always, and GARDEN private, started while SHED's process is its parent"):
        home.install()
        chats.start(SHED, title="SHED")
        garden = start_private(home, chats)
        chats.set_listing([chats.row("SHED", pid=os.getpid(), session=SHED),
                           chats.row("GARDEN", pid=garden.pid, session=GARDEN)])
    with when("a starting record is written by hand for SHED, and SHED gets a prompt and adds a task"):
        write_record(home, SHED, "starting")
        chats.send(SHED, "UserPromptSubmit", prompt="water the shed plants")
        added = home.step("board", "task", "add", "water", "--session", SHED, check=False)
    with then("SHED is stored as always"):
        assert added.returncode == 0, added.stderr
        assert os.path.exists(os.path.join(home.state, "sessions", SHED + ".json"))
        assert "water" in tasks_of(home, "SHED")
    with when("a chat starts with the launcher's variable set by hand and no record"):
        stray = start_with_variable(home, chats, STRAY, "STRAY")
        code, out = in_shell(home, stray, "board", "task", "add", "rake")
    with then("it is a normal chat, stored as always"):
        assert code == 0 and NOT_STORED not in out, out
        assert os.path.exists(os.path.join(home.state, "sessions", STRAY + ".json"))
    with when("a claude started from GARDEN's shell inherits the variable but has its own id"):
        hook_in_shell(home, chats, garden, CHILD, "SessionStart", source="startup")
    with then("its start is stored and it is no private chat"):
        assert os.path.exists(os.path.join(home.state, "sessions", CHILD + ".json"))
        assert not os.path.exists(record_path(home, CHILD))
    with when("a command in GARDEN's own shell, with no CLAUDE_CODE_SESSION_ID, adds a task"):
        code, out = in_shell(home, garden, "board", "task", "add", "prune")
    with then("it resolves to GARDEN and is not stored, and never to SHED, the chat GARDEN was started from"):
        assert NOT_STORED in out, out
        assert "prune" not in tasks_of(home, "SHED")
        assert files_that_name(home, [b"prune"]) == []


def test_a_page_a_private_chat_publishes_is_not_kept_and_a_normal_chats_page_is(home, chats):
    with given("hub, SHED as always with its own shell, and GARDEN private"):
        home.install()
        shed = chats.start(SHED, title="SHED", live=True, commands=True)
        garden = start_private(home, chats)
        listing = os.path.join(home.state, "sessions", "listing.json")
        chats.set_listing([chats.row("SHED", pid=shed.pid, session=SHED),
                           chats.row("GARDEN", pid=garden.pid, session=GARDEN)])
    with when("GARDEN publishes a page, so hub's mod runs board page add in its shell, and GARDEN also adds a task"):
        before = kept_files(home, skip={listing})
        page = in_shell(home, garden, "board", "page", "add", PLUM_PAGE, "--slug", PLUM_SLUG, "Plum move plan")
        task = in_shell(home, garden, "board", "task", "add", "water")
    with then("the page gets the same answer as the task, and no file changed"):
        assert NOT_STORED in page[1] and page == task, (page, task)
        assert kept_files(home, skip={listing}) == before
    with and_("no file of hub's names the page's address, title or slug"):
        assert files_that_name(home, [PLUM_PAGE.encode(), b"Plum move plan", PLUM_SLUG.encode()]) == []
    with when("SHED publishes a page the same way"):
        code, out = in_shell(home, shed, "board", "page", "add", SHED_PAGE, "Shed paint plan")
    with then("hub keeps it with its address, title and chat, as always"):
        assert code == 0 and NOT_STORED not in out, out
        kept = home.state_file(os.path.join("board", "pages", SHED_PAGE.rsplit("/", 1)[1] + ".json"))
        assert (kept["url"], kept["title"], kept["chat"]) == (SHED_PAGE, "Shed paint plan", "SHED"), kept


def test_the_five_guards_carry_the_private_chat_mark_and_nothing_else_does(home):
    with given("the shipped parts and the part schema"):
        manifests = {}
        for name in sorted(os.listdir(os.path.join(PLUGIN, "parts"))):
            path = os.path.join(PLUGIN, "parts", name, "part.json")
            if os.path.exists(path):
                with open(path) as handle:
                    manifests[name] = json.load(handle)
        with open(os.path.join(REPO, "schema", "part.schema.json")) as handle:
            schema = json.load(handle)
    with then("the schema has the top-level mark with the one value runs"):
        assert schema["properties"]["in_private_chat"]["enum"] == ["runs"]
    with and_("exactly the five guards carry it, every part of the gates family among them"):
        marked = {name for name, data in manifests.items() if data.get("in_private_chat") == "runs"}
        assert marked == GUARDS
        assert {name for name, data in manifests.items() if data.get("family") == "gates"} <= marked
    with when("hub is installed and a maintainer sets setup_guard's repo, which its handler needs to run"):
        home.install()
        home.step("set", "setup_guard.hub_repo", "example/hub")
    with then("resolved.json carries the mark on each handler of the five guards and on no other"):
        handlers = home.state_file("resolved.json")["tools"]["claude_code"]["handlers"]
        entries = [entry for event in handlers.values() for entry in event]
        assert {entry["part"] for entry in entries if entry.get("in_private_chat") == "runs"} == GUARDS
        assert all(entry.get("in_private_chat") == "runs" for entry in entries if entry["part"] in GUARDS)


def test_a_private_chat_whose_start_makes_the_agents_folder_leaves_its_id_out_of_the_note(home):
    with given("hub in a HOME with no ~/.claude/agents, applied by nobody yet, and GARDEN's record says private"):
        shutil.copytree(PLUGIN, home.plugin, ignore=shutil.ignore_patterns("__pycache__"))
        write_record(home, GARDEN, "running")
    with when("GARDEN starts and a slot hook applies before the dispatcher runs"):
        hooks_in_order(home, GARDEN, "slot_hook.py", "1")
    with then("the folder exists, and the note about it holds the folder but not GARDEN's id"):
        assert os.path.isdir(os.path.join(home.root, ".claude", "agents"))
        with open(os.path.join(home.state, "agents-folder-made.json"), "rb") as handle:
            note = handle.read()
        assert b"made" in note and GARDEN.encode() not in note, note
    with and_("no other file hub keeps names GARDEN, besides its record"):
        assert files_that_name(home, [GARDEN.encode()], allowed={record_path(home, GARDEN)}) == []


def test_the_cli_counts_the_same_commands_as_reads_as_the_mod(home):
    with given("the mod's list of read commands"):
        with open(os.path.join(PLUGIN, "mod", "register.tsx")) as handle:
            source = handle.read()
        listed = re.search(r"const READ_VERBS = new Set\(\[([^\]]*)\]\)", source).group(1)
        mod_reads = set(re.findall(r"'([^']+)'", listed))
    with when("the cli's own list is read"):
        sys.path.insert(0, os.path.join(PLUGIN, "lib"))
        from hub import cli
    with then("the two lists are the same, so a private chat runs what the mod counts as a read"):
        assert set(cli.READ_VERBS) == mod_reads


def test_the_one_line_texts_of_a_private_chat_fill_only_their_values():
    for name, values in ONE_LINE_TEXTS.items():
        with when(f"{name} is read"):
            with open(os.path.join(PLUGIN, "parts", "core", "text", name), encoding="utf-8") as handle:
                text = handle.read()
        with then("it is one line that uses exactly its values"):
            assert text.endswith("\n") and "\n" not in text[:-1] and text.strip(), name
            assert set(re.findall(r"\{([a-z_]+)\}", text)) == values, name
        with and_("it has no em dash and names no home folder"):
            assert DASH not in text and not re.search(r"~/|/Users/|/home/", text), name


# The launcher and the delete at the end.
#
# From here the real launcher, <state>/private-chat, starts the chat and takes its id from it. Its `claude` is the
# fake chat in tests/fakes/claude_chat.py, first on PATH, which sends hub's hooks the way hooks.json starts them,
# through pre_check.sh, and writes files where the lab saw Claude Code write them. The chat listing stays the fake
# `claude agents --json`. Those two are the only mocks left, since a real claude needs a sign-in and a model.

LAUNCHER = "private-chat"
SKIP_HISTORY = "CLAUDE_CODE_SKIP_PROMPT_HISTORY"
TELEMETRY_ID = "00000000-0000-4000-8000-0000000000e1"
MCP_SERVER = {"name": "big", "source": "user"}  # as the lab saw it in the hook input


class LaunchedChat:
    """A private chat that sam starts with the launcher. The fake claude under it reads one command per line and
    answers with one {"fake": ...} line. Every other line on stdout is the launcher's own."""

    def __init__(self, home, args, cwd=None):
        self.home = home
        self.printed = []
        self.lines = queue.Queue()
        self.errors = os.path.join(home.root, "launcher-stderr.txt")
        with open(self.errors, "a") as errors:
            self.process = subprocess.Popen([os.path.join(home.state, LAUNCHER), *args], cwd=cwd or home.work,
                                            env=home.env,
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True,
                                            start_new_session=True)
        threading.Thread(target=self.read_lines, daemon=True).start()

    def read_lines(self):
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def wait_ready(self):
        self.ready = self.reply()
        self.session, self.pid = self.ready["id"], self.ready["pid"]
        return self

    def reply(self):
        while True:
            line = self.lines.get(timeout=90)
            if line is None:
                with open(self.errors) as handle:
                    raise AssertionError(f"the chat ended before it answered: {self.printed} {handle.read()}")
            if line.startswith('{"fake"'):
                return json.loads(line)
            self.printed.append(line.rstrip("\n"))

    def send(self, **command):
        self.process.stdin.write(json.dumps(command) + "\n")
        self.process.stdin.flush()
        return self.reply()

    def tool(self, name, tool_input, **options):
        return self.send(tool=name, input=tool_input, **options)

    def finish(self):
        """Wait for the launcher to exit, and keep what it printed."""
        self.process.wait(timeout=90)
        while (line := self.lines.get(timeout=30)) is not None:
            self.printed.append(line.rstrip("\n"))
        return self.process.returncode

    def end(self, reason="prompt_input_exit"):
        self.process.stdin.write(json.dumps({"exit": reason}) + "\n")
        self.process.stdin.flush()
        return self.finish()

    def hang_up(self):
        """Close sam's tab: SIGHUP goes to the launcher and to claude, which share the tab's process group."""
        os.killpg(self.process.pid, signal.SIGHUP)
        return self.finish()

    def stop(self):
        if self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait(timeout=30)


@pytest.fixture
def launch(home, chats):
    started = []

    def start(*args, cwd=None):
        chat = LaunchedChat(home, args, cwd)
        started.append(chat)
        return chat.wait_ready()

    yield start
    for chat in started:
        chat.stop()


def with_fake_claude(home):
    """hub installed, and the fake claude chat first on PATH, with its temp root inside the test's HOME."""
    home.install()
    home.env.update(HUB_FAKE_CHAT=os.path.join(FAKES, "claude_chat.py"), HUB_FAKE_PLUGIN=home.plugin,
                    CLAUDE_CODE_TMPDIR=os.path.join(home.root, "tmp"))
    os.makedirs(home.env["CLAUDE_CODE_TMPDIR"])


def fake_chat_log(home):
    with open(home.env["HUB_FAKE_LISTING"] + ".chats.jsonl") as handle:
        return [json.loads(line) for line in handle]


def claude_folder(home):
    return os.path.join(home.root, ".claude")


def temp_root(home):
    return os.path.join(os.path.realpath(home.env["CLAUDE_CODE_TMPDIR"]), f"claude-{os.getuid()}")


def project_name(path):
    return re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(path))


def projects(home):
    """The chat's project folder, and the one of a second folder it moved to with /cd."""
    return project_name(home.work), project_name(os.path.join(home.root, "work", "shed"))


def per_id_paths(home, session):
    """Every path of the delete list for one id, made concrete for this HOME."""
    claude, temp = claude_folder(home), temp_root(home)
    here, there = projects(home)
    return [os.path.join(claude, "projects", here, session), os.path.join(claude, "projects", there, session + ".jsonl"),
            os.path.join(claude, "projects", there, session), os.path.join(claude, "file-history", session),
            os.path.join(claude, "session-env", session), os.path.join(claude, "uploads", session),
            os.path.join(claude, "dev-mods", session), os.path.join(claude, "debug", session + ".txt"),
            os.path.join(claude, "telemetry", f"1p_failed_events.{session}.{TELEMETRY_ID}.json"),
            os.path.join(temp, here, session), os.path.join(temp, there, session)]


def pass_files(home, session):
    return [os.path.join(home.state, "key-remove", session + ".json"),
            os.path.join(home.state, "computer-words", session + ".json")]


def is_file_name(name):
    return name.endswith((".jsonl", ".json", ".txt", ".md"))


def plant(path, text="kept"):
    """A file at path, or for a folder name a folder with one file in it."""
    target = path if is_file_name(os.path.basename(path)) else os.path.join(path, "keep.txt")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if not os.path.exists(target):
        with open(target, "w") as handle:
            handle.write(text)


def look_alikes(session):
    """SHED's id and two names that share all but the end with the chat's id, and must never match it."""
    changed = session[:30] + ("1" if session[30] != "1" else "2") + session[31:]
    return [SHED, changed, session + "-copy"]


def plant_the_day(home, session):
    """What a private day leaves under the chat's id, and beside each path SHED's files, look-alike names and the
    files every chat shares."""
    claude, temp = claude_folder(home), temp_root(home)
    here, _ = projects(home)
    for path in per_id_paths(home, session):
        plant(path)
        folder, name = os.path.split(path)
        for other in look_alikes(session):
            plant(os.path.join(folder, name.replace(session, other)), "SHED's")
    for path in pass_files(home, session):
        home.write_json(path, {"id": session})
    # What the lab saw stay after a background subagent: its meta file, a dangling link to its output, an empty folder
    plant(os.path.join(claude, "projects", here, session, "subagents", "agent-a1.meta.json"), "plum agent")
    os.symlink(os.path.join(temp, "gone", "a1.output"), os.path.join(temp, here, session, "tasks-a1.output"))
    os.makedirs(os.path.join(temp, here, session, "started"), exist_ok=True)
    plant(os.path.join(claude, "projects", here, SHED, "tool-results", "bash-shed.txt"), "SHED's output")
    os.symlink(os.path.join(claude, "projects", here, SHED), os.path.join(claude, "projects", here, "shed-link"))
    plant(os.path.join(claude, "projects", here, session + ".jsonl.wakatime"), "another tool's file")
    plant(os.path.join(claude, "projects", here, "memory", "MEMORY.md"), "memory")
    plant(os.path.join(claude, "history.jsonl"), json.dumps({"display": "paint the shed", "sessionId": SHED}) + "\n")
    plant(os.path.join(claude, "jobs", SHED[:8], "state.json"), "{}")
    plant(os.path.join(claude, "paste-cache", "shed.txt"), "pasted")
    os.symlink(os.path.join(claude, "debug", SHED + ".txt"), os.path.join(claude, "debug", "latest"))
    plant(os.path.join(temp, "s", "423", "scratchpad", "notes.txt"), "scratch")


def shed_plan(home):
    path = os.path.join(claude_folder(home), "plans", "shed-paint-quiet-fern.md")
    plant(path, "paint the shed green")
    return path


def file_hash(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def snapshot(home):
    """{path: what is there} for every file, link and folder under the Claude folder and Claude Code's temp root."""
    found = {}
    for root in (claude_folder(home), temp_root(home)):
        for folder, folders, names in os.walk(root, followlinks=False):
            for name in folders + names:
                path = os.path.join(folder, name)
                found[path] = ("link", os.readlink(path)) if os.path.islink(path) else (
                    "folder" if os.path.isdir(path) else file_hash(path))
    return found


def without(found, removed):
    return {path: kind for path, kind in found.items()
            if not any(path == gone or path.startswith(gone + os.sep) for gone in removed)}


def assert_only_removed(before, after, removed):
    expected = without(before, removed)
    missing = sorted(set(expected) - set(after))
    extra = sorted(set(after) - set(expected))
    changed = sorted(path for path in set(expected) & set(after) if expected[path] != after[path])
    assert (missing, extra, changed) == ([], [], []), {"deleted but should stay": missing,
                                                       "should be deleted": extra, "changed": changed}


def strings_in(value):
    """Every string inside a JSON value, so a test can look for a path in a record whatever its field."""
    if isinstance(value, dict):
        return [text for item in value.values() for text in strings_in(item)]
    if isinstance(value, list):
        return [text for item in value for text in strings_in(item)]
    return [value] if isinstance(value, str) else []


def record_strings(home, session):
    with open(record_path(home, session)) as handle:
        return strings_in(json.load(handle))


def record_state(home, session):
    with open(record_path(home, session)) as handle:
        return json.load(handle)["state"]


def start_answer(chat):
    """The dispatcher's SessionStart answer, which carries the notice for sam and for the model."""
    return next(entry["answer"] for entry in chat.ready["answers"] if "dispatch.py" in entry["command"])


def list_both(chats, chat):
    chats.set_listing([chats.row("SHED", session=SHED), chats.row("GARDEN", pid=chat.pid, session=chat.session)])


def test_the_launcher_starts_claude_under_a_fixed_id_with_no_prompt_history_and_its_notice_says_other_apps_hooks_see_it(
        home, chats, launch):
    with given("hub and the fake claude in sam's HOME"):
        with_fake_claude(home)
    with when("sam starts GARDEN with private-chat"):
        garden = launch()
        list_both(chats, garden)
        started = next(entry for entry in fake_chat_log(home) if entry.get("started") == garden.session)
    with then("claude got --session-id with a new id of the full uuid shape, and Remote Control off at the start"):
        arguments = started["args"]
        assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", garden.session)
        assert arguments[arguments.index("--session-id") + 1] == garden.session, arguments
        assert json.loads(arguments[arguments.index("--settings") + 1]) == {"remoteControlAtStartup": False}
    with and_("claude's environment has the launcher's variable with that id and the prompt history switch at 1"):
        assert started["env"].get(VARIABLE) == garden.session, started["env"].get(VARIABLE)
        assert started["env"].get(SKIP_HISTORY) == "1", started["env"].get(SKIP_HISTORY)
    with and_("claude found SIGHUP, SIGTERM and SIGINT at their defaults"):
        assert started["signals"] == {"SIGHUP": "default", "SIGTERM": "default", "SIGINT": "default"}
    with and_("the first SessionStart armed the record, which names claude's own process"):
        assert record_state(home, garden.session) == "running"
        with open(record_path(home, garden.session)) as handle:
            assert json.load(handle)["pid"] == garden.pid
    with and_("the notice for sam and for the model says the next chat start deletes GARDEN after a crash, and "
              "gives no path to delete by hand"):
        answer = start_answer(garden)
        shown = [answer.get("systemMessage", ""), answer.get("hookSpecificOutput", {}).get("additionalContext", "")]
        for text in shown:
            assert CRASH_LINE in text and KEPT_LINE in text, text
            assert "by hand" not in text and garden.session not in text, text
    with and_("it has one general line that hooks from other apps still see a private chat"):
        for text in shown:
            assert any("hook" in line and "other app" in line for line in text.lower().splitlines()), text
    with and_("it no longer says the plan file in plans/ stays, since the delete now takes it"):
        for text in shown:
            assert not any("plans/" in line and "stay" in line for line in text.splitlines()), text
    with when("GARDEN gets a prompt that names the plum"):
        garden.send(prompt=PROMPT)
    with then("Claude Code saved no transcript and no history line for it"):
        assert not os.path.exists(os.path.join(claude_folder(home), "projects", projects(home)[0],
                                               garden.session + ".jsonl"))
        history = os.path.join(claude_folder(home), "history.jsonl")
        assert not os.path.exists(history) or "plum" not in open(history).read()
    with when("GARDEN ends with /exit"):
        garden.end()
    with then("its record is marked deleted, and stays"):
        assert record_state(home, garden.session) == "deleted"


def test_the_end_deletes_exactly_the_chats_files_with_its_persisted_output_its_mcp_output_named_only_in_text_its_subagents_output_and_its_new_plan(
        home, chats, launch):
    with given("hub and the fake claude in sam's HOME, and SHED's plan file in plans/"):
        with_fake_claude(home)
        theirs = shed_plan(home)
    with when("sam starts GARDEN with private-chat, and its day leaves files beside SHED's and look-alike names"):
        garden = launch()
        list_both(chats, garden)
        plant_the_day(home, garden.session)
        garden.send(prompt=PROMPT)
    with and_("GARDEN saves a large shell output, a subagent saves one, and an MCP tool saves one named only in its "
              "answer's text, and one more large output comes without its path"):
        shell = garden.tool("Bash", {"command": "cat plum-list.txt"}, large=True)["path"]
        agent = garden.tool("Bash", {"command": "cat plum-roots.txt"}, large=True, agent_id="agent-plum-1",
                            agent_type="general-purpose")["path"]
        mcp_call = garden.tool("mcp__big__dump", {"what": "plum"}, large=True, mcp_server=MCP_SERVER)
        mcp = mcp_call["path"]
        unnamed = garden.tool("Bash", {"command": "cat plum-bark.txt"}, large=True, path_in_response=False)["path"]
    with then("all four sit in the one random folder of GARDEN's process, whose name does not hold the id"):
        folders = {os.path.dirname(os.path.dirname(path)) for path in (shell, agent, mcp, unnamed)}
        assert len(folders) == 1 and garden.session not in folders.copy().pop(), folders
    with and_("the MCP answer names the file only in its text, at the end of its first line before a full stop"):
        assert isinstance(mcp_call["response"], str) and mcp_call["response"].splitlines()[0].endswith(f" {mcp}.")
    with and_("the record lists the shell, subagent and MCP outputs once each, the MCP one without the full stop, "
              "and not the output that came without its path"):
        found = record_strings(home, garden.session)
        assert [found.count(path) for path in (shell, agent, mcp)] == [1, 1, 1], found
        assert mcp + "." not in found and unnamed not in found, found
    with when("in plan mode GARDEN's Write makes a new plan file, and another Write updates SHED's plan"):
        plan = os.path.join(claude_folder(home), "plans", "plum-move-squishy-petal.md")
        made = garden.tool("Write", {"file_path": plan, "content": PROMPT})
        updated = garden.tool("Write", {"file_path": theirs, "content": "paint the shed blue"})
    with then("Claude Code answers create for the new file and update for SHED's, and only the new one is recorded"):
        assert (made["response"]["type"], updated["response"]["type"]) == ("create", "update")
        found = record_strings(home, garden.session)
        assert found.count(plan) == 1 and theirs not in found, found
    with when("GARDEN ends with /exit"):
        before = snapshot(home)
        garden.end()
    with then("SessionEnd came with the reason prompt_input_exit, and claude exited on its own"):
        assert {"ended": garden.session, "reason": "prompt_input_exit", "code": 0} in fake_chat_log(home)
    with and_("every per-id path, the three recorded outputs and the new plan are gone, and nothing else changed: "
              "SHED's files, the look-alike names, the link to SHED's folder, debug/latest, history.jsonl, jobs/, "
              "paste-cache/, memory/, the scratchpad and the other tool's file with the id in its name"):
        removed = per_id_paths(home, garden.session) + [shell, agent, mcp, plan]
        assert_only_removed(before, snapshot(home), removed)
    with and_("the output that came without its path stays, so its tool-results folder and the random folder stay"):
        assert os.path.exists(unnamed)
    with and_("SHED's plan keeps the update and is not deleted"):
        with open(theirs) as handle:
            assert handle.read() == "paint the shed blue"
    with and_("GARDEN's pass files are gone, and its record is marked deleted and stays"):
        assert [os.path.exists(path) for path in pass_files(home, garden.session)] == [False, False]
        assert record_state(home, garden.session) == "deleted"


def test_nothing_outside_the_exact_shapes_is_recorded_or_deleted_paths_outside_the_claude_folder_one_level_short_or_deep_with_dot_dot_plans_in_a_sub_folder_or_not_md(
        home, chats, launch):
    with given("hub and the fake claude in sam's HOME, and SHED's plan file in plans/"):
        with_fake_claude(home)
        theirs = shed_plan(home)
    with when("sam starts GARDEN with private-chat, and its day leaves files beside SHED's"):
        garden = launch()
        list_both(chats, garden)
        plant_the_day(home, garden.session)
        claude, here = claude_folder(home), projects(home)[0]
        folder = os.path.join(claude, "projects", here, "00000000-0000-4000-8000-0000000000f1")
    with and_("GARDEN saves one large output of the exact shape, which hub must record"):
        recorded = garden.tool("Bash", {"command": "cat plum-list.txt"}, large=True)["path"]
    with and_("its shell outputs name paths outside the Claude folder, one level short, one level deep and with a "
              ".. part"):
        shell_paths = [os.path.join(home.root, "elsewhere", "projects", here, "f", "tool-results", "outside.txt"),
                       os.path.join(claude, "projects", here, "tool-results", "short.txt"),
                       os.path.join(folder, "tool-results", "sub", "deep.txt"),
                       os.path.join(folder, "tool-results", "..", "dot-dot.txt")]
        for path in shell_paths:
            garden.tool("Bash", {"command": "cat plum.txt"}, large=True, report_path=path)
    with and_("an MCP answer names a path outside the Claude folder"):
        mcp_outside = os.path.join(home.root, "elsewhere", "mcp-big-dump.txt")
        garden.tool("mcp__big__dump", {"what": "plum"}, large=True, mcp_server=MCP_SERVER, report_path=mcp_outside)
    with and_("new files from Write in a sub folder of plans/, not ending in .md, outside the Claude folder and "
              "with a .. part, and a Write that updates SHED's plan"):
        plan_paths = [os.path.join(claude, "plans", "sub", "nested.md"), os.path.join(claude, "plans", "notes.txt"),
                      os.path.join(home.work, "plans", "local.md"), os.path.join(claude, "plans", "..", "plum-notes.md")]
        answers = [garden.tool("Write", {"file_path": path, "content": PROMPT})["response"]["type"]
                   for path in plan_paths]
        updated = garden.tool("Write", {"file_path": theirs, "content": "paint the shed blue"})["response"]["type"]
        assert answers == ["create"] * 4 and updated == "update", (answers, updated)
    with then("the record holds the exact output and none of the other paths, in any spelling"):
        found = {os.path.normpath(text) for text in record_strings(home, garden.session)}
        assert recorded in found, found
        assert found.isdisjoint(os.path.normpath(path) for path in [*shell_paths, mcp_outside, *plan_paths, theirs])
    with when("GARDEN ends with /exit"):
        outside = {path: file_hash(path) for path in (shell_paths[0], mcp_outside, plan_paths[2])}
        before = snapshot(home)
        garden.end()
    with then("only the per-id paths and the exact output are gone, with the random folder it emptied"):
        removed = [*per_id_paths(home, garden.session), os.path.dirname(os.path.dirname(recorded))]
        assert_only_removed(before, snapshot(home), removed)
    with and_("the files outside the Claude folder and the temp root are there as they were"):
        assert {path: file_hash(path) for path in outside} == outside
    with and_("the record is marked deleted"):
        assert record_state(home, garden.session) == "deleted"


def test_a_closed_tab_still_deletes_the_chat_sighup_to_launcher_and_claude_sends_session_end_with_reason_other(
        home, chats, launch):
    with given("hub and the fake claude in sam's HOME"):
        with_fake_claude(home)
    with when("sam starts GARDEN with private-chat, and its day leaves files beside SHED's"):
        garden = launch()
        list_both(chats, garden)
        plant_the_day(home, garden.session)
    with and_("GARDEN saves one large output, the only file in its random folder"):
        output = garden.tool("Bash", {"command": "cat plum-list.txt"}, large=True)["path"]
        assert record_strings(home, garden.session).count(output) == 1
    with when("sam closes the tab, so SIGHUP reaches the launcher and claude"):
        before = snapshot(home)
        garden.hang_up()
    with then("claude ran SessionEnd with the reason other and exited 129 on its own, so the launcher neither killed "
              "it nor stopped waiting for it"):
        assert {"ended": garden.session, "reason": "other", "code": 129} in fake_chat_log(home)
    with and_("every per-id path and the output are gone, with its tool-results folder and the random folder above "
              "it, and nothing else changed"):
        removed = [*per_id_paths(home, garden.session), os.path.dirname(os.path.dirname(output))]
        assert_only_removed(before, snapshot(home), removed)
    with and_("GARDEN's pass files are gone, and its record is marked deleted"):
        assert [os.path.exists(path) for path in pass_files(home, garden.session)] == [False, False]
        assert record_state(home, garden.session) == "deleted"


REFUSED = [["--resume", SHED], ["-r"], ["-c"], ["--continue"], ["--session-id", SHED], ["--fork-session"], ["-p"],
           ["--print"], ["--teleport"], ["--from-pr", "7"], ["--bg"], ["--settings", "{}"],
           ["--dangerously-skip-permissions"], ["--model"], ["water the plum", "and the fern"]]


def run_launcher(home, *args):
    return subprocess.run([os.path.join(home.state, LAUNCHER), *args], cwd=home.work, env=home.env,
                          capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)


def records(home):
    folder = os.path.dirname(record_path(home, GARDEN))
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


def core_text(name):
    with open(os.path.join(PLUGIN, "parts", "core", "text", name), encoding="utf-8") as handle:
        return handle.read().strip()


def test_the_launcher_refuses_every_flag_off_its_allow_list_before_claude_runs_and_passes_the_allowed_ones_after_the_id(
        home, chats, launch):
    with given("hub and the fake claude in sam's HOME"):
        with_fake_claude(home)
    for words in REFUSED:
        with when(f"sam runs private-chat {' '.join(words)}"):
            refused = run_launcher(home, *words)
        with then("it exits 2 and says no chat started, claude never ran, and no record was written"):
            assert refused.returncode == 2 and "no chat started" in refused.stderr, (words, refused.stderr)
            assert not os.path.exists(home.env["HUB_FAKE_LISTING"] + ".chats.jsonl"), words
            assert records(home) == [], words
    with when("sam starts GARDEN with a model, a permission mode, an added folder in both forms and one prompt"):
        garden = launch("--model", "sonnet", "--permission-mode=plan", "--add-dir", home.work, "--add-dir=" + home.work,
                        PROMPT)
        list_both(chats, garden)
        started = next(entry for entry in fake_chat_log(home) if entry.get("started") == garden.session)
    with then("claude got the prompt first, then the fixed id and Remote Control off, then the allowed options"):
        assert started["args"] == [PROMPT, "--session-id", garden.session, "--settings", '{"remoteControlAtStartup": false}',
                                   "--model", "sonnet", "--permission-mode", "plan", "--add-dir", home.work,
                                   "--add-dir", home.work], started["args"]
    with when("GARDEN ends"):
        assert garden.end() == 0
    with then("its record is marked deleted"):
        assert record_state(home, garden.session) == "deleted"


def test_with_the_npm_wrapper_the_launcher_says_so_exits_1_and_starts_no_chat_and_writes_no_record(home):
    with given("hub, and a claude on PATH that is the npm wrapper cli-wrapper.cjs"):
        home.install()
        npm = os.path.join(home.root, "npm", "lib", "node_modules", "claude-code")
        os.makedirs(npm)
        wrapper, log = os.path.join(npm, "cli-wrapper.cjs"), os.path.join(home.root, "npm-claude.json")
        with open(wrapper, "w") as handle:
            handle.write(f"#!{sys.executable}\nimport json, os, sys\njson.dump({{'args': sys.argv[1:], 'env': "
                         f"dict(os.environ)}}, open({log!r}, 'w'))\n")
        os.chmod(wrapper, 0o755)
        os.makedirs(os.path.join(home.root, "npm", "bin"))
        os.symlink(wrapper, os.path.join(home.root, "npm", "bin", "claude"))
        home.env["PATH"] = os.path.join(home.root, "npm", "bin") + os.pathsep + home.env["PATH"]
    with when("sam runs private-chat with a model and a first prompt"):
        refused = run_launcher(home, "--model", "sonnet", PROMPT)
    with then("the launcher prints the npm line and exits 1"):
        assert refused.returncode == 1, (refused.returncode, refused.stderr)
        assert core_text("private_chat_npm.md") in refused.stderr, refused.stderr
    with and_("claude never ran and no record was written"):
        assert not os.path.exists(log), log
        assert records(home) == []


def test_a_chat_that_never_armed_keeps_every_file_says_so_and_the_doctor_names_a_starting_record_whose_launcher_is_gone(
        home, chats, launch):
    with given("hub and the fake claude in sam's HOME, but a claude whose hooks never run, as when the first fails"):
        with_fake_claude(home)
        silent = os.path.join(home.root, "silent-plugin")
        home.write_json(os.path.join(silent, "hooks", "hooks.json"), {"hooks": {}})
        home.env["HUB_FAKE_PLUGIN"] = silent
    with when("sam starts GARDEN with private-chat, and its day leaves files beside SHED's"):
        garden = launch()
        plant_the_day(home, garden.session)
        assert record_state(home, garden.session) == "starting"
        before = snapshot(home)
    with and_("GARDEN ends"):
        assert garden.end() == 0
    with then("the launcher says the chat did not become private, deletes nothing and drops the record"):
        assert core_text("private_chat_kept.md") in garden.printed, garden.printed
        assert_only_removed(before, snapshot(home), [])
        assert records(home) == []
    with when("starting records stay for SHED, written by hand, and for a chat whose launcher was killed, while a "
              "third chat's launcher still runs"):
        write_record(home, SHED, "starting")
        home.write_json(record_path(home, STRAY), {"id": STRAY, "state": "starting", "launcher_pid": garden.process.pid,
                                                   "launcher_start": "us:1"})
        home.write_json(record_path(home, CHILD), {"id": CHILD, "state": "starting", "launcher_pid": os.getpid(),
                                                   "launcher_start": start_of(home, os.getpid())})
        doctor = home.step("doctor", check=False).stdout
    with then("the doctor names the first two records, and not the one whose launcher runs"):
        named = [line for line in doctor.splitlines() if "never became private" in line]
        assert sorted(session for session in (SHED, STRAY, CHILD) for line in named if session in line) == sorted(
            [SHED, STRAY]), doctor
        assert any(record_path(home, SHED) in line for line in named), named


def test_uninstall_names_each_private_chat_not_deleted_yet_with_its_recorded_files_and_not_one_that_was(
        home, chats, launch):
    with given("hub and the fake claude in sam's HOME"):
        with_fake_claude(home)
    with when("SHED is started private and ends, so its record is marked deleted"):
        shed = launch()
        list_both(chats, shed)
        shed.end()
        assert record_state(home, shed.session) == "deleted"
    with and_("GARDEN saves a large output and still runs"):
        garden = launch()
        list_both(chats, garden)
        output = garden.tool("Bash", {"command": "cat plum-list.txt"}, large=True)["path"]
        assert record_state(home, garden.session) == "running"
        with open(record_path(home, garden.session)) as handle:
            temp_dir = json.load(handle)["temp_dir"]
    with when("sam uninstalls hub"):
        printed = home.step("uninstall").stdout
    with then("one line names GARDEN with its Claude folder and its temp root, and its recorded file follows on its "
              "own line"):
        lines = printed.splitlines()
        [line] = [text for text in lines if garden.session in text]
        assert os.path.realpath(claude_folder(home)) in line, line
        assert temp_dir and temp_dir in line, (temp_dir, line)
        assert lines[lines.index(line) + 1] == f"  {output}", lines
    with and_("SHED, whose files were deleted, has no line"):
        assert shed.session not in printed, printed


def test_clear_in_a_private_chat_deletes_garden_makes_the_new_chat_private_and_the_launchers_end_deletes_its_files_too(
        home, chats, launch):
    with given("hub and the fake claude in sam's HOME"):
        with_fake_claude(home)
    with when("sam starts GARDEN with private-chat, and its day leaves files beside SHED's"):
        garden = launch()
        list_both(chats, garden)
        plant_the_day(home, garden.session)
        before = snapshot(home)
    with and_("sam runs /clear in it"):
        cleared = garden.send(clear=True)
        new = cleared["id"]
    with then("GARDEN's record is marked deleted, and the new chat is listed under it, with no record of its own"):
        assert record_state(home, garden.session) == "deleted"
        assert not os.path.exists(record_path(home, new))
        with open(record_path(home, garden.session)) as handle:
            assert new in [child.get("id") for child in json.load(handle).get("children", [])]
    with and_("sam sees the private chat notice and not the clear line, and hub stores nothing of the new chat"):
        messages = [entry["answer"].get("systemMessage", "") for entry in cleared["answers"]]
        assert any("This chat is private." in message for message in messages), messages
        assert not any(core_text("private_chat_cleared.md") in message for message in messages), messages
        assert not os.path.exists(os.path.join(home.state, "sessions", new + ".json"))
    with and_("the new chat's files are there before the end"):
        assert [path for path in snapshot(home) if new in os.path.basename(path)]
    with when("the new chat ends, and the launcher looks again"):
        assert garden.end() == 0
    with then("every per-id path of GARDEN and of the new chat is gone, and everything else stays"):
        after = snapshot(home)
        assert not [path for path in after if new in os.path.basename(path)]
        assert_only_removed(before, after, per_id_paths(home, garden.session))
    with and_("the start of a normal chat with no variable shows no clear line"):
        assert core_text("private_chat_cleared.md") not in json.dumps(
            hook_in_shell(home, chats, chats.start(SHED, title="SHED", live=True, commands=True), SHED,
                          "SessionStart", source="clear"))


def background_log(home):
    """The fake's log of background chats, empty when none started."""
    path = home.env["HUB_FAKE_LISTING"] + ".bg.jsonl"
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [json.loads(line) for line in handle]


def test_the_fake_claude_starts_stops_and_removes_a_background_chat_in_a_worktree_from_a_chats_shell(home, launch):
    with given("hub and the fake claude with background chats on in sam's HOME"):
        with_fake_claude(home)
        home.env["HUB_FAKE_BG"] = "1"
        garden = launch()
    with when("GARDEN's shell runs claude --bg with a worktree and two --settings, the last one with an env"):
        settings = shlex.quote(json.dumps({"env": {"SHED_COLOUR": "green"}}))
        started = garden.tool("Bash", {"command": f"claude --bg --worktree shed --settings '{{}}' "
                                                  f"--settings {settings} 'tidy the shed'"}, run=True)
        chat = background_log(home)[-1]
        short = chat["short"]
    with then("it printed the short id of a new chat with its own id"):
        assert started["response"]["stdout"] == f"backgrounded · {short}\n", started["response"]
        assert chat["started"].startswith(short) and chat["started"] != garden.session
    with and_("its env has the private marks only with GARDEN's id from hub's settings, has the last settings' env "
              "and names its job folder"):
        assert chat["env"][VARIABLE] == garden.session and chat["env"][SKIP_HISTORY] == "1", chat["env"]
        assert chat["env"]["SHED_COLOUR"] == "green"
        job = os.path.join(os.path.realpath(claude_folder(home)), "jobs", short)
        assert chat["env"]["CLAUDE_JOB_DIR"] == job
    with and_("it runs in a locked worktree, its state.json has no worktreePath, and its SessionStart ran"):
        worktree = os.path.realpath(os.path.join(home.work, ".claude", "worktrees", "shed"))
        assert chat["cwd"] == worktree
        assert "locked" in home.git("worktree", "list", "--porcelain").stdout
        with open(os.path.join(job, "state.json")) as handle:
            assert "worktreePath" not in json.load(handle)
        assert chat["answers"] and all(answer["code"] == 0 for answer in chat["answers"]), chat["answers"]
    with when("GARDEN's shell stops and removes it"):
        garden.tool("Bash", {"command": f"claude stop {short} && claude rm {short}"}, run=True)
    with then("stop ran its SessionEnd, rm took the job folder, and the worktree stays"):
        stopped, removed = background_log(home)[-2:]
        assert stopped["args"] == ["stop", short] and stopped["answers"]
        assert removed["args"] == ["rm", short]
        assert not os.path.exists(job) and os.path.isdir(worktree)
    garden.end()

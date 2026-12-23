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
import re
import shlex
import shutil
import sys

import pytest

from chats import Chats
from conftest import DASH, PLUGIN, REPO
from steps import and_, given, then, when
from test_computer_apps import apps_folder, command_line as computer_command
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
PLUM_PAGE = "https://claude.ai/artifact/00000000"
PLUM_SLUG = "00000000-0000-4000-8000-0000000a1e01"
SHED_PAGE = "https://claude.ai/artifact/000000000"
GUARDS = {"state_files", "setup_guard", "computer_control", "key_store", "knowledge_only"}
# The one-line texts of a private chat and the values each one fills in. The clear check, the launcher and
# uninstall print the last four once their steps land, so the texts can be reviewed first.
ONE_LINE_TEXTS = {"private_chat_refusal.md": set(), "private_chat_cleared.md": set(),
                  "private_chat_kept.md": set(), "private_chat_npm.md": set(),
                  "private_chat_uninstall.md": {"id", "claude_dir"}}
# Every command a private chat runs as a read: the cli's own reads and the views of board and tasks.
READS = [["show"], ["screen", "--json"], ["screen", "--json", "--band"], ["doctor"], ["offers"], ["alarms"],
         ["board"], ["board", "chats"], ["board", "tasks"], ["board", "show", "SHED"], ["board", "roadmap"],
         ["board", "--json"], ["board", "tasks", "--json"], ["board", "--all"], ["tasks"], ["tasks", "--json"]]
APP_WORDS = {GARDEN: ("Seed Planner", "please add Seed Planner to the computer apps"),
             SHED: ("Water Plan", "please add Water Plan to the computer apps")}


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
    with then("GARDEN's start notice names the delete, what stays and the paths to delete by hand, for sam and the model"):
        with open(os.path.join(home.root, f"start-{GARDEN}.json.answer.json")) as handle:
            answer = json.load(handle)
        for shown in (answer.get("systemMessage", ""), answer.get("hookSpecificOutput", {}).get("additionalContext", "")):
            for word in ("/clear", "/branch", "/background", "Remote Control", "history.jsonl", GARDEN + ".jsonl"):
                assert word in shown, (word, shown)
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
    for session in (SHED, GARDEN):
        app, words = APP_WORDS[session]
        with when(f"sam's own words in {session} ask to remove the key and to add {app}"):
            hold_keys(home)
            transcript(chats, session, [typed(KEY_WORDS)])
            assert chats.tool(session, "Bash", {"command": key_command(home, NAME, KEY_WORDS)}).ran
            removal = run_in_chat(home, key_command(home, NAME, KEY_WORDS), session)
            transcript(chats, session, [typed(words)])
            add = computer_command(home, "add", app, "--words", words)
            assert chats.tool(session, "Bash", {"command": add}).ran
            added = run_in_chat(home, add, session)
        with then(f"both work in {session}, although GARDEN's row is hidden from hub's listing"):
            assert removal.returncode == 0, removal
            assert NAME not in home.state_file("key-names.json")["keys"]
            assert added.returncode == 0, added
            assert app in [entry["name"] for entry in home.state_file("computer-apps.json")["apps"]]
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
        with open(os.path.join(home.state, "computer-apps.json")) as handle:
            app_list = handle.read()
        if session == GARDEN:
            with and_("the app list's log and hub's history keep the change but not GARDEN's words or its id"):
                assert app_list.count(app) >= 2 and json.loads(app_list)["log"][-1]["change"] == "added"
                assert words not in app_list and GARDEN not in app_list, app_list
                assert "reason" in history[-1] and history[-1]["reason"] == "", history[-1]
                assert files_that_name(home, [words.encode(), allow_words.encode(), GARDEN.encode()],
                                       allowed={record_path(home, GARDEN)}) == []
        else:
            with and_("SHED's words go to the app list's log and hub's history, as always"):
                assert json.loads(app_list)["log"][-1]["words"] == words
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

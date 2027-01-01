"""The in-place resume of an interactive chat: no orphaned shell left in its tab.

A restart resumes an interactive chat in place: after /exit its tab drops to a
shell, and the resume command is typed back into that same tab. Anything that
fails between the two used to leave the tab at a bare shell, neither resumed
nor closed. This slice covers the fix:

- the resume is typed only once the tab is at an idle shell prompt, never while
  it is still printing the exit line;
- after an upgrade the wait for the chat to come back is doubled, since the
  first launch of a freshly upgraded binary is slow;
- a resume that does not come back is typed once more before it is given up;
- a resume that still does not come back has its tab closed the safe way, so
  the outcome is always one of two, resumed or closed, and never a dead shell;
- a tab is closed only when nothing is launching in it, so a slow cold-start
  resume is never closed as if it were an orphan;
- the resume line goes only into an empty prompt: a program or a script in
  front, a listing that can not be read or a moved tab gets nothing typed,
  Ctrl-C drops a half-typed line first, and a shell without a line editor gets
  no line longer than the terminal keeps.

The heavy scenario drives the real restart against the terminal fakes from
test_restart.py. The focused checks drive the resume path directly with a stub
terminal and scripted screen states and process rows, so the timing is exact.
"""
import argparse
import importlib.util
import itertools
import json
import os
import shlex
import shutil
import subprocess
import sys
import time

import pytest

from chats import SESSIONS
from conftest import PLUGIN
from dialogs import _send
from steps import and_, given, then, when
from test_restart import REAL_TMUX, World, record_path, run_log, set_busy, wait_for  # noqa: F401
from tmux_servers import fresh_server_name

RESTART_FILE = os.path.join(PLUGIN, "parts", "restart", "restart.py")
IDLE = f"chat WEB\n\n{'-' * 30}\n❯ \n{'-' * 30}\n? for shortcuts\n"
BUSY = f"chat WEB\n\n{'-' * 30}\n❯ \n{'-' * 30}\n✻ Working (esc to interrupt)\n"


@pytest.fixture(autouse=True)
def own_sessions(monkeypatch):
    """GARDEN and SHED need session ids here, but other tests start them by name. So each test adds the ids to the
    shared table, and pytest takes them out after."""
    for name, session in (("GARDEN", "00000000-0000-4000-8000-0000000000b2"),
                          ("SHED", "00000000-0000-4000-8000-0000000000b3")):
        monkeypatch.setitem(SESSIONS, name, session)


def load():
    spec = importlib.util.spec_from_file_location("restart_resume_under_test", RESTART_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# the heavy scenario, against the real terminal fakes

@pytest.fixture
def world(home, tmp_path):
    made = World(home, tmp_path)
    yield made
    made.close()


def closes(world):
    return [call for call in world.osascript_calls() if "close each_session" in call]


def one_file(folder, name):
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text("{}")
    return str(path)


def test_each_chat_comes_back_with_the_flags_it_was_started_with_and_the_prompt_as_one_argument(world, tmp_path):
    spaced, second = one_file(tmp_path / "My Config", "mcp.json"), one_file(tmp_path / "other", "mcp.json")
    hooks = json.dumps({"env": {"MODE": "two words"}, "disableAllHooks": True})
    first_prompt = "fix the bug with --dangerously-skip-permissions"
    flags = {
        "WEB": ["--settings", hooks, "--tools", "", "--mcp-config", spaced, second],
        "DOCS": ["--strict-mcp-config", "--setting-sources=user", "--append-system-prompt",
                 "- never push\n- it's fine to commit", "--disallowedTools", "Bash(git push *)", "WebFetch"],
        "API": ["--model", "opus", "--verbose", "--color-theme", "dark blue"],
        "LOBBY": ["--deny-network", "--model", "opus"],
    }
    with given("WEB's last flag names two MCP files, one with a space in its path, DOCS was started with bans and "
               "with a first prompt, API with a flag hub does not know, and LOBBY with a limit hub does not know"):
        for name, words in flags.items():
            prompt = ["--", first_prompt] if name == "DOCS" else []
            world.start(name, flags=[shlex.quote(word) for word in words + prompt])
            world.answer(name, "ready")
        assert next(line["prompt"] for line in world.events() if line["name"] == "DOCS") == first_prompt
    with and_("the record of WEB holds its arguments cut at each space, as an older hub wrote them on macOS"):
        path = os.path.join(world.home.state, "sessions", SESSIONS["WEB"] + ".json")
        with open(path) as handle:
            record = json.load(handle)
        with open(path, "w") as handle:
            json.dump(dict(record, args=" ".join(record["args"]).split(" ")), handle)
    with when("the restart is planned"):
        rows = {row["name"]: row for row in json.loads(world.restart("plan", "--json").stdout)}
        shown = world.restart("plan").stdout
    with then("every value is whole, the plan names the flag API loses, and it shows no value in JSON"):
        assert rows["WEB"]["flags"] == ["--settings", "{...}", *flags["WEB"][2:]]
        assert rows["DOCS"]["flags"] == flags["DOCS"]
        assert rows["API"]["flags"] == ["--model", "opus", "--verbose"]
        api = next(line for line in shown.splitlines() if " API: " in line)
        assert "does not come back with --color-theme" in api and "dark blue" not in api
        assert "two words" not in shown and "--settings '{...}'" in shown
    with and_("LOBBY is left running, because a restart would lift its limit"):
        assert rows["LOBBY"]["action"] == "leave" and "--deny-network" in rows["LOBBY"]["why"]
    with when("the restart runs"):
        started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("the others come back at the first try, with their flags and the resume prompt as one argument"):
        assert {name: results[name] for name in ("WEB", "DOCS", "API")} == dict.fromkeys(("WEB", "DOCS", "API"), "back")
        events = world.events(started)
        assert not [line for line in events if line["event"] == "resume-failed"]
        for name in ("WEB", "DOCS", "API"):
            resumed, = [line for line in events if line["event"] == "resume" and line["name"] == name]
            assert resumed["args"][:-2] == ["--resume", SESSIONS[name], "-n", name,
                                           *(flags["WEB"] if name == "WEB" else rows[name]["flags"])]
            assert resumed["args"][-2] == "--" and resumed["args"][-1] == resumed["prompt"]
            assert len(resumed["prompt"].split()) > 5 and first_prompt not in resumed["prompt"]
    with and_("LOBBY was never stopped, and the report says why"):
        assert not [line for line in events if line["name"] == "LOBBY"]
        assert "--deny-network" in report
    with when("a second plan is made"):
        again = {row["name"]: row["flags"] for row in json.loads(world.restart("plan", "--json").stdout)}
    with then("the flags are the same, and the prompt of the first resume is not among them"):
        assert again == {name: rows[name]["flags"] for name in flags}


CALL_IDS = itertools.count(1)


def tool_call(name, tool_input, result=None):
    """The line of a chat's log with a tool call, as Claude Code writes it, and with a result the line of its
    answer after it."""
    call_id = f"toolu_{next(CALL_IDS):04d}"
    line = json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": call_id, "name": name, "input": tool_input}]}}) + "\n"
    answer = {"type": "user", "message": {"role": "user", "content": [
        {"tool_use_id": call_id, "type": "tool_result", "content": [{"type": "text", "text": result}]}]}}
    return line + (json.dumps(answer) + "\n" if result is not None else "")


# Made-up artifact slugs, which a publish of a new artifact gets only in its answer
SEED_PLAN = "00000000-0000-4000-8000-5eed0000a001"
FROST_LOG = "00000000-0000-4000-8000-5eed0000a002"
OLD_PAGE = "00000000-0000-4000-8000-5eed0000a003"


def test_a_chat_with_timers_and_watches_hears_each_word_for_word_when_it_comes_back(world):
    # the note keeps its entries by id, so the timers are named in the order of their ids
    frost = "Run the frost check.\nThen water the shed, and \"say so\" in GARDEN."
    timers = [{"id": "0b127d7d", "schedule": "30 14 25 12 *", "recurring": False, "prompt": "Look at the seed order"},
              {"id": "a5b221a9", "schedule": "*/10 * * * *", "recurring": True, "prompt": frost}]
    with given("WEB's last reply ended with a loop that sets itself once and a repeating frost check, and DOCS "
               "runs beside it with no timer"):
        for name in ("WEB", "DOCS"):
            world.start(name)
        _send(world.home, "Stop", "Stop.json", SESSIONS["WEB"], session_crons=timers)
    with and_("WEB's log holds the calls that set both timers, an older timer it deleted, a watch it undid and "
              "one it still has, and artifacts it published or edited, which a publish watches too, one undone"):
        with open(world.record("WEB")["transcript_path"], "a") as handle:
            handle.write(tool_call("CronCreate", {"cron": "*/5 * * * *", "recurring": True,
                                                  "prompt": "Run the old frost check"}))
            for entry in timers:
                handle.write(tool_call("CronCreate", {"cron": entry["schedule"], "recurring": entry["recurring"],
                                                      "prompt": entry["prompt"]}))
            handle.write(tool_call("mcp__moon-rover__watch", {"slug": "5eed-old"}))
            handle.write(tool_call("mcp__moon-rover__watch", {"slug": "5eed-kept"}))
            handle.write(tool_call("mcp__moon-rover__unwatch", {"slug": "5eed-old"}))
            handle.write(tool_call("mcp__moon-rover__publish_version", {"title": "Seed plan", "content": "<p>"},
                                   result=json.dumps({"slug": SEED_PLAN, "version": "v1"})))
            handle.write(tool_call("mcp__moon-rover__edit_version", {"slug": FROST_LOG, "edits": []}))
            handle.write(tool_call("mcp__moon-rover__publish_files", {"slug": OLD_PAGE, "files": []}))
            handle.write(tool_call("mcp__moon-rover__unwatch", {"slug": OLD_PAGE}))
    with and_("both answer ready, and WEB's record goes when it exits, as Claude Code's end hook drops it"):
        for name in ("WEB", "DOCS"):
            world.answer(name, "ready")
        emptied = os.path.join(world.folder, "record-after-exit.json")
        with open(emptied, "w") as handle:
            json.dump({}, handle)
        world.status("WEB", f"{emptied}\n{record_path(world, 'WEB')}", ".exit-move")
    with when("the restart runs"):
        started, _, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("both are back, and WEB's resume prompt names each timer with its schedule and its whole prompt, "
              "then the watches it still had, its artifacts by slug, right after the screen"):
        assert {name: results[name] for name in ("WEB", "DOCS")} == {"WEB": "back", "DOCS": "back"}
        prompts = {line["name"]: line["prompt"] for line in world.events(started) if line["event"] == "resume"}
        assert (". These timers did not come back, so set each one again: a one-time timer on the schedule "
                "`30 14 25 12 *` with the prompt \"Look at the seed order\" and a repeating timer on the schedule "
                f"`*/10 * * * *` with the prompt \"{frost}\". These watches did not come back, so start each one "
                "again: `mcp__moon-rover__watch` with the input `{\"slug\": \"5eed-kept\"}`, "
                f"`mcp__moon-rover__watch` with the input `{{\"slug\": \"{SEED_PLAN}\"}}` and "
                f"`mcp__moon-rover__watch` with the input `{{\"slug\": \"{FROST_LOG}\"}}`. Read that file"
                in prompts["WEB"]), prompts["WEB"]
        assert "old frost check" not in prompts["WEB"] and "5eed-old" not in prompts["WEB"]
        assert OLD_PAGE not in prompts["WEB"]
    with and_("DOCS's resume prompt names no timer"):
        assert "These timers" not in prompts["DOCS"] and ".txt. Read that file" in prompts["DOCS"]


def down_files(world, name):
    """The down mark and the lost-message file the restart part keeps for the chat while it is down."""
    folder = os.path.join(world.home.state, "restart", "down")
    return (os.path.join(folder, SESSIONS[name] + ".json"), os.path.join(folder, SESSIONS[name] + ".lost.jsonl"))


def send_to(world, sender, to, failed, event="PostToolUse"):
    """The sender's SendMessage to `to`, as Claude Code reports it after the call. PostToolUse gets an answer and
    PostToolUseFailure an error."""
    tool_input = {"to": to, "summary": "the seed order", "message": "the seed order is in"}
    if event == "PostToolUseFailure":
        return _send(world.home, event, "tasks/PostToolUseFailure.Agent.json", SESSIONS[sender],
                     tool_name="SendMessage", tool_input=tool_input, error="connect failed", is_interrupt=False)
    return _send(world.home, event, "tasks/PostToolUse.SendMessage.notify.json", SESSIONS[sender],
                 tool_input=tool_input, tool_response={"success": not failed, "message": "connect failed" if failed else "sent"})


def test_messages_sent_to_a_chat_down_for_its_restart_are_named_when_it_comes_back(world):
    address = "/tmp/cc-socks/1002.sock"
    with given("WEB and DOCS run and answer ready, DOCS has an inbox address and its resume will fail"):
        for name in ("WEB", "DOCS"):
            world.start(name)
            world.answer(name, "ready")
        record_file = os.path.join(world.home.state, "sessions", SESSIONS["DOCS"] + ".json")
        with open(record_file) as handle:
            record = json.load(handle)
        with open(record_file, "w") as handle:
            json.dump(dict(record, address=address), handle)
        world.status("DOCS", "", ".resume-fails")
    with when("the restart runs"):
        _, _, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("DOCS is NOT BACK and is marked down with its name and pid, and WEB, which came back, has no mark"):
        assert results["DOCS"].startswith("NOT BACK") and results["WEB"] == "back", results
        mark_file, lost_file = down_files(world, "DOCS")
        with open(mark_file) as handle:
            mark = json.load(handle)
        assert (mark["name"], mark["pid"], mark["address"]) == ("DOCS", record["pid"], address)
        assert not any(os.path.exists(path) for path in down_files(world, "WEB"))
    with when("GARDEN's send to DOCS's old address fails, and SHED's send to the name DOCS fails as a "
              "PostToolUseFailure"):
        for name in ("GARDEN", "SHED"):
            _send(world.home, "SessionStart", "SessionStart.json", SESSIONS[name], session_title=name)
        send_to(world, "GARDEN", "uds:" + address, failed=True)
        send_to(world, "SHED", "DOCS", failed=True, event="PostToolUseFailure")
    with and_("a send to DOCS that arrived, and a failed one from GARDEN to WEB, which is up, come too"):
        send_to(world, "GARDEN", "DOCS", failed=False)
        send_to(world, "GARDEN", "WEB", failed=True)
    with then("the lost file names GARDEN and then SHED, and nothing else"):
        with open(lost_file) as handle:
            assert [json.loads(line)["sender"] for line in handle] == ["GARDEN", "SHED"]
    with when("DOCS comes back"):
        back = _send(world.home, "SessionStart", "SessionStart.json", SESSIONS["DOCS"], source="resume",
                     session_title="DOCS")
    with then("its first context names both senders once, and both down files are gone"):
        line = ("While this chat was down for its restart, GARDEN and SHED sent it a message that did not arrive. "
                "Ask each to send it again.")
        assert back.context.count(line) == 1, back.context
        assert not any(os.path.exists(path) for path in (mark_file, lost_file))
    with when("DOCS starts again"):
        again = _send(world.home, "SessionStart", "SessionStart.json", SESSIONS["DOCS"], source="resume",
                      session_title="DOCS")
    with then("it gets no lost line"):
        assert "did not arrive" not in again.context


def start_in_background(world, name, *flags):
    world.home.run(["claude", "--bg", "--session-id", SESSIONS[name], "-n", name, *flags], cwd=world.home.work)
    world.status(name, "idle")
    wait_for(lambda: (world.row(name) or {}).get("status") == "idle", f"{name} to run in the background")
    world.answer(name, "ready")


def test_a_background_chat_keeps_its_session_unless_the_restart_changes_one_of_its_options(world):
    saved = ["--model", "opus", "--permission-mode", "auto", "--disallowedTools", "Bash(git push *)", "WebFetch"]
    with given("LOBBY runs in the background in auto mode with two banned tools, and API there with no flags"):
        start_in_background(world, "LOBBY", *saved)
        start_in_background(world, "API")
    for asked in ((), ("--auto", "--only", "LOBBY", "--model", "opus"), ("--only", "LOBBY", "--model", "keep")):
        with when(f"a restart runs with {' '.join(asked) or 'no options'}, which changes nothing of LOBBY"):
            old = world.row("LOBBY")["pid"]
            world.answer("LOBBY", "ready")
            started, report, results = world.run_to_end("--no-upgrade", "--wait", "0.1", *asked)
        with then("it is resumed without flags, so the same session wakes with its saved options"):
            assert results["LOBBY"] == "back"
            resumed, = [line for line in world.events(started) if line["event"] == "resume" and line["name"] == "LOBBY"]
            assert resumed["args"][:3] == ["--resume", SESSIONS["LOBBY"], "--"]
            assert world.row("LOBBY")["pid"] not in (None, old)
    with and_("the first restart, of every chat, brought API back the same way"):
        assert world.row("API")["pid"] and "copy" not in world.restart("plan").stdout
    with when("a restart moves both to another model"):
        switch = ("--no-upgrade", "--model", "claude-opus-5-5")
        world.answer("LOBBY", "ready")
        world.answer("API", "ready")
        shown = world.restart("plan", *switch).stdout
        started, report, results = world.run_to_end("--wait", "0.1", *switch)
    with then("each comes back as a copy, LOBBY's with all its saved options, and the plan and report say so"):
        resumed = {line["name"]: line for line in world.events(started) if line["event"] == "resume"}
        kept = [word for word in saved if word not in ("--model", "opus")]
        assert resumed["LOBBY"]["args"][2:-2] == [*kept, "--model", "claude-opus-5-5"]
        assert resumed["API"]["args"][2:-2] == ["--model", "claude-opus-5-5"]
        assert shown.count("comes back as a copy with a new session id") == 2
        for name in ("LOBBY", "API"):
            assert resumed[name]["session"] != SESSIONS[name]
            assert f"back as a copy with a new session id ({resumed[name]['session'][-8:]})" in results[name]
            assert "keeps its own saved options, so the flags you passed started a copy" in results[name]
            assert results[name] in report


def test_new_flags_wait_when_the_options_saved_for_a_background_chat_can_not_be_read(world):
    with given("LOBBY runs in the background with a banned tool"):
        start_in_background(world, "LOBBY", "--disallowedTools", "WebFetch")
        path = os.path.join(world.home.root, ".claude", "jobs", SESSIONS["LOBBY"][-8:], "state.json")
    for state, words in {"damaged": "{", "not a list of words": '{"respawnFlags": "--disallowedTools WebFetch"}',
                         "gone": None}.items():
        with when(f"the file with its saved options is {state}"):
            if words is None:
                os.unlink(path)
            else:
                with open(path, "w") as handle:
                    handle.write(words)
        with then("a plain restart still brings it back, and one with a new model leaves it running and says why"):
            plain, = json.loads(world.restart("plan", "--json").stdout)
            switched, = json.loads(world.restart("plan", "--json", "--model", "fable").stdout)
            assert (plain["action"], plain["flags"]) == ("restart", [])
            assert switched["action"] == "leave" and "could not be read" in switched["why"], state


def test_a_background_chat_is_not_started_twice_while_the_chat_listing_fails(world, monkeypatch, tmp_path):
    with given("LOBBY, in the background, is stopped, the restart waits on busy WEB, and the listing starts to fail"):
        start_in_background(world, "LOBBY")
        world.start("WEB", "tmux")
        set_busy(world, "WEB")
        world.answer("LOBBY", "ready")
        world.answer("WEB", "ready")
        begun = world.begin("--upgrade", "--wait", "0.2")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun) and not world.row("LOBBY"), "LOBBY to be stopped")
        open(os.path.join(world.chats, "listing-fails"), "w").close()
    with when("LOBBY's turn to be resumed comes"):
        started, report, results = world.finish(begun)
    with then("nothing was started, and the result says why and gives the command"):
        assert not [line for line in world.events(started) if line["event"] == "resume" and line["name"] == "LOBBY"]
        assert results["LOBBY"].startswith("NOT BACK") and f"--resume {SESSIONS['LOBBY']}" in results["LOBBY"]
        assert "the chat listing (claude agents --json) failed" in results["LOBBY"]

    with given("a listing that fails twice and then shows that the user resumed the chat"):
        started_by_hub, looks = [], []

        def row_now(row):
            looks.append(row)
            run.listing_failed = len(looks) < 3
            return None if run.listing_failed else {"pid": 222, "name": "WEB"}

        restart, run = make_run(monkeypatch, tmp_path, row_now=row_now)
        monkeypatch.setattr(restart, "call", lambda words, cwd=None: started_by_hub.append(words) or (0, ""))
    with then("hub looks again, finds it and starts nothing"):
        assert run.resume_once(a_row(kind="background"), "") == "back, resumed by hand"
        assert started_by_hub == []


def test_a_chat_resumed_by_hand_in_another_tab_gets_no_second_copy_while_the_chat_listing_fails(world):
    with given("DOCS is stopped in its tmux pane, the restart waits on busy WEB, and the listing starts to fail"):
        world.home.env.update(HUB_RESTART_LISTING_WAIT="1", HUB_RESTART_RESUME_WAIT="4")
        for name in ("DOCS", "WEB"):
            world.start(name, "tmux")
            world.answer(name, "ready")
        set_busy(world, "WEB")
        begun = world.begin("--upgrade", "--wait", "0.2")
        wait_for(lambda: "WEB: waiting, busy" in run_log(begun) and not world.row("DOCS"), "DOCS to be stopped")
        open(os.path.join(world.chats, "listing-fails"), "w").close()
    with when("the user resumes DOCS by hand in another tab, and then its turn to be resumed comes"):
        world.open_pane("another tab", "tmux")
        world.type("another tab", f"cd {world.home.work} && claude --resume {SESSIONS['DOCS']} -n DOCS")
        wait_for(lambda: world.record("DOCS"), "DOCS to run again")
        started, report, results = world.finish(begun)
    with then("DOCS is left where it runs, and nothing is typed in its old tab"):
        assert results["DOCS"] == "back, resumed by hand", results
        assert [line["event"] for line in world.events(started) if line.get("name") == "DOCS"
                and line["event"] in ("stop", "resume")] == ["stop", "resume"]


def test_a_flag_value_in_json_is_written_only_to_the_file_the_user_alone_can_read(world):
    hooks = json.dumps({"env": {"MADE_UP_VALUE": "only-in-one-file"}})
    with given("WEB was started with settings in JSON, its resume will fail, and it answered ready"):
        world.home.env.update(HUB_RESTART_RESUME_WAIT="2", HUB_RESTART_RESUME_IDLE_WAIT="3")
        world.start("WEB", flags=["--settings", shlex.quote(hooks)])
        world.status("WEB", "", ".resume-fails")
        world.answer("WEB", "ready")
    with when("the restart runs and WEB does not come back"):
        begun = world.begin("--no-upgrade", "--wait", "0.1")
        started, report, results = world.finish(begun)
    with then("stopped.json holds the whole command and only the user can read it"):
        folder = next(where for where, _folders, names in os.walk(os.path.join(world.home.state, "restart"))
                      if "stopped.json" in names)
        path = os.path.join(folder, "stopped.json")
        with open(path) as handle:
            assert hooks in shlex.split(json.load(handle)["WEB"])
        assert os.stat(path).st_mode & 0o777 == 0o600
    with and_("the log, the report and the result name that file and hold no value"):
        assert results["WEB"].startswith("NOT BACK") and f"the command under WEB in {path}" in results["WEB"]
        assert path in report
        for name in os.listdir(folder):
            # WEB-screen.txt is the screen as it was, where the command that started WEB was typed
            if name not in ("stopped.json", "WEB-screen.txt") and os.path.isfile(os.path.join(folder, name)):
                with open(os.path.join(folder, name), errors="replace") as handle:
                    assert "only-in-one-file" not in handle.read(), name


def test_flags_are_read_as_claude_code_reads_them():
    restart = load()
    cases = {
        "a joined value takes no word after it": (["--disallowedTools=Bash", "fix it"], ["--disallowedTools=Bash"], []),
        "one value is taken even when it starts with a dash": (
            ["--append-system-prompt", "--model is a word here", "--effort", "high"],
            ["--append-system-prompt", "--model is a word here", "--effort", "high"], []),
        "an optional value": (["--debug", "hooks,mcp", "--debug", "--ide"], ["--debug", "hooks,mcp", "--debug", "--ide"],
                              []),
        "what opens a session or runs once stays away": (
            ["--print", "--resume", "old", "--continue", "--session-id", "x", "--fork-session", "--bg", "--from-pr",
             "12", "--worktree", "--file", "a:b", "c:d", "--effort", "low", "first prompt"], ["--effort", "low"], []),
        "nothing after -- is a flag": (["--brief", "--", "--verbose"], ["--brief"], []),
        "unknown flags are named": (["--shiny=yes", "--max-hosts", "3", "--chrome"], ["--chrome"],
                                    ["--shiny", "--max-hosts"]),
    }
    for name, (words, kept, unknown) in cases.items():
        assert restart.split_flags(["claude", *words]) == (kept, unknown), name
    for flag, held in {"--shiny": False, "--theme": False, "--max-hosts": True, "--no-network": True,
                       "--read-only": True, "--sandbox-mode": True}.items():
        assert bool(restart.flags_problem([], [flag])) is held, flag
    for control_key in "\t", "\x7f":
        assert "can not be typed" in restart.flags_problem(["--append-system-prompt", f"a{control_key}b"], [])
    assert "too long" in restart.flags_problem(["--append-system-prompt", "a" * 9000], [])
    assert restart.flags_problem(["--append-system-prompt", "a\nb"], []) is None


def test_the_arguments_of_a_process_are_whole_and_its_environment_is_never_among_them(monkeypatch):
    sessions = load().sessions
    words = ["-c", "import time; time.sleep(60)", "a b", "", "{\"k\": \"v w\"}", "two\nlines", ""]
    process = subprocess.Popen([sys.executable, "-I", *words], env={"MADE_UP_VALUE": "never-read"})
    nameless = subprocess.Popen(["", "-I", *words], executable=sys.executable, env={"MADE_UP_VALUE": "never-read"},
                                cwd="/")  # with a folder Python forks, and posix_spawn refuses an empty name
    try:
        info = wait_for(lambda: (found := sessions.process_info(process.pid)) and found["args"][1:] == ["-I", *words]
                        and found, "the process to run its own program")
        assert "never-read" not in json.dumps(info)
        assert "never-read" not in json.dumps(sessions.process_info(nameless.pid))
        if sys.platform == "darwin":
            monkeypatch.setattr(sessions, "_darwin_args", lambda pid: None)
            assert sessions.process_info(process.pid)["args"][1:3] == ["-I", "-c"]
    finally:
        for started in (process, nameless):
            started.kill()
            started.wait()


def test_a_non_caller_chats_failed_resume_closes_its_tab_so_no_bare_shell_is_left(world):
    with given("WEB runs in tmux and DOCS in an iTerm tab, DOCS's resume will fail, and both answered ready"):
        world.home.env.update(HUB_RESTART_RESUME_WAIT="2", HUB_RESTART_RESUME_IDLE_WAIT="3",
                              HUB_RESTART_CLOSE_SETTLE="0.5")
        world.start("WEB", "tmux")
        world.start("DOCS", "iterm")
        world.status("DOCS", "", ".resume-fails")
        for name in ("WEB", "DOCS"):
            world.answer(name, "ready")
    with when("the restart runs"):
        started, report, results = world.run_to_end("--wait", "0.1")
    with then("WEB comes back"):
        assert results["WEB"] == "back"
    with and_("the resume was typed into DOCS twice, the first try and the one retry"):
        failed = [line for line in world.events(started) if line["event"] == "resume-failed"
                  and line["name"] == "DOCS"]
        assert len(failed) == 2
    with and_("DOCS is named NOT BACK with its by-hand resume command, and its tab was closed"):
        assert results["DOCS"].startswith("NOT BACK") and "--resume " + SESSIONS["DOCS"] in results["DOCS"]
        assert "its tab was closed after the resume did not bring it back" in results["DOCS"]
        assert "- DOCS (interactive): NOT BACK" in report
    with and_("DOCS's iTerm tab is gone, closed by its own id, and no bare shell is left"):
        assert not world.tab_open("DOCS")
        [close] = closes(world)
        assert 'if id of each_session is "ITERM-DOCS"' in close


# the focused checks, with a stub terminal and scripted screens and rows

class StubTerminal:
    """Records type_into and close calls and hands back scripted screens."""

    def __init__(self, screens=IDLE):
        self.screens = screens  # a string, or a zero-argument callable returning one
        # The tab's foreground programs as (pid, words), or (pid, parent pid, words), or a callable returning them
        self.front = [(1, ["-sh"])]
        self.typed = []
        self.closed = []
        self.calls = []  # "screen", "type" or "close", in the order they came

    def screen(self, _location):
        self.calls.append("screen")
        return self.screens() if callable(self.screens) else self.screens

    def type_into(self, _location, text, enter=True):
        self.calls.append("type")
        self.typed.append(text)
        return True

    def press(self, _location, _key):
        return True

    def gone(self, _location):
        return False

    def processes_on(self, _tty, foreground=False, parents=False):
        listed = self.front() if callable(self.front) else self.front
        return [(entry[0], entry[1] if len(entry) == 3 else 0, entry[-1]) if parents else (entry[0], entry[-1])
                for entry in listed]

    def notify(self, _title, _text):
        return True

    def close(self, location, tty):
        self.calls.append("close")
        self.closed.append((location, tty))
        return True


def a_row(**extra):
    row = {"name": "WEB", "session": SESSIONS["WEB"], "pid": 111, "kind": "interactive",
           "location": {"kind": "tmux", "pane": "%1"}, "tty": "ttys001", "flags": [], "caller": False}
    row.update(extra)
    return row


def make_run(monkeypatch, tmp_path, *, terminal=None, row_now, upgrade=False, other=None, front=None, job=None,
             jobs_from_listing=False):
    """A Run with the resume path's neighbours stubbed, so only the code under test runs.

    jobs_from_listing: read the shell's jobs from the stub terminal's process listing, as the real restart does,
    instead of using job.
    """
    restart = load()
    monkeypatch.setattr(restart, "POLL", 0.01)
    monkeypatch.setattr(restart, "RESUME_WAIT", 0.1)
    monkeypatch.setattr(restart, "RESUME_IDLE_WAIT", 1)
    monkeypatch.setattr(restart, "CLOSE_SETTLE", 0.1)
    monkeypatch.setattr(restart, "terminal", terminal or StubTerminal())
    monkeypatch.setattr(restart, "resume_command", lambda row, prompt=None: "claude --resume " + row["session"])
    monkeypatch.setattr(restart, "other_chat_in_tab", other if callable(other) else (lambda row: other))
    if front is not None:
        monkeypatch.setattr(restart, "program_in_front", front if callable(front) else (lambda row: front))
    if not jobs_from_listing:
        monkeypatch.setattr(restart, "shell_job_in_tab", lambda row: job)
    run = restart.Run(argparse.Namespace(upgrade=upgrade, shutdown=False), str(tmp_path), {})
    run.prompt = lambda row, note: "the resume prompt"
    run.row_now = row_now
    run.where_now = lambda row: row["location"]
    return restart, run


def test_the_upgrade_resume_wait_is_double_the_normal_one(monkeypatch, tmp_path):
    with given("the normal resume wait"):
        _restart, plain = make_run(monkeypatch, tmp_path, row_now=lambda row: None, upgrade=False)
        _restart2, upgrading = make_run(monkeypatch, tmp_path, row_now=lambda row: None, upgrade=True)
    with then("a plain round waits the normal time, and an upgrade round waits double it"):
        assert plain.resume_wait() == 0.1
        assert upgrading.resume_wait() == 0.2


def test_a_chat_the_user_resumed_in_another_tab_is_not_started_a_second_time(monkeypatch, tmp_path):
    with given("a stopped chat that already runs again under a new process"):
        terminal = StubTerminal()
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=lambda row: {"pid": 222, "name": "WEB"})
        row = a_row()
        run.stopped[row["session"]] = row
    with when("its turn to be resumed comes"):
        result = run.resume_once(row, "")
    with then("nothing is typed in its old tab, and it no longer counts as stopped"):
        assert result == "back, resumed by hand" and terminal.typed == []
        assert run.stopped == {}


def test_a_dead_background_row_is_not_the_chat_coming_back(monkeypatch, tmp_path):
    with given("a background chat whose old entry, with no pid, is all the listing shows"):
        restart, run = make_run(monkeypatch, tmp_path, row_now=lambda row: {"name": "WEB", "state": "blocked"})
        monkeypatch.setattr(restart, "call", lambda words, cwd=None: (0, ""))
    with when("it is resumed"):
        result = run.resume_once({**a_row(), "kind": "background"}, "")
    with then("it is reported as not back"):
        assert result.startswith("NOT BACK")


def test_the_resume_is_typed_only_once_the_tab_is_at_an_idle_prompt(monkeypatch, tmp_path):
    with given("a tab that is still printing the exit line for its first few reads, then reaches an idle prompt"):
        reads = {"count": 0}

        def screen():
            reads["count"] += 1
            return BUSY if reads["count"] <= 3 else IDLE

        terminal = StubTerminal(screens=screen)
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal,
                                row_now=lambda row: {"pid": 222 if terminal.typed else 111, "name": "WEB"})
    with when("the chat is resumed"):
        result = run.resume_once(a_row(), "")
    with then("the resume is typed once, only after the busy screens were read and an idle prompt was seen"):
        assert result == "back"
        assert terminal.typed == ["claude --resume " + SESSIONS["WEB"]]
        before_type = terminal.calls[:terminal.calls.index("type")]
        assert before_type.count("screen") >= 3


def test_a_resume_that_misses_the_first_time_is_typed_once_more_and_comes_back(monkeypatch, tmp_path):
    with given("a chat whose new process shows only after the resume has been typed a second time"):
        terminal = StubTerminal()

        def row_now(row):
            return {"pid": 222, "name": "WEB"} if len(terminal.typed) >= 2 else {"pid": 111, "name": "WEB"}

        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=row_now)
    with when("the chat is resumed"):
        result = run.resume_once(a_row(), "")
    with then("the resume is typed twice and the chat comes back, with no tab closed"):
        assert result == "back"
        assert terminal.typed == ["claude --resume " + SESSIONS["WEB"]] * 2
        assert terminal.closed == []


class BusyTerminal(StubTerminal):
    """A terminal that gives no answer while silent. A line typed then may arrive later or never."""

    def __init__(self, screens=IDLE):
        super().__init__(screens)
        self.silent = False
        self.silent_when_typed = False  # whether it stops answering when the first line is typed
        self.pressed = []

    def screen(self, location):
        return None if self.silent else super().screen(location)

    def type_into(self, location, text, enter=True):
        if self.silent_when_typed:
            self.silent, self.silent_when_typed = True, False
        super().type_into(location, text, enter)
        return not self.silent

    def press(self, _location, key):
        self.pressed.append(key)
        return not self.silent


def test_a_resume_line_whose_typing_failed_is_never_typed_again_unless_the_first_can_not_arrive_any_more(
        monkeypatch, tmp_path):
    line = "claude --resume " + SESSIONS["WEB"]

    def resume(after_typing, caller=False):
        """Resume WEB in a tab that stops answering at the typed line. after_typing(terminal) is its row since then."""
        terminal = BusyTerminal()
        terminal.silent_when_typed = True
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal,
                                row_now=lambda row: after_typing(terminal) if terminal.typed else None)
        run.where_now = lambda row: None if terminal.silent else row["location"]
        in_background = []
        monkeypatch.setattr(restart, "call", lambda words, cwd=None: in_background.append(words) or (0, ""))
        row = a_row(caller=caller)
        result = run.resume_once(row, "")
        run.alert_not_back(row)
        assert in_background == [], "a second copy was started in the background"
        return terminal, result

    with when("the line arrives late and the chat comes back"):
        terminal, result = resume(lambda _terminal: {"pid": 222, "name": "WEB"})
    with then("it was typed once and the chat is back"):
        assert (terminal.typed, result) == ([line], "back")
    for caller in (False, True):
        with when("the tab goes on giving no answer"):
            terminal, result = resume(lambda _terminal: None, caller=caller)
        with then("nothing more is typed in it or started, it stays open, and the reason is the true one"):
            assert terminal.typed == [line] and terminal.closed == []
            assert "its tab did not answer when the resume line was typed" in result, result
            assert "its tab is gone" not in result and "--resume " + SESSIONS["WEB"] in result, result

    def answers_again(terminal):
        terminal.silent = False
        return {"pid": 222, "name": "WEB"} if len(terminal.typed) > 1 else None

    with when("the tab answers again, at an idle prompt with no chat in it"):
        terminal, result = resume(answers_again)
    with then("the prompt is emptied, the line is typed once more and the chat is back"):
        assert (terminal.typed, result) == ([line, line], "back")
        assert terminal.pressed[-1] == "interrupt"


def test_a_failed_look_for_the_tab_is_made_again_and_a_failed_return_never_leaves_exit_behind_in_silence(
        monkeypatch, tmp_path):
    with given("a chat that is safe to stop, in a tab that one look can not find"):
        terminal = BusyTerminal()
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal,
                                row_now=lambda row: {"pid": 111, "name": "WEB", "status": "idle"})
        monkeypatch.setattr(restart, "runs", lambda _pid: True)
        monkeypatch.setattr(restart, "EXIT_WAIT", 0.1)
        run.check_release = lambda row: None
        run.needs_its_shell = lambda row: False
        row = a_row(cwd=str(tmp_path), answered_at=None, planned_at=0, jobs_may_stop=False)
        found = run.where_now
        run.where_now = lambda row: None
    with then("the reason is not one that ends a wait, while a tab that moved still is"):
        why = run.why_not_safe(row)
        assert why == "its tab could not be found at the last look" and not why.startswith(restart.FINAL)
        run.where_now = lambda row: {"kind": "tmux", "pane": "%9"}
        assert run.why_not_safe(row).startswith(restart.FINAL)

    def stop(backspace_works):
        """Type /exit in a tab that takes the text but not the Return. Returns why the chat was held."""
        box = {"text": ""}
        terminal.screens = lambda: IDLE.replace("-" * 30, "─" * 30).replace("❯ ", "❯ " + box["text"])

        def type_into(_location, text, enter=True):
            box["text"] = text
            return True

        def press(_location, key):
            if key == "backspace" and backspace_works:
                box["text"] = box["text"][:-1]
                return True
            return False

        terminal.type_into, terminal.press = type_into, press
        run.where_now = found
        why = run.type_exit(row) or run.wait_exit(row)
        return why, box["text"]

    with when("/exit is typed and the Return fails"):
        why, left = stop(backspace_works=True)
    with then("/exit is out of the box again, and the reason lets the calling chat try again"):
        assert left == "" and why == "its tab did not take the Return after /exit; /exit was taken back"
    with when("it can not be taken back either"):
        why, left = stop(backspace_works=False)
    with then("the report says that it may still be there"):
        assert left == "/exit" and why.endswith("/exit may still be in its input box, check it by hand"), why


def test_a_return_that_arrives_late_still_counts_as_a_stop_so_the_chat_is_resumed(monkeypatch, tmp_path):
    with given("a tab that stalls on the Return after /exit, so the Return arrives late, empties the box and the "
               "chat ends a moment after that"):
        terminal = StubTerminal()
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=lambda row: {
            "pid": 222 if len(terminal.typed) > 1 else 111, "name": "WEB", "status": "idle"})
        looks_before_the_end = {"left": 5}

        def runs(_pid):
            """Runs while /exit is in the box, and for some looks after the box is empty."""
            if "backspace" in pressed:
                looks_before_the_end["left"] -= 1
            return looks_before_the_end["left"] > 0

        pressed = []
        terminal.press = lambda _location, key: pressed.append(key) or key != "enter"
        box = IDLE.replace("-" * 30, "─" * 30)
        terminal.screens = lambda: box.replace("❯ ", "❯ /exit") if terminal.typed and "backspace" not in pressed \
            else box
        monkeypatch.setattr(restart, "runs", runs)
        monkeypatch.setattr(restart, "EXIT_WAIT", 2)
        monkeypatch.setattr(restart.sessions, "record", lambda _session: None)
        run.check_release = lambda row: None
        run.needs_its_shell = lambda row: False
        row = a_row(cwd=str(tmp_path), answered_at=None, planned_at=0, jobs_may_stop=False)
    with when("the chat is stopped"):
        held = run.stop_now(row)
    with then("it counts as stopped, and not as a chat that /exit was taken back from"):
        assert held is None and run.stopped == {row["session"]: row} and "enter" in pressed, held
    with and_("it is resumed in its tab"):
        assert run.resume_once(row, "") == "back"
        assert terminal.typed == ["/exit", "claude --resume " + SESSIONS["WEB"]]
    with given("the chat changes while /exit is typed, and its screen can not be read after the backspaces"):
        terminal.typed.clear()
        pressed.clear()
        looks_before_the_end["left"] = 1000
        drawn = terminal.screens
        terminal.screens = lambda: None if "backspace" in pressed else drawn()
        run.why_not_safe = lambda row: "busy"
    with then("the reason says that /exit may still be there, and not that it was taken back"):
        why = run.type_exit(row)
        assert why.endswith("/exit may still be in its input box, check it by hand"), why


def test_a_resume_that_never_comes_back_closes_the_tab_the_safe_way(monkeypatch, tmp_path):
    with given("a chat whose resume never confirms a new process, with a bare shell and nothing launching"):
        terminal = StubTerminal()
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal,
                                row_now=lambda row: {"pid": 111, "name": "WEB"})
    with when("the chat is resumed"):
        result = run.resume_once(a_row(), "")
    with then("it is named NOT BACK with its command, the retry was made, and its tab was closed"):
        assert result.startswith("NOT BACK") and "--resume " + SESSIONS["WEB"] in result
        assert terminal.typed == ["claude --resume " + SESSIONS["WEB"]] * 2
        assert "its tab was closed after the resume did not bring it back" in result
        assert terminal.closed == [({"kind": "tmux", "pane": "%1"}, "ttys001")]


def test_a_slow_cold_start_resume_is_not_closed_as_an_orphan(monkeypatch, tmp_path):
    with given("a resume that was typed but has not confirmed, while a claude is starting in the tab"):
        terminal = StubTerminal()
        # No other chat is in the tab when the resume is typed; a claude shows up only once it starts to launch.
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal,
                                row_now=lambda row: {"pid": 111, "name": "WEB"},
                                other=lambda row: {"title": "pid 999", "session": ""} if len(terminal.typed) >= 2
                                else None)
    with when("the chat is resumed"):
        result = run.resume_once(a_row(), "")
    with then("it is named NOT BACK but its tab is left open, since a chat may still be coming up in it"):
        assert result.startswith("NOT BACK")
        assert "a chat may still be coming up in it" in result
        assert terminal.closed == []


def test_a_tab_with_another_program_in_front_is_left_open_after_a_failed_resume(monkeypatch, tmp_path):
    with given("a resume that never confirms, with a program other than a shell running in front in the tab"):
        terminal = StubTerminal()
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal,
                                row_now=lambda row: {"pid": 111, "name": "WEB"},
                                front=lambda row: ["/usr/bin/vim", "notes.txt"] if len(terminal.typed) >= 2 else None)
    with when("the chat is resumed"):
        result = run.resume_once(a_row(), "")
    with then("its tab is left open, named with the program that runs in front, and no close was sent"):
        assert result.startswith("NOT BACK")
        assert "vim runs in front in it" in result
        assert terminal.closed == []


def test_the_calling_chats_failed_resume_never_closes_its_tab(monkeypatch, tmp_path):
    with given("the calling chat, whose resume never confirms a new process"):
        terminal = StubTerminal()
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal,
                                row_now=lambda row: {"pid": 111, "name": "HUB"})
    with when("the calling chat's resume is given up"):
        result = run.resume_failed(a_row(name="HUB", session=SESSIONS["HUB"], caller=True), "it did not come back")
    with then("it is named NOT BACK and its tab is left open, since its shell may be in use"):
        assert result.startswith("NOT BACK")
        assert "its tab was closed" not in result
        assert terminal.closed == []


# the resume line goes only into an empty prompt, in real shells on private tmux servers

@pytest.mark.parametrize("shell", ["sh", "bash"])
def test_a_half_typed_line_in_a_stopped_chats_tab_never_runs_and_an_empty_prompt_still_works(world, tmp_path, shell):
    marker = tmp_path / "water-plan-ran"
    with given(f"SHED and LOBBY are ready in {shell} tabs, and WEB is still busy"):
        for name in ("SHED", "LOBBY", "WEB"):
            world.start(name, "tmux", shell=shell)
        set_busy(world, "WEB")
        for name in ("SHED", "LOBBY", "WEB"):
            world.answer(name, "ready")
    with when("the restart has stopped SHED and LOBBY and waits on WEB"):
        begun = world.begin("--upgrade", "--wait", "1")
        wait_for(lambda: not world.row("SHED") and not world.row("LOBBY"), "SHED and LOBBY to exit")
    with and_("a line typed in SHED's tab ends in a backslash, so its shell waits for the rest of the command"):
        world.type("SHED", f"touch {marker} \\")
        world.status("WEB", "idle")
        started, _report, results = world.finish(begun)
    with then("SHED comes back once, and the half-typed line never ran"):
        assert results["SHED"] == "back", results
        assert not marker.exists()
        resumed = [line for line in world.events(started) if line["event"] == "resume" and line["name"] == "SHED"]
        assert len(resumed) == 1
    with and_("LOBBY comes back from its empty prompt, as before"):
        assert results["LOBBY"] == "back", results


def test_a_script_that_waits_for_an_answer_in_a_stopped_chats_tab_gets_nothing_typed(world, tmp_path):
    script, answer = tmp_path / "ask.sh", tmp_path / "seed-order.txt"
    script.write_text(f'read answer\nprintf %s "$answer" > {answer}\n')
    with given("GARDEN is ready, and once it exits, its tab runs bash ask.sh, which waits for an answer"):
        world.start("GARDEN", "tmux", after=f"; bash {script}")
        world.answer("GARDEN", "ready")
    with when("the restart runs"):
        _started, _report, results = world.run_to_end("--no-upgrade", "--wait", "0.1")
    with then("the script gets nothing, and the report names it and gives the resume command"):
        assert not answer.exists()
        assert results["GARDEN"].startswith("NOT BACK"), results
        assert "another program runs in its tab (ask.sh)" in results["GARDEN"] and "--resume" in results["GARDEN"]
        assert world.tab_open("GARDEN")


class Pane:
    """One shell in a private tmux server that the scenario starts and ends."""

    def __init__(self, shell, folder):
        self.server = fresh_server_name("e" + shell)  # a name no earlier scenario in this run used
        words = [shell, "-f"] if shell == "zsh" else [shell]  # -f: no first-run setup question in a fresh HOME
        started = subprocess.run([REAL_TMUX, "-L", self.server, "-f", os.devnull, "new-session", "-d", "-s", "garden",
                                  "-x", "200", "-y", "40", "env", "-i", f"HOME={folder}", "PATH=/usr/bin:/bin",
                                  "PS1=$ ", *words], capture_output=True, text=True)
        assert started.returncode == 0, f"tmux new-session failed ({started.returncode}): {started.stderr.strip()}"
        self.pane, self.tty = self.tmux("display-message", "-p", "-t", "garden", "#{pane_id} #{pane_tty}").split()

    def tmux(self, *words):
        return subprocess.run([REAL_TMUX, "-L", self.server, "-f", os.devnull, *words], capture_output=True,
                              text=True).stdout

    def row(self):
        return a_row(name="SHED", session=SESSIONS["SHED"], pid=-1, tty=self.tty,
                     location={"kind": "tmux", "server": self.server, "pane": self.pane})

    def end(self):
        self.tmux("kill-server")


@pytest.fixture
def pane(tmp_path):
    made = []
    yield lambda shell: made.append(Pane(shell, str(tmp_path))) or made[-1]
    for each in made:
        each.end()


def real_run(monkeypatch, tmp_path, server):
    """A Run that types into a real tmux pane. Only the look for another chat in the tab is left out."""
    restart = load()
    monkeypatch.setattr(restart, "POLL", 0.1)
    monkeypatch.setattr(restart, "RESUME_IDLE_WAIT", 5)
    monkeypatch.setattr(restart, "CLOSE_WAIT", 1)
    monkeypatch.setattr(restart, "other_chat_in_tab", lambda row: None)
    run = restart.Run(argparse.Namespace(upgrade=False, shutdown=False), str(tmp_path), {})
    run.server = server
    return restart, run


@pytest.mark.parametrize("shell", ["sh", "bash", "dash", "zsh"])
def test_a_long_resume_line_reaches_the_shell_whole_or_is_not_typed_at_all(monkeypatch, tmp_path, pane, shell):
    if not shutil.which(shell):
        pytest.skip(f"{shell} is not installed here, as in the Linux test image for zsh")
    count = tmp_path / "count"
    line = f"printf %s {'x' * 8000} | wc -c > {count}"
    with given(f"SHED's tab is an empty {shell} prompt"):
        tab = pane(shell)
        wait_for(lambda: "$" in tab.tmux("capture-pane", "-p", "-t", tab.pane), "the prompt")
        restart, run = real_run(monkeypatch, tmp_path, tab.server)
    with when("a resume line of over 8,000 bytes is typed there"):
        result = run.type_resume(tab.row(), line)
    with then("the shell runs the whole line, or nothing is typed and the reason names the shell"):
        if result is True:
            wait_for(lambda: count.exists() and count.read_text().strip(), "the line to run", seconds=20)
            assert count.read_text().strip() == "8000"
        else:
            assert result == f"nothing was typed because its resume line is too long for the shell in its tab ({shell})"
            assert "xxxx" not in tab.tmux("capture-pane", "-p", "-t", tab.pane) and not count.exists()
    with and_("a shell with its own line editor takes the whole line, and one without, such as dash, or sh where it "
              "is dash as on Debian, gets none of it"):
        assert (result is True) == restart.line_editor([shell]), result


def written(path, seconds=30):
    """The text a typed line wrote to path, or None when the line never ran within the wait.

    The line writes to a side file and then moves it to path, so path is complete the moment it appears.
    """
    end = time.time() + seconds
    while time.time() < end and not path.exists():
        time.sleep(0.05)
    return path.read_text() if path.exists() else None


@pytest.mark.parametrize("shell", ["sh", "bash", "zsh"])
def test_a_resume_prompt_with_a_line_break_comes_back_whole_after_the_ctrl_c(monkeypatch, tmp_path, pane, shell):
    if not shutil.which(shell):
        pytest.skip(f"{shell} is not installed here, as in the Linux test image for zsh")
    # A frost timer's prompt keeps its line break, and the resume line holds it inside its quotes. Typed right after
    # the Ctrl-C, bash lost part of such a line in 10 to 30 percent of tries and stayed at its "> " prompt.
    prompt = "Frost timer, every 30 minutes:\n" + "check the shop repo's build " * 40 + "\nand report back."
    tries = 12
    with given(f"SHED's tab is an empty {shell} prompt, and SHED's resume prompt has line breaks and a quote"):
        tab = pane(shell)
        wait_for(lambda: "$" in tab.tmux("capture-pane", "-p", "-t", tab.pane), "the prompt")
        restart, run = real_run(monkeypatch, tmp_path, tab.server)
        typed, type_into = [], restart.terminal.type_into
        monkeypatch.setattr(restart.terminal, "type_into",
                            lambda location, text, enter=True: typed.append(text) or type_into(location, text, enter))
        reads_ansi_quotes = subprocess.run([shell, "-c", "echo $BASH_VERSION$ZSH_VERSION"], capture_output=True,
                                           text=True).stdout.strip() != ""
    with when(f"its resume line is typed there {tries} times, each right after its Ctrl-C, as a restart types it"):
        got = []
        for attempt in range(tries):
            out = tmp_path / f"prompt-{attempt}"
            result = run.type_resume(tab.row(), f"printf %s {shlex.quote(prompt)} > {out}.part && mv {out}.part {out}")
            got.append((result, written(out)))
    with then("the shell runs every line, and each one gives back the prompt byte for byte"):
        assert got == [(True, prompt)] * tries, [(result, text and len(text)) for result, text in got]
    with and_("bash and zsh get the line breaks as $'\\n', so what is typed is one line with no raw line break in it"):
        assert all(("\n" not in text) == reads_ansi_quotes for text in typed), typed[0]


def test_nothing_is_typed_when_the_programs_in_the_tab_can_not_be_read(monkeypatch, tmp_path):
    with given("SHED's tab is open, but the listing of its programs comes back empty, as when ps fails"):
        terminal = BusyTerminal()
        terminal.front = []
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=lambda row: None)
        monkeypatch.setattr(restart, "CLOSE_WAIT", 0.5)
    with when("its resume line is due, and the listing stays empty for the whole wait"):
        result = run.type_resume(a_row(name="SHED", session=SESSIONS["SHED"]), "claude --resume x")
    with then("no key is pressed and nothing is typed, and the reason says the tab could not be checked"):
        assert result == "nothing was typed because the programs in its tab could not be read"
        assert terminal.typed == [] and terminal.pressed == []


def test_a_script_that_starts_just_after_the_first_look_gets_no_ctrl_c(monkeypatch, tmp_path):
    with given("SHED's tab shows only its shell at the first look, and bash ask.sh from then on"):
        terminal = BusyTerminal()
        looks = []
        script = (2, ["bash", "/Users/sam/garden/ask.sh"])
        terminal.front = lambda: looks.append(1) or [(1, ["-sh"])] + ([script] if len(looks) > 1 else [])
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=lambda row: None)
        monkeypatch.setattr(restart, "CLOSE_WAIT", 0.5)
    with when("its resume line is due"):
        result = run.type_resume(a_row(name="SHED", session=SESSIONS["SHED"]), "claude --resume x")
    with then("no key is pressed and nothing is typed, and the reason names the script"):
        assert result == "nothing was typed because another program runs in its tab (ask.sh)"
        assert terminal.typed == [] and terminal.pressed == []


def test_a_shell_that_waits_for_the_program_it_started_is_not_named_in_place_of_that_program(monkeypatch, tmp_path):
    wrapper = (1, 0, ["sh", "-c", "sh"])  # a program dash starts for -c stays in dash's process group
    installer = (1, 0, ["bash", "/Users/sam/garden/bootstrap.sh"])  # runs curl ... | sh, whose sh reads the tty
    for parent, program, named in (
            (wrapper, (2, 1, ["/usr/local/bin/python3", "/Users/sam/garden/starter.py"]), "python3"),
            (wrapper, (2, 1, ["sh", "/Users/sam/garden/ask.sh"]), "ask.sh"),
            (installer, (2, 1, ["sh"]), "bootstrap.sh")):
        with given(f"SHED's tab runs {named} in front, together with the shell it started or that started it"):
            terminal = BusyTerminal()
            terminal.front = [parent, program]
            restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=lambda row: None)
            monkeypatch.setattr(restart, "CLOSE_WAIT", 0.5)
            row = a_row(name="SHED", session=SESSIONS["SHED"])
        with when("its resume line is due"):
            result = run.type_resume(row, "claude --resume x")
        with then("no key is pressed and nothing is typed, and the reason names that program, not the shell"):
            assert result == f"nothing was typed because another program runs in its tab ({named})", result
            assert terminal.typed == [] and terminal.pressed == []
        with when("a shutdown would close its tab"):
            note = run.close_tab(row)
        with then("the tab is left open, and the note names that program too"):
            assert note == f"; its tab was left open, because {named} runs in front in it", note
            assert terminal.closed == []


class JobTerminal(StubTerminal):
    """A tab with only its shell in front, whose shell's jobs come from a list of looks.

    Each look at all the tty's processes takes the next listing from looks, and the last one repeats.
    """

    def __init__(self, looks):
        super().__init__()
        self.looks = list(looks)
        self.seen = 0

    def processes_on(self, tty, foreground=False, parents=False):
        if foreground:
            return super().processes_on(tty, foreground, parents)
        listed = self.looks[min(self.seen, len(self.looks) - 1)]
        self.seen += 1
        return listed if parents else [(pid, words) for pid, _parent, words in listed]


def test_a_shutdown_keeps_a_tab_whose_job_is_between_two_commands_at_the_first_look(monkeypatch, tmp_path):
    shell, loop = (1, 0, ["-sh"]), (5, 1, ["-sh"])  # the tab's shell, and the job it started: a while loop
    sleep = (6, 5, ["sleep", "0.3"])  # one short command the loop runs after another
    with given("SHED's shell runs a loop job, and the first look comes between two of its commands"):
        terminal = JobTerminal([[shell, loop], [shell, loop, sleep]])
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=lambda row: None,
                                jobs_from_listing=True)
        monkeypatch.setattr(restart, "CLOSE_WAIT", 1)
        row = a_row(name="SHED", session=SESSIONS["SHED"])
    with when("a shutdown would close its tab"):
        note = run.close_tab(row)
    with then("the shutdown looks again, sees the loop's next command, and leaves the tab open, so the job keeps "
              "running"):
        assert note == "; its tab was left open, because a job started from its shell still runs there (sleep)", note
        assert terminal.closed == [] and terminal.seen > 2
    with given("GARDEN's shell has a loop job too, but none of its commands shows at any look"):
        terminal = JobTerminal([[shell, loop]])
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=lambda row: None,
                                jobs_from_listing=True)
        monkeypatch.setattr(restart, "CLOSE_WAIT", 1)
    with when("a shutdown would close its tab"):
        note = run.close_tab(a_row(name="GARDEN", session=SESSIONS["GARDEN"]))
    with then("its tab is closed once nothing ran there for the whole quiet span"):
        assert note == "; its tab was closed", note
        assert len(terminal.closed) == 1 and terminal.seen > 2


def test_nothing_is_typed_when_the_tab_changed_right_before_the_ctrl_c(monkeypatch, tmp_path):
    with given("SHED's tty now belongs to another tab, as when its tab closed and a new one took the tty"):
        terminal = BusyTerminal()
        _restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=lambda row: None)
        run.where_now = lambda row: {"kind": "tmux", "pane": "%9"}
    with when("its resume line is due"):
        result = run.type_resume(a_row(name="SHED", session=SESSIONS["SHED"]), "claude --resume x")
    with then("no key is pressed and nothing is typed, and the reason says the tab changed"):
        assert result == "nothing was typed because its tab changed since the plan, or it could not be found again"
        assert terminal.typed == [] and terminal.pressed == []


class NoCtrlC(BusyTerminal):
    """A terminal whose Ctrl-C does not get through, as when tmux send-keys runs into its time limit."""

    def press(self, location, key):
        super().press(location, key)
        return key != "interrupt"


def test_a_ctrl_c_that_does_not_reach_the_tab_gets_no_line_typed_after_it(monkeypatch, tmp_path):
    with given("SHED's tab is an empty prompt, but the Ctrl-C that drops a half-typed line does not get through"):
        terminal = NoCtrlC()
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=lambda row: None)
        monkeypatch.setattr(restart, "CLOSE_WAIT", 0.5)
    with when("SHED is resumed"):
        result = run.resume_once(a_row(name="SHED", session=SESSIONS["SHED"]), "")
    with then("its line is not typed after the failed Ctrl-C, so it never joins a half-typed line there"):
        assert terminal.pressed == ["interrupt"] and terminal.typed == []
    with and_("SHED is NOT BACK, and the report says the Ctrl-C did not reach its tab"):
        assert result.startswith("NOT BACK"), result
        assert "nothing was typed because the Ctrl-C did not reach its tab" in result, result
    with when("the Ctrl-C fails because the tab has closed"):
        terminal = NoCtrlC()
        terminal.gone = lambda _location: True
        _restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=lambda row: None)
        result = run.type_resume(a_row(name="SHED", session=SESSIONS["SHED"]), "claude --resume x")
    with then("nothing is typed and the reason says the tab is gone"):
        assert (result, terminal.typed) == ("nothing was typed because its tab is gone", [])


def test_a_script_that_starts_while_the_tab_is_looked_up_or_right_after_the_quiet_second_gets_no_ctrl_c(
        monkeypatch, tmp_path):
    script = (2, ["bash", "/Users/sam/garden/ask.sh"])

    def resume(start_script_after):
        """Resume SHED in a tab where bash ask.sh starts once start_script_after(run, terminal, started) is set up."""
        terminal, started = BusyTerminal(), []
        terminal.front = lambda: [(1, ["-sh"])] + ([script] if started else [])
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=lambda row: None)
        monkeypatch.setattr(restart, "CLOSE_WAIT", 0.5)
        start_script_after(run, started)
        return terminal, run.type_resume(a_row(name="SHED", session=SESSIONS["SHED"]), "claude --resume x")

    def while_looked_up(run, started):
        run.where_now = lambda row: started.append(1) or row["location"]

    def after_the_quiet_second(run, started):
        quiet_prompt = run.quiet_prompt
        run.quiet_prompt = lambda row: (quiet_prompt(row), started.append(1))[0]

    for moment, start_script_after in (("while hub looks its tab up again, which takes seconds in iTerm",
                                         while_looked_up),
                                       ("right after its shell was alone in front for a second",
                                        after_the_quiet_second)):
        with given(f"SHED's tab shows only its shell, and bash ask.sh starts there {moment}"):
            terminal, result = resume(start_script_after)
        with then("no key is pressed and nothing is typed, and the reason names the script"):
            assert result == "nothing was typed because another program runs in its tab (ask.sh)", moment
            assert terminal.typed == [] and terminal.pressed == [], moment


def test_a_listing_of_the_tab_that_comes_back_empty_once_is_read_again(monkeypatch, tmp_path):
    with given("the first listing of SHED's programs comes back empty, as when ps fails once, and later ones "
               "show only its shell"):
        terminal, looks = BusyTerminal(), []
        terminal.front = lambda: [] if looks.append(1) or len(looks) == 1 else [(1, ["-sh"])]
        restart, run = make_run(monkeypatch, tmp_path, terminal=terminal, row_now=lambda row: None)
        monkeypatch.setattr(restart, "CLOSE_WAIT", 3)
    with when("its resume line is due"):
        result = run.type_resume(a_row(name="SHED", session=SESSIONS["SHED"]), "claude --resume x")
    with then("the listing is read again, and the line is typed after the Ctrl-C"):
        assert len(looks) > 1
        assert (result, terminal.pressed, terminal.typed) == (True, ["interrupt"], ["claude --resume x"])


def test_a_shell_counts_as_a_prompt_only_while_it_runs_no_script_and_no_command():
    restart = load()
    prompts = ["-zsh", "zsh -l", "zsh -il", "bash -i", "/bin/bash --login", "sh", "-sh", "bash -o vi",
               "bash --rcfile /Users/sam/.bashrc -i", "fish --login", "/bin/dash"]
    scripts = {"bash ask.sh": "ask.sh", "/bin/sh /Users/sam/garden/water-plan.sh": "water-plan.sh",
               "sh -c read answer": "sh", "bash -lc read": "bash", "bash -o pipefail ask.sh": "ask.sh",
               "zsh -- seed-order.zsh": "seed-order.zsh", "/bin/dash ./ask.sh": "ask.sh",
               "/usr/bin/vim notes.txt": "vim"}
    with given("the command lines of programs in front in a tab"):
        found = {line: restart.at_prompt(line.split()) for line in prompts + list(scripts)}
    with then("a login or interactive shell waits at its prompt"):
        assert [line for line in prompts if not found[line]] == []
    with and_("a shell that runs a script or a -c command does not, and the report names its script"):
        assert [line for line in scripts if found[line]] == []
        assert {line: restart.program_name(line.split()) for line in scripts} == scripts

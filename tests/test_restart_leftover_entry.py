"""A shutdown leaves no dead entry of a chat it closed in Claude Code's chat list.

A chat that began in the background and was resumed in a terminal has two rows
in `claude agents --json`. When its background process died without
`claude stop`, the background row outlives the terminal and looks like an idle
chat. `claude rm` takes it out, but also deletes the chat's job folder and
worktree. So hub removes an entry only when no work can be lost, and the report
says why one stayed.

These drive the real shutdown against the fakes from test_restart.py, whose
`claude rm` deletes those folders as the real one does.
"""
import json
import os
import signal
import subprocess
import sys
import time

import pytest

from chats import SESSIONS
from conftest import load_fixture
from steps import and_, given, then, when
from test_no_idle import seed_transcript
from test_restart import World, has_ended, move_shell, run_log, set_busy, wait_for, write_transcript

STAYED = "; its entry stayed in the chat list, because "
# GARDEN and SHED need session ids here, but other tests start them by name. So each test adds the ids to the
# shared table, and pytest takes them out after.
OWN_SESSIONS = {"GARDEN": "00000000-0000-4000-8000-0000000000b2", "SHED": "00000000-0000-4000-8000-0000000000b3"}


@pytest.fixture
def world(home, tmp_path, monkeypatch):
    for name, session in OWN_SESSIONS.items():
        monkeypatch.setitem(SESSIONS, name, session)
    made = World(home, tmp_path)
    yield made
    made.close()


def entry_id(name):
    return SESSIONS[name][-8:]


def second_id(name):
    return entry_id(name).replace("a", "b")


def leave_entry(world, name, folder=None, file_name="background", **fields):
    """A background row of the chat's session, as a background process that died without `claude stop` leaves it."""
    os.makedirs(os.path.join(world.chats, "rows"), exist_ok=True)
    with open(os.path.join(world.chats, "rows", f"{SESSIONS[name]}-{file_name}.json"), "w") as handle:
        json.dump({"cwd": folder or world.home.work, "kind": "background", "id": entry_id(name), "state": "blocked",
                   "startedAt": int(time.time() * 1000) - 60000, "sessionId": SESSIONS[name], "name": name,
                   **fields}, handle)


def job_folder(world, name, state='{"state": "blocked"}'):
    """The chat's job folder as Claude Code makes it: its two status files and an empty tmp."""
    folder = os.path.join(world.home.root, ".claude", "jobs", entry_id(name))
    os.makedirs(os.path.join(folder, "tmp"))
    write(os.path.join(folder, "state.json"), state)
    write(os.path.join(folder, "timeline.jsonl"), "{}\n")
    return folder


def write(path, text):
    with open(path, "w") as handle:
        handle.write(text)
    return path


def background_process(world):
    """A process for a background entry. The world ends it with the scenario."""
    process = subprocess.Popen(["sleep", "300"])
    with open(world.leftover_pids, "a") as handle:
        handle.write(f"{process.pid}\n")
    return process.pid


def entries(world):
    """The names of the chats that have a background row in the list."""
    listed = json.loads(world.home.run(["claude", "agents", "--json"]).stdout)
    return sorted(row["name"] for row in listed if row["kind"] == "background")


def removals(world):
    """The words after every `claude rm` so far."""
    return [line["args"] for line in world.events() if line["event"] == "rm"]


def ready(world, *names, kind="shutdown"):
    for name in names:
        world.answer(name, "ready", "--for", kind)


def test_a_shutdown_takes_the_dead_entry_of_each_chat_it_closed_out_of_the_list_and_no_other(world):
    with given("WEB, DOCS, API and HUB run in tmux, and each left a dead background entry from before"):
        for name in ("WEB", "DOCS", "API", "HUB"):
            world.start(name, "tmux")
            leave_entry(world, name)
    with and_("WEB's job folder holds only Claude Code's status files and an empty tmp, DOCS has none, "
              "and WEB left a second dead entry"):
        web_job = job_folder(world, "WEB")
        leave_entry(world, "WEB", file_name="background2", id=second_id("WEB"))
        transcript = write_transcript(world, "WEB", world.home.work, world.home.work)
    with and_("MAIL runs in tmux too, and its background entry has a process again"):
        world.start("MAIL", "tmux")
        process = background_process(world)
        leave_entry(world, "MAIL", pid=process, status="idle")
    with and_("LOBBY is not running and has only a dead entry"):
        leave_entry(world, "LOBBY")
    with when("HUB starts a shutdown, and the user exits busy API by hand while the run waits on it"):
        set_busy(world, "API")
        ready(world, "WEB", "DOCS", "API", "MAIL")
        begun = world.begin("--caller", SESSIONS["HUB"], "--wait", "0.5", verb="shutdown")
        wait_for(lambda: "API: waiting, busy" in run_log(begun), "the run to wait on API")
        world.type("API", "/exit")
        _started, report, results = world.finish(begun)
    with then("the entries of WEB, DOCS and HUB are gone, each removed by its own id with no other word"):
        assert entries(world) == ["API", "LOBBY", "MAIL"]
        assert removals(world) == [[entry_id("DOCS")], [entry_id("WEB")], [second_id("WEB")], [entry_id("HUB")]]
        assert results["WEB"] == results["DOCS"] == "stopped, not resumed; its tab was closed"
        assert results["HUB"] == "stopped last (the calling chat), not resumed; its tab was closed"
        assert not os.path.exists(web_job)
    with and_("API, which the user exited, keeps its entry"):
        assert results["API"].startswith("it exited by hand")
    with and_("MAIL's entry stays and its process still runs, and the report says why"):
        assert results["MAIL"] == ("stopped, not resumed; its tab was closed" + STAYED +
                                   "a process of this chat still runs")
        assert not has_ended(process)
    with when("the user runs WEB's command from the report in a new pane"):
        assert os.path.exists(transcript)
        command = next(line for line in report.splitlines() if line.startswith("- WEB: cd ")).split(": ", 1)[1]
        world.open_pane("WEB", "tmux")
        world.type("WEB", command)
    with then("WEB is back"):
        assert wait_for(lambda: world.record("WEB"), "WEB to run again")["session"] == SESSIONS["WEB"]


def test_an_entry_stays_with_its_files_when_the_removal_could_delete_work(world):
    worktrees = {name: os.path.join(world.home.work, ".claude", "worktrees", name.lower())
                 for name in ("DOCS", "API", "HUB")}
    with given("DOCS's entry is from a Claude worktree, API's shell moved into one, and HUB started in one and "
               "its shell moved out, and each chat's other folders are the work folder"):
        for name, folder in worktrees.items():
            os.makedirs(folder)
            write(os.path.join(folder, "draft.txt"), "not committed")
            started_in = folder if name == "HUB" else world.home.work
            world.start(name, "tmux", cwd=started_in)
            write_transcript(world, name, started_in, started_in)
            leave_entry(world, name, folder if name == "DOCS" else None)
        move_shell(world, "API", worktrees["API"])
        move_shell(world, "HUB", world.home.work)
    with and_("WEB's job folder holds its own state.json deep in tmp, LOBBY's state.json names a worktree, "
              "and MAIL's tmp can not be read"):
        for name in ("WEB", "LOBBY", "MAIL"):
            world.start(name, "tmux")
            leave_entry(world, name)
        web_job, mail_job = job_folder(world, "WEB"), job_folder(world, "MAIL")
        os.makedirs(os.path.join(web_job, "tmp", "fix"))
        work = write(os.path.join(web_job, "tmp", "fix", "state.json"), "not committed")
        lobby_job = job_folder(world, "LOBBY", state=json.dumps({"worktreePath": "/srv/acme/fix",
                                                                  "worktreeBranch": "worktree-fix"}))
        os.chmod(os.path.join(mail_job, "tmp"), 0)
    with when("all six answer ready and the shutdown runs"):
        names = ("DOCS", "API", "HUB", "WEB", "LOBBY", "MAIL")
        ready(world, *names)
        _started, report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
        os.chmod(os.path.join(mail_job, "tmp"), 0o755)
    with then("every file is still there"):
        kept = (work, lobby_job, mail_job, *(os.path.join(folder, "draft.txt") for folder in worktrees.values()))
        assert [path for path in kept if not os.path.exists(path)] == []
    with and_("every chat is closed, and nothing was removed"):
        assert removals(world) == [] and entries(world) == sorted(names)
        assert not any(world.row(name) or world.tab_open(name) for name in names)
    with and_("the report says for each chat why its entry stayed, and names a job folder that holds files"):
        closed = "stopped, not resumed; its tab was closed" + STAYED
        in_worktree = "it worked in a git worktree, which the removal could delete"
        assert results == {**{name: closed + in_worktree for name in ("DOCS", "API", "HUB", "LOBBY")},
                           "WEB": closed + f"its folder {web_job} still holds files",
                           "MAIL": closed + f"its folder {mail_job} could not be checked for files"}
        assert f"- WEB (interactive): {results['WEB']}" in report


def test_a_refused_removal_is_reported_and_the_shutdown_still_ends_well(world):
    with given("API is slow to exit, so the run sees its exit late"):
        world.home.env["HUB_RESTART_EXIT_WAIT"] = "3"
        world.status("API", "4.5", ".exit-lag")
    with and_("Claude Code refuses to remove DOCS's entry and names flags that force it"):
        refusal = f"kept {entry_id('DOCS')} \u2014 its worktree is still at /srv/acme/docs"
        world.status("DOCS", refusal + "\nTo delete it, add --force-remove-worktree 5678", ".rm-refuses")
    with and_("LOBBY's state.json is damaged, WEB's job folder is a link to another folder, "
              "MAIL's state.json is a pipe that never answers, and HUB's tmp holds only a link to a folder"):
        for name in ("API", "DOCS", "HUB", "LOBBY", "MAIL", "WEB"):
            world.start(name, "tmux")
            leave_entry(world, name)
        lobby_job = job_folder(world, "LOBBY", state="{")
        elsewhere = os.path.join(world.home.root, "elsewhere")
        os.makedirs(elsewhere)
        web_job = os.path.join(os.path.dirname(lobby_job), entry_id("WEB"))
        os.symlink(elsewhere, web_job)
        mail_job = job_folder(world, "MAIL")
        os.unlink(os.path.join(mail_job, "state.json"))
        os.mkfifo(os.path.join(mail_job, "state.json"))
        hub_job = job_folder(world, "HUB")
        os.symlink(elsewhere, os.path.join(hub_job, "tmp", "elsewhere"))
    with when("all six answer ready and the shutdown runs"):
        ready(world, "API", "DOCS", "HUB", "LOBBY", "MAIL", "WEB")
        _started, report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
    with then("API's entry is removed after its late exit"):
        assert results["API"] == "stopped (it exited late), not resumed; its tab was closed"
        assert entries(world) == ["DOCS", "HUB", "LOBBY", "MAIL", "WEB"]
    with and_("hub asked once per entry, with no flag that forces anything"):
        assert removals(world) == [[entry_id("DOCS")], [entry_id("API")]]
    with and_("the report gives each reason, and not the flags that force the removal"):
        closed = "stopped, not resumed; its tab was closed" + STAYED
        assert results["DOCS"] == closed + f'Claude Code did not remove it ("{refusal}")'
        assert results["LOBBY"] == closed + f"its folder {lobby_job} could not be checked for files"
        assert results["WEB"] == closed + f"its folder {web_job} could not be checked for files"
        assert results["MAIL"] == closed + f"its folder {mail_job} still holds files"
        assert results["HUB"] == closed + f"its folder {hub_job} still holds files"
        assert "--force-remove-worktree" not in report
        assert os.path.islink(web_job) and os.path.exists(lobby_job)


def test_each_removal_is_checked_against_a_fresh_list_before_and_after(world):
    with given("API left two dead entries, and the second one gets a process again while the first is removed"):
        process = background_process(world)
        for name in ("API", "DOCS", "MAIL", "WEB"):
            world.start(name, "tmux")
        leave_entry(world, "API")
        leave_entry(world, "API", file_name="background2", id=second_id("API"))
        world.status("API", f"{second_id('API')} {process}", ".rm-wakes")
    with and_("Claude Code says it removed DOCS's entry but still lists it"):
        leave_entry(world, "DOCS")
        world.status("DOCS", "", ".rm-keeps")
    with and_("the list gives MAIL's entry a name in place of an id, and `claude rm` takes names too"):
        leave_entry(world, "MAIL", id="MAIL")
    with and_("the list can not be read any more once WEB, the last chat, has exited"):
        leave_entry(world, "WEB")
        fails = os.path.join(world.chats, "listing-fails")
        world.status("WEB", f"{write(fails + '-soon', '')}\n{fails}", ".exit-move")
    with when("all four answer ready and the shutdown runs"):
        ready(world, "API", "DOCS", "MAIL", "WEB")
        _started, _report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
        os.unlink(fails)
    with then("only API's first entry and DOCS's entry were asked for, each once"):
        assert removals(world) == [[entry_id("API")], [entry_id("DOCS")]]
        assert entries(world) == ["API", "DOCS", "MAIL", "WEB"]
    with and_("API's process still runs, and the report says why its entry stayed"):
        assert not has_ended(process)
        closed = "stopped, not resumed; its tab was closed"
        assert results["API"] == closed + STAYED + "a process of this chat still runs"
    with and_("DOCS's entry is reported as not removed, and MAIL's as having no usable id"):
        assert results["DOCS"] == closed + STAYED + "Claude Code did not remove it"
        assert results["MAIL"] == closed + STAYED + "the list gives no usable id for it"
    with and_("the report says WEB's entry could not be checked"):
        assert results["WEB"] == closed + ("; hub could not check whether its entry is still in the chat list "
                                           "(the chat listing failed)")


# Runs restart.py with the user exiting the chat by hand just as the run's own typing fails with an error.
EXITED_BY_HAND = """
import sys
import time
sys.path.insert(0, sys.argv[1])
import restart


def type_exit(self, row):
    restart.terminal.type_into(row["location"], "/exit")
    while restart.runs(row["pid"]):
        time.sleep(0.1)
    raise OSError("the terminal app stopped answering")


restart.Run.type_exit = type_exit
sys.exit(restart.main(sys.argv[2:]))
"""


def test_a_chat_the_run_never_sent_the_stop_to_keeps_its_entry(world, tmp_path):
    with given("WEB answered ready for a shutdown and has a dead entry with nothing to lose"):
        world.start("WEB", "tmux")
        leave_entry(world, "WEB")
        ready(world, "WEB")
    with when("the user exits WEB by hand just as the run's typing fails"):
        started = time.time()
        driver = write(str(tmp_path / "exited_by_hand.py"), EXITED_BY_HAND)
        printed = world.home.run([sys.executable, "-I", driver, os.path.join(world.home.plugin, "parts", "restart"),
                                  "shutdown", "--wait", "0.1"]).stdout
        _started, _report, results = world.finish((started, printed.split("Report: ", 1)[1].split()[0]))
    with then("WEB's entry stays, since the run did not stop it"):
        assert results["WEB"] == "stopped, not resumed, and its tab was left open"
        assert removals(world) == [] and entries(world) == ["WEB"]


def test_a_restart_removes_no_entry(world):
    with given("WEB runs in tmux with a dead entry and nothing in its job folder that could be lost"):
        world.start("WEB", "tmux")
        leave_entry(world, "WEB")
        job = job_folder(world, "WEB")
    with when("WEB answers ready and a restart runs"):
        ready(world, "WEB", kind="restart")
        _started, _report, results = world.run_to_end("--wait", "0.1")
    with then("WEB is back, and its entry and job folder are as they were"):
        assert results["WEB"] == "back"
        assert removals(world) == [] and entries(world) == ["WEB"] and os.path.exists(job)


# SHED's saved options: a tool limit, and settings in JSON with a made-up key, which must never be printed.
SHED_OPTIONS = ["--disallowedTools", "Bash(git push:*)", "--settings", json.dumps({"env": {"KEY": "made-up"}})]
GARDEN_LIMIT = ["--disallowedTools", "WebFetch"]  # a tool limit other than SHED's


def kept_copy(world, name):
    """Where a shutdown keeps the options Claude Code saved for the chat, before `claude rm` deletes them."""
    return os.path.join(world.home.state, "restart", "kept-options", SESSIONS[name] + ".json")


def resume_from_lobby(world, name):
    """(the words the chat came back with after its session, what hub printed). Run as LOBBY would, from its pane.
    The chat is closed again after it."""
    env = dict(world.home.env, TMUX="hub-test", TMUX_PANE=world.panes["LOBBY"][1], HUB_CHATS_RESUME_WAIT="10")
    done = subprocess.run([sys.executable, os.path.join(world.home.plugin, "lib", "hub_switch.py"), "chats",
                           "resume", SESSIONS[name]], cwd=world.home.work, env=env, capture_output=True, text=True,
                          timeout=60)
    assert done.returncode == 0 and f"{name} is back. Send it the work" in done.stdout, done.stdout + done.stderr
    start = world.events()[-1]
    assert start["event"] == "resume" and start["args"][:2] == ["--resume", SESSIONS[name]], start
    os.kill(start["pid"], signal.SIGTERM)
    wait_for(lambda: has_ended(start["pid"]), f"{name} to close")
    return start["args"][2:], done.stdout


def test_a_chat_a_shutdown_took_out_of_the_list_comes_back_with_its_tool_limit(world):
    with given("LOBBY, SHED and GARDEN run in tmux, and SHED and GARDEN each left a dead background entry"):
        for name in ("LOBBY", "SHED", "GARDEN"):
            world.start(name, "tmux")
        for name in ("SHED", "GARDEN"):
            leave_entry(world, name)
            seed_transcript(world.home, SESSIONS[name], name)
    with and_("Claude Code saved a tool limit and settings with a key for SHED, and nothing for GARDEN"):
        shed_job = job_folder(world, "SHED", state=json.dumps({"respawnFlags": SHED_OPTIONS}))
    with and_("closed chats count for 20 days, and hub kept copies for WEB 21 days ago and for API 19 days ago"):
        world.home.step("set", "coordinator.resume_first.days", "20")
        os.makedirs(os.path.dirname(kept_copy(world, "WEB")))
        for name, days in (("WEB", 21), ("API", 19)):
            written = write(kept_copy(world, name), '{"respawnFlags": []}')
            os.utime(written, (time.time() - days * 86400, time.time() - days * 86400))
    with and_("hub kept a copy with a tool limit for GARDEN from an earlier shutdown"):
        write(kept_copy(world, "GARDEN"), json.dumps({"respawnFlags": GARDEN_LIMIT}))
    with when("SHED and GARDEN answer ready and LOBBY shuts them down"):
        ready(world, "SHED", "GARDEN")
        _started, _report, results = world.run_to_end("--only", "SHED,GARDEN", "--wait", "0.1", verb="shutdown")
    with then("both entries and SHED's job folder are gone"):
        assert results["SHED"] == results["GARDEN"] == "stopped, not resumed; its tab was closed"
        assert entries(world) == [] and not os.path.exists(shed_job)
    with and_("hub kept SHED's saved options word for word in a file only the user can read, and deleted "
              "GARDEN's older copy, since GARDEN's entry saved no options"):
        with open(kept_copy(world, "SHED")) as handle:
            assert json.load(handle) == {"respawnFlags": SHED_OPTIONS}
        assert os.stat(kept_copy(world, "SHED")).st_mode & 0o777 == 0o600
        assert not os.path.exists(kept_copy(world, "GARDEN"))
    with and_("the copy from 21 days ago is gone, and the one from 19 days ago stays"):
        assert not os.path.exists(kept_copy(world, "WEB")) and os.path.exists(kept_copy(world, "API"))
    with when("LOBBY brings SHED back"):
        words, printed = resume_from_lobby(world, "SHED")
    with then("SHED comes back with its tool limit and its settings, in the mode it last ran in"):
        assert words == ["-n", "SHED", *SHED_OPTIONS, "--permission-mode", "auto"]
    with and_("hub prints no key and says no option was lost, and the copy is deleted"):
        assert "made-up" not in printed and "tool limit" not in printed and " is back without" not in printed
        assert not os.path.exists(kept_copy(world, "SHED"))
    with when("LOBBY brings GARDEN back, of which hub has no copy now"):
        words, printed = resume_from_lobby(world, "GARDEN")
    with then("GARDEN comes back in its mode without the old limit, and hub says nothing about lost options, since "
              "it can not tell whether GARDEN had any"):
        assert words == ["-n", "GARDEN", "--permission-mode", "auto"]
        assert "tool limit" not in printed and " is back without" not in printed and "is gone" not in printed
        assert world.home.errors() == ""


def test_an_entry_stays_when_hub_can_not_keep_a_copy_of_its_saved_options(world):
    with given("SHED runs in tmux with a dead background entry, and Claude Code saved a tool limit for it"):
        world.start("SHED", "tmux")
        leave_entry(world, "SHED")
        shed_job = job_folder(world, "SHED", state=json.dumps({"respawnFlags": SHED_OPTIONS}))
    with and_("a file stands where hub keeps its copies, so no copy can be written"):
        os.makedirs(os.path.dirname(os.path.dirname(kept_copy(world, "SHED"))), exist_ok=True)
        write(os.path.dirname(kept_copy(world, "SHED")), "")
    with when("SHED answers ready and the shutdown runs"):
        ready(world, "SHED")
        _started, report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
    with then("hub never asked Claude Code to remove the entry, and the entry and SHED's saved options stay"):
        assert removals(world) == [] and entries(world) == ["SHED"]
        with open(os.path.join(shed_job, "state.json")) as handle:
            assert json.load(handle) == {"respawnFlags": SHED_OPTIONS}
    with and_("the report says why, and shows no key"):
        assert results["SHED"] == ("stopped, not resumed; its tab was closed" + STAYED +
                                   "hub could not keep a copy of its saved options, which the removal would delete")
        assert "made-up" not in report


SECOND_ENTRY = {"SHED": "000000c3", "GARDEN": "000000c2"}  # the ids of their second entries


def removals_of(world, name):
    """removals for the entries of one chat, in the order hub asked for them."""
    return [words for words in removals(world) if words[:1] in ([entry_id(name)], [SECOND_ENTRY[name]])]


def second_job(world, name, state):
    """The job folder of the chat's second entry, as job_folder makes the first one."""
    folder = os.path.join(world.home.root, ".claude", "jobs", SECOND_ENTRY[name])
    os.makedirs(os.path.join(folder, "tmp"))
    write(os.path.join(folder, "state.json"), state)
    return folder


def test_two_entries_of_one_chat_keep_the_one_tool_limit_they_saved_and_stay_when_their_limits_differ(world):
    with given("LOBBY, SHED and GARDEN run in tmux, and SHED and GARDEN each left two dead background entries"):
        for name in ("LOBBY", "SHED", "GARDEN"):
            world.start(name, "tmux")
        for name in ("SHED", "GARDEN"):
            leave_entry(world, name)
            leave_entry(world, name, file_name="background2", id=SECOND_ENTRY[name])
        seed_transcript(world.home, SESSIONS["SHED"], "SHED")
    with and_("SHED's first entry saved a tool limit and its second none, and GARDEN's two entries saved different "
              "tool limits"):
        shed_jobs = (job_folder(world, "SHED", state=json.dumps({"respawnFlags": SHED_OPTIONS})),
                     second_job(world, "SHED", '{"state": "blocked"}'))
        garden_jobs = (job_folder(world, "GARDEN", state=json.dumps({"respawnFlags": SHED_OPTIONS})),
                       second_job(world, "GARDEN", json.dumps({"respawnFlags": GARDEN_LIMIT})))
    with when("SHED and GARDEN answer ready and LOBBY shuts them down"):
        ready(world, "SHED", "GARDEN")
        _started, _report, results = world.run_to_end("--only", "SHED,GARDEN", "--wait", "0.1", verb="shutdown")
    with then("both of SHED's entries are gone, and hub kept SHED's tool limit, also after it removed the entry "
              "that saved it"):
        assert results["SHED"] == "stopped, not resumed; its tab was closed"
        assert removals_of(world, "SHED") == [[entry_id("SHED")], [SECOND_ENTRY["SHED"]]]
        assert not any(map(os.path.exists, shed_jobs))
        with open(kept_copy(world, "SHED")) as handle:
            assert json.load(handle) == {"respawnFlags": SHED_OPTIONS}
    with and_("both of GARDEN's entries and their limits stay, since one copy would lose one of them, and the report "
              "says why"):
        assert removals_of(world, "GARDEN") == [] and entries(world) == ["GARDEN", "GARDEN"]
        for job, limit in zip(garden_jobs, (SHED_OPTIONS, GARDEN_LIMIT)):
            with open(os.path.join(job, "state.json")) as handle:
                assert json.load(handle) == {"respawnFlags": limit}
        assert not os.path.exists(kept_copy(world, "GARDEN"))
        assert results["GARDEN"] == ("stopped, not resumed; its tab was closed" + STAYED +
                                     "its entries saved different options, and hub keeps one copy per chat")
    with when("LOBBY brings SHED back"):
        words, printed = resume_from_lobby(world, "SHED")
    with then("SHED comes back with its tool limit, and the copy is deleted"):
        assert words == ["-n", "SHED", *SHED_OPTIONS, "--permission-mode", "auto"]
        assert "made-up" not in printed and not os.path.exists(kept_copy(world, "SHED"))
        assert world.home.errors() == ""


def session_end(world, name):
    """Run hub's SessionEnd hook for the chat, as Claude Code runs it when the chat exits on /exit. The fake chat
    runs none, so hub would keep a record of the ended process and not see the chat as running when it wakes."""
    hook_input = {key: value for key, value in load_fixture("claude_code", "SessionStart.json").items()
                  if key != "source"}
    hook_input.update(hook_event_name="SessionEnd", reason="prompt_input_exit", session_id=SESSIONS[name],
                      cwd=world.home.work)
    world.home.send("claude_code", "SessionEnd", hook_input)


def test_no_entry_of_a_chat_is_removed_when_one_of_them_has_to_stay(world):
    with given("LOBBY and SHED run in tmux, and SHED left two dead background entries"):
        for name in ("LOBBY", "SHED"):
            world.start(name, "tmux")
        leave_entry(world, "SHED")
        leave_entry(world, "SHED", file_name="background2", id=SECOND_ENTRY["SHED"])
        seed_transcript(world.home, SESSIONS["SHED"], "SHED")
    with and_("SHED began in the background, so Claude Code knows its name when it wakes it"):
        os.makedirs(os.path.join(world.chats, "names"), exist_ok=True)
        write(os.path.join(world.chats, "names", SESSIONS["SHED"]), "SHED")
    with and_("SHED's first entry saved a tool limit, and the job folder of its second entry, which saved no "
              "options, holds a file"):
        shed_job = job_folder(world, "SHED", state=json.dumps({"respawnFlags": SHED_OPTIONS}))
        second = second_job(world, "SHED", '{"state": "blocked"}')
        write(os.path.join(second, "tmp", "seed-order.txt"), "not committed")
    with when("SHED answers ready and LOBBY shuts it down"):
        ready(world, "SHED")
        _started, report, results = world.run_to_end("--only", "SHED", "--wait", "0.1", verb="shutdown")
    with and_("Claude Code runs hub's SessionEnd hook for SHED, as it does when a chat exits"):
        session_end(world, "SHED")
    with then("hub asked Claude Code to remove neither entry, and the report says why"):
        assert removals(world) == [] and entries(world) == ["SHED", "SHED"]
        assert results["SHED"] == ("stopped, not resumed; its tab was closed" + STAYED +
                                   f"its folder {second} still holds files")
        assert "made-up" not in report
    with and_("SHED's tool limit is still saved with its first entry, and the file is still there"):
        with open(os.path.join(shed_job, "state.json")) as handle:
            assert json.load(handle) == {"respawnFlags": SHED_OPTIONS}
        assert os.path.exists(os.path.join(second, "tmp", "seed-order.txt"))
    with when("LOBBY brings SHED back"):
        words, printed = resume_from_lobby(world, "SHED")
    with then("SHED wakes as itself from its first entry, so Claude Code starts it with the tool limit it saved"):
        assert words == []
        with open(os.path.join(shed_job, "state.json")) as handle:
            assert json.load(handle) == {"respawnFlags": SHED_OPTIONS}
        assert "made-up" not in printed and " is back without" not in printed
        assert world.home.errors() == ""

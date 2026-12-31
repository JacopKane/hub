"""The restart part's model switch: --model, --effort and --autocompact on a restart.

A switch brings the chats a restart stops back on a new model, effort or
compaction size, in one round. It never touches a chat it does not stop, it
can set nothing but those three flags, and a bad value is refused before any
chat is stopped. --model keep resumes a chat with no --model, so a model
changed inside the chat with /model is not replaced by its launch model.
"""
import json
import os
import time

import pytest

from chats import SESSIONS
from steps import and_, given, then, when
from test_restart import World, run_log, set_busy, wait_for


@pytest.fixture
def world(home, tmp_path):
    made = World(home, tmp_path)
    yield made
    made.close()


def resumed_args(world, started):
    """{name: the args of its first resume since started}."""
    found = {}
    for line in world.events(started):
        if line["event"] == "resume":
            found.setdefault(line["name"], line["args"])
    return found


def resumed_session(world, started, session):
    """The args of the first resume of a session since started, whatever name it came back under."""
    return next(line["args"] for line in world.events(started) if line["event"] == "resume"
                and line.get("session") == session)


def flags_of(args, session, name=None):
    """The flags of a resume line, between the session (and -n name) and the -- before the prompt."""
    start = 4 if name else 2
    assert args[:start] == (["--resume", session, "-n", name] if name else ["--resume", session])
    return args[start:args.index("--")]


def idle_background(world, name):
    world.start(name, "background")
    world.status(name, "idle")
    wait_for(lambda: world.row(name).get("status") == "idle", f"{name}'s row to show a status")


def test_a_named_set_comes_back_on_the_new_model_effort_and_compaction_in_one_round(world):
    with given("WEB runs on claude-opus-4-8 at high effort, API on claude-opus-4-8 written with =, "
               "and LOBBY in the background with no flags"):
        world.start("WEB", "tmux", flags=("--model", "claude-opus-4-8", "--effort", "high", "--brief"))
        world.start("API", "iterm", flags=("--model=claude-opus-4-8", "--autocompact", "200000"))
        idle_background(world, "LOBBY")
        for name in ("WEB", "API", "LOBBY"):
            world.answer(name, "ready")
    with when("the plan is read with a switch to claude-opus-5-5, effort max and compaction 500k"):
        switch = ("--model", "claude-opus-5-5", "--effort", "max", "--autocompact", "500k")
        plan = {row["name"]: row for row in json.loads(world.restart("plan", *switch, "--json").stdout)}
    with then("each chat's planned flags carry the new values in place of the old ones, and keep the rest"):
        new = ["--model", "claude-opus-5-5", "--effort", "max", "--autocompact", "500k"]
        assert plan["WEB"]["flags"] == ["--brief", *new]
        assert plan["API"]["flags"] == new
        assert plan["LOBBY"]["flags"] == new
    with when("the restart runs with the same switch"):
        for name in ("WEB", "API", "LOBBY"):
            world.answer(name, "ready")
        begun = world.begin(*switch, "--wait", "0.1")
        started, report, results = world.finish(begun)
    with then("all three are back in one round, each on the new model, effort and compaction"):
        assert {name: results[name] for name in ("WEB", "API")} == {"WEB": "back", "API": "back"}
        assert results["LOBBY"].startswith("back as a copy with a new session id")
        resumed = resumed_args(world, started)
        assert flags_of(resumed["WEB"], SESSIONS["WEB"], "WEB") == ["--brief", *new]
        assert flags_of(resumed["API"], SESSIONS["API"], "API") == new
        assert flags_of(resumed["LOBBY"], SESSIONS["LOBBY"]) == new
    with and_("no resume line still carries an old model, effort or compaction"):
        every_word = " ".join(word for args in resumed.values() for word in args[:-1])  # the prompt is last
        assert "claude-opus-4-8" not in every_word and "high" not in every_word and "200000" not in every_word
    with and_("the log and the report say which switch was asked"):
        assert "switch asked: model claude-opus-5-5, effort max, autocompact 500k" in run_log(begun)
        assert "Switch asked: model claude-opus-5-5, effort max, autocompact 500k." in report


def test_a_switch_takes_the_model_ids_of_bedrock_and_vertex(world):
    with given("WEB runs in tmux"):
        world.start("WEB", "tmux", flags=("--model", "opus"))
    for model in ("us.anthropic.claude-opus-4-8-v1:0", "claude-opus-4-8@20260101",
                  "arn:aws:bedrock:us-east-1:000000000000:application-inference-profile/example[1m]"):
        with when(f"a restart to {model} is planned"):
            [row] = json.loads(world.restart("plan", "--json", "--model", model).stdout)
        with then("WEB would come back on it"):
            assert row["action"] == "restart" and row["flags"] == ["--model", model]


def test_a_bad_or_forbidden_value_is_refused_before_any_chat_is_touched(world):
    with given("WEB runs in tmux and answered ready"):
        world.start("WEB", "tmux")
        world.answer("WEB", "ready")
        pid = world.record("WEB")["pid"]
        answer = os.path.join(world.home.state, "restart", "answers", SESSIONS["WEB"] + ".json")
    with when("a run is tried with a flag outside the switch, a value that carries a second flag or a command, "
              "an effort level that does not exist, and a compaction size under the floor"):
        tries = [("run", "--permission-mode", "auto"), ("run", "--settings", "x.json"),
                 ("run", "--agent", "worker"), ("run", "--model", "opus --dangerously-skip-permissions"),
                 ("run", "--model", "-p"), ("run", "--model", "opus;touch x"), ("run", "--effort", "turbo"),
                 ("run", "--autocompact", "50"), ("run", "--autocompact", "100; rm -rf /"),
                 ("run", "--autocompact", "99k"), ("plan", "--shutdown", "--model", "fable"),
                 ("shutdown", "--model", "fable"), ("run", "--model=-p"), ("run", "--model=--settings=x")]
        refused = {" ".join(words): world.restart(*words, check=False) for words in tries}
    with then("every try is refused with a reason"):
        for words, done in refused.items():
            assert done.returncode != 0 and done.stderr.strip(), words
    with and_("a bad value names what the option takes"):
        assert "--model takes" in refused["run --model opus --dangerously-skip-permissions"].stderr
        assert "--model takes" in refused["run --model=-p"].stderr  # the = spelling gets past argparse
        assert "--model takes" in refused["run --model=--settings=x"].stderr
        assert "--effort takes" in refused["run --effort turbo"].stderr
        assert "--autocompact takes" in refused["run --autocompact 50"].stderr
        assert "A shutdown resumes no chat" in refused["plan --shutdown --model fable"].stderr
    with and_("WEB was never stopped or resumed, and its answer was not used up"):
        assert world.record("WEB")["pid"] == pid
        assert [line for line in world.events() if line["event"] in ("stop", "resume")] == []
        assert os.path.exists(answer)


def test_a_hand_changed_model_survives_with_model_keep_and_the_default_still_reapplies_the_launch_model(world):
    with given("WEB was launched on claude-opus-4-8 at high effort and later switched by hand with /model, "
               "and DOCS was launched with --model=claude-opus-4-8"):
        world.start("WEB", "tmux", flags=("--model", "claude-opus-4-8", "--effort", "high"))
        world.start("DOCS", "tmux", flags=("--model=claude-opus-4-8",))
    with when("a plain restart of DOCS runs, with no switch"):
        world.answer("DOCS", "ready")
        started, _report, results = world.run_to_end("--only", "DOCS", "--wait", "0.1")
    with then("DOCS comes back on its launch model, as before"):
        assert results["DOCS"] == "back"
        assert flags_of(resumed_args(world, started)["DOCS"], SESSIONS["DOCS"], "DOCS") == ["--model=claude-opus-4-8"]
    with when("the restart runs with --model keep"):
        wait_for(lambda: world.record("DOCS"), "DOCS's new record")
        for name in ("WEB", "DOCS"):
            world.answer(name, "ready")
        started, report, results = world.run_to_end("--model", "keep", "--wait", "0.1")
    with then("neither chat is resumed with a --model, so each stays on the model its session is on"):
        assert results == {"WEB": "back", "DOCS": "back"}
        resumed = resumed_args(world, started)
        assert flags_of(resumed["WEB"], SESSIONS["WEB"], "WEB") == ["--effort", "high"]
        assert flags_of(resumed["DOCS"], SESSIONS["DOCS"], "DOCS") == []
        assert "Switch asked: model keep." in report


def test_a_switch_reports_what_it_could_not_change_and_leaves_the_calling_chat_alone(world):
    with given("WEB runs in tmux, LOBBY in the background, API in a plain terminal, and HUB, the calling chat, "
               "in tmux"):
        world.start("WEB", "tmux")
        idle_background(world, "LOBBY")
        world.start("API", "plain")
        world.start("HUB", "tmux")
        pids = {name: world.record(name)["pid"] for name in ("API", "HUB")}
        for name in ("WEB", "LOBBY", "API"):
            world.answer(name, "ready")
    with when("HUB reads the plan for a switch to fable at ultracode effort"):
        switch = ("--model", "fable", "--effort", "ultracode")
        plan = {row["name"]: row for row in
                json.loads(world.restart("plan", *switch, "--caller", SESSIONS["HUB"], "--json").stdout)}
    with then("only WEB and LOBBY get the switch, and API and HUB keep the flags they were started with"):
        assert plan["WEB"]["flags"] == ["--model", "fable", "--effort", "ultracode"]
        assert plan["API"]["flags"] == plan["HUB"]["flags"] == ["--model", "opus", "--effort", "high"]
    with when("HUB runs the switch"):
        started, report, results = world.run_to_end(*switch, "--caller", SESSIONS["HUB"], "--wait", "0.1")
    with then("WEB and LOBBY come back on fable at ultracode"):
        assert results["WEB"] == "back" and results["LOBBY"].startswith("back as a copy with a new session id")
        resumed = resumed_args(world, started)
        assert flags_of(resumed["WEB"], SESSIONS["WEB"], "WEB") == ["--model", "fable", "--effort", "ultracode"]
        assert flags_of(resumed["LOBBY"], SESSIONS["LOBBY"]) == ["--model", "fable", "--effort", "ultracode"]
    with and_("API, which a restart can not type into, is named with its reason and never stopped"):
        assert "not an iTerm tab or tmux pane" in results["API"]
        assert world.record("API")["pid"] == pids["API"]
    with and_("HUB is left out of the switch, since no --only named it"):
        assert "left out of a model switch" in results["HUB"]
        assert world.record("HUB")["pid"] == pids["HUB"]
        assert not [line for line in world.events(started) if line.get("name") in ("API", "HUB")
                    and line["event"] in ("stop", "resume")]
    with and_("the report says what was asked, and that ultracode must be checked by hand"):
        assert "Switch asked: model fable, effort ultracode." in report
        assert "can not read back --effort ultracode" in report


def test_a_switch_reaches_a_calling_chat_named_by_only_with_auto_a_1m_model_and_its_tab_gone(world):
    with given("DOCS, WEB and HUB, the calling chat, run in tmux on opus at high effort, and WEB is busy"):
        for name in ("DOCS", "WEB", "HUB"):
            world.start(name, "tmux")
        set_busy(world, "WEB")
        for name in ("DOCS", "WEB"):
            world.answer(name, "ready")
        hub_pid = world.record("HUB")["pid"]
    with and_("the Claude Code upgrade will wait until the test lets it go"):
        hangs = os.path.join(world.chats, "update-hangs")
        open(hangs, "w").close()
    with when("HUB runs a switch to opus[1m] at max effort in auto mode with an upgrade, names itself with --only, "
              "and the run has stopped DOCS, left busy WEB for later, and upgrades"):
        # DOCS stays down while the upgrade hangs, so it can be resumed by hand first
        started = time.time()
        begun = world.begin("--only", "DOCS,WEB,HUB", "--model", "opus[1m]", "--effort", "max", "--auto",
                            "--upgrade", "--caller", SESSIONS["HUB"], "--wait", "0.5")
        wait_for(lambda: [line for line in world.events(started) if line["event"] == "upgrade"], "the upgrade")
        assert "WEB: waiting, busy" in run_log(begun)
    with and_("the user resumes DOCS by hand on its old flags, exits HUB by hand and closes HUB's tab"):
        world.type("DOCS", f"cd {world.home.work} && claude --resume {SESSIONS['DOCS']} -n DOCS")
        wait_for(lambda: "DOCS: back, resumed by hand" in run_log(begun), "the run to see DOCS back")
        os.unlink(hangs)
        world.type("HUB", "/exit")
        wait_for(lambda: not world.row("HUB"), "HUB to exit")
        world.close_tab("HUB")
        world.status("WEB", "idle")
        started, report, results = world.finish(begun)
    new = ["--permission-mode", "auto", "--model", "opus[1m]", "--effort", "max"]
    with then("WEB comes back on the switch, in auto mode, with the [1m] name as one word"):
        assert results["WEB"] == "back"
        assert flags_of(resumed_args(world, started)["WEB"], SESSIONS["WEB"], "WEB") == new
    with and_("HUB, named by --only, comes back in the background on the same switch, though its tab was gone"):
        assert results["HUB"].endswith("in the background because its tab was gone")
        assert flags_of(resumed_session(world, started, SESSIONS["HUB"]), SESSIONS["HUB"]) == new
        assert world.row("HUB")["pid"] != hub_pid
    with and_("DOCS, back by hand on its old flags, is named as having missed the switch"):
        assert results["DOCS"] == "back, resumed by hand, without the switch"

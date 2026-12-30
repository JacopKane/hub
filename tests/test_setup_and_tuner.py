"""Setup on the first run, the situation profile, and the tuner after it.

The setup agent's answers are recorded files (tests/fixtures/agent_answers),
because the cheap model costs money. `claude auth status` and `--version`
come from the replay. Everything else is the real engine in a temporary HOME.
"""
import json
import os
import re
import shlex
import sys
import time

import pytest

from conftest import FIXTURES, PLUGIN, load_fixture
from steps import and_, given, then, when

ANSWERS = os.path.join(FIXTURES, "agent_answers")
STARTING_SET = {"core", "learn", "tuner", "scout", "demo_gate", "status_band", "pr", "pr_gif", "remote_control", "coordinator", "mail",
                "setup_guard", "main_chat_file", "brew_update", "state_files", "away_guard", "builder", "chat_board",
                "chat_names", "context_budget", "critic", "humanize", "knowledge_only", "path_rules", "permission_relay",
                "planner", "researcher", "restart", "reviewer", "task_list", "tier_rule", "worker", "working_rules",
                "self_update", "key_store", "chat_colors", "computer_control", "sweep", "private_chat",
                "drive_wait", "own_repos", "notes_folder", "subhub"}
# Two parts that show in the agents folder and in the start text.
TIER_PARTS = ("builder", "tier_rule")


def work_laptop(home):
    """iTerm, a repo with a remote and CI, and two agents of the user's own."""
    home.env["TERM_PROGRAM"] = "iTerm.app"
    bare = os.path.join(home.root, "remote.git")
    home.git("init", "-q", "--bare", bare)
    home.git("remote", "add", "origin", bare)
    os.makedirs(os.path.join(home.work, ".github", "workflows"))
    with open(os.path.join(home.work, ".github", "workflows", "ci.yml"), "w") as handle:
        handle.write("on: push\n")
    agents = os.path.join(home.root, ".claude", "agents")
    os.makedirs(agents)
    for name in ("my-helper", "my-tester"):
        with open(os.path.join(agents, name + ".md"), "w") as handle:
            handle.write(f"---\nname: {name}\ndescription: mine\n---\nHelp.\n")


def session_start(home):
    data = load_fixture("claude_code", "SessionStart.json")
    data["cwd"] = home.work
    return home.send("claude_code", "SessionStart", data)


def context_of(result):
    """The start text a session start gives the chat."""
    return result.context


def running_parts(home):
    flags = home.show("--all")["flags"]
    return {flag for flag, record in flags.items() if "." not in flag and record["runs"]}


def profile(home):
    with open(os.path.join(home.config, "profile.json")) as handle:
        return json.load(handle)


def setup(home, *args):
    return home.step("setup", *args)


def replies(dialog, picks):
    """The user's picks as setup --reply takes them, keyed by the ids hub gave the agent's questions."""
    return json.dumps({question["id"]: picks[question["topic"]] for question in dialog["questions"]
                       if question["topic"] in picks})


def test_first_run_on_a_work_laptop_scans_asks_at_most_three_questions_and_turns_on_the_starting_set(home):
    with given("a fresh HOME with iTerm, a repo with a remote and CI, two agents of the user's own, a git user "
               "name and a recorded claude auth status"):
        work_laptop(home)
        home.install()
        assert not os.path.exists(home.user_file)
    with when("the first SessionStart runs"):
        started = time.monotonic()
        first = session_start(home)
        took = time.monotonic() - started
    with then("within a second its context holds the scan and the instruction to run hub setup first"):
        assert took < 1.0, took
        context = context_of(first)
        assert "hub setup" in context and "first" in context
        for fact in ("iterm", "claude.ai", "github-actions", "my-helper", "my-tester"):
            assert fact in context.lower(), fact
        assert "sam@example.com" not in context and "00000000-0000-4000-8000-0000000000aa" not in context
    with when("the recorded setup answer goes to hub setup --answer"):
        dialog = json.loads(setup(home, "--answer", os.path.join(ANSWERS, "work_laptop.json")).stdout)
    with then("the dialog holds the tuner's two questions, each with a skip, then hub's own Remote Control "
              "question with On first and no skip, each with an id that hub gave it"):
        assert [question["topic"] for question in dialog["questions"]] == ["gate_mode", "use", "remote_control"]
        *asked, remote = dialog["questions"]
        for question in asked:
            assert question["options"][-1]["label"] == "Skip"
        assert [option["label"] for option in remote["options"]] == ["On", "Off"]
        for question in dialog["questions"]:
            assert question["id"] != question["topic"]
    with when("the user answers warn and work"):
        summary = setup(home, "--reply", replies(dialog, {"gate_mode": "warn", "use": "work"})).stdout
    with then("profile.json holds this machine with use work"):
        found = profile(home)
        assert found["this_machine"] == "laptop"
        assert found["machines"]["laptop"]["use"] == "work"
        assert "sam@example.com" not in json.dumps(found)
    and_("the starting set runs, and nothing else is on")
    assert running_parts(home) == STARTING_SET
    and_("the summary says what is on and why, what works now, what starts next session and where the rest is")
    for part in STARTING_SET - {"core"}:
        assert part in summary, part
    for heading in ("Works now", "Starts next session", "Ask for any change in plain words"):
        assert heading in summary, heading
    and_("the settings file exists with its version, so the next session does not run setup again")
    assert home.settings()["version"] == 1
    assert "hub setup" not in context_of(session_start(home))


def builder_link(home):
    return os.path.join(home.root, ".claude", "agents", "hub-builder.md")


def tier_sentence(home):
    with open(os.path.join(home.plugin, "parts", "tier_rule", "text", "delegate_when.md")) as handle:
        return handle.read().strip()


def test_a_new_user_has_builder_and_the_tier_rule_from_the_start_and_can_turn_both_off(home):
    with given("a new user on a work laptop who skips every setup question"):
        work_laptop(home)
        home.install()
        session_start(home)
        dialog = json.loads(setup(home, "--answer", os.path.join(ANSWERS, "work_laptop.json")).stdout)
        summary = setup(home, "--reply", replies(dialog, {"gate_mode": "Skip", "use": "Skip"})).stdout
    with then("builder and the tier rule run by default, and the summary lists them"):
        flags = home.show("--all")["flags"]
        for part in TIER_PARTS:
            assert flags[part]["runs"] and flags[part]["by"] == "default", (part, flags[part])
            assert f"- {part}:" in summary, part
    and_("builder's agent file links to the shipped one, and the start text holds the tier table and its sentences")
    assert os.readlink(builder_link(home)) == os.path.join(home.plugin, "parts", "builder", "agent.md")
    start_text = home.show()["start_text"]
    assert "| builder, reviewer | opus | high |" in start_text and "| scout | haiku |" in start_text
    assert tier_sentence(home) in start_text
    with when("the user turns builder and the tier rule off, and a later apply runs"):
        for part in TIER_PARTS:
            home.step("off", part)
        home.step("apply")
    with then("both stay off, set by the user, and builder's agent file is gone"):
        flags = home.show("--all")["flags"]
        for part in TIER_PARTS:
            assert not flags[part]["runs"] and flags[part]["by"] == "user", (part, flags[part])
        assert not os.path.lexists(builder_link(home))
    and_("the start text has no tier table and no tier rule sentence")
    start_text = home.show()["start_text"]
    assert "| Judgement |" not in start_text and "| Mechanical |" not in start_text
    assert tier_sentence(home) not in start_text


def test_a_skipped_question_changes_nothing(home):
    with given("the same first run"):
        work_laptop(home)
        home.install()
        session_start(home)
        dialog = json.loads(setup(home, "--answer", os.path.join(ANSWERS, "work_laptop.json")).stdout)
    with when("the user skips both questions"):
        setup(home, "--reply", replies(dialog, {"gate_mode": "Skip", "use": "Skip"}))
    with then("the profile has no use for this machine and no flag changed"):
        assert "use" not in profile(home)["machines"]["laptop"]
        history = home.history() if os.path.exists(os.path.join(home.state, "history.jsonl")) else []
        assert not [line for line in history if line.get("by") == "setup"]
        assert home.settings()["flags"] == {}


def test_a_setup_option_that_would_lower_a_protection_says_that_setup_leaves_it(home):
    with given("a setup answer with one option that turns off the state files guard and the chat names"):
        home.install()
        session_start(home)
        path = os.path.join(home.root, "answer.json")
        home.write_json(path, {"questions": [{"id": "fewer", "text": "Fewer parts?", "options": [
            {"label": "Yes", "does": "Turns two parts off.", "flags": {"state_files": "off", "chat_names": "off"}}]}]})
    with when("hub makes the dialog, and the user picks that option"):
        dialog = json.loads(setup(home, "--answer", path).stdout)
        setup(home, "--reply", replies(dialog, {"fewer": "Yes"}))
    with then("the option said that setup does not change the guard, which stays on while the other part is off"):
        assert dialog["questions"][0]["options"][0]["does"] == (
            "Turns two parts off. Setup does not change state_files, because it never lowers a protection.")
        flags = home.show()["flags"]
        assert flags["state_files"]["runs"] and not flags["chat_names"]["runs"]


def test_compare_rules_turns_off_a_hub_instruction_the_user_already_has(home):
    with given("the user turned the tier rule on, and their CLAUDE.md holds a rule of it that hub also ships"):
        os.makedirs(os.path.join(home.root, ".claude"))
        with open(os.path.join(home.root, ".claude", "CLAUDE.md"), "w") as handle:
            handle.write("Check a cheaper agent's claims before you build on them.\n")
        home.switch_on("tier_rule")
        home.install()
    with when("the recorded setup answer names that instruction and an id hub does not have"):
        setup(home, "--answer", os.path.join(ANSWERS, "compare_rules.json"))
        summary = setup(home, "--reply", "{}").stdout
    with then("the instruction is off by setup and listed in the summary, and the unknown id is dropped"):
        entry = home.settings()["flags"]["tier_rule.check_claims"]
        assert entry == {"value": "off", "by": "setup"}
        assert "tier_rule.check_claims" in summary
        assert "nope.instruction" not in json.dumps(home.settings())


def say_in_a_chat(home, *args):
    """The step as a chat runs it for the user, inside a tool call, so hub stores the change as the model's."""
    home.env["AI_AGENT"] = "claude-code_2-1-319_agent"
    try:
        return home.step(*args)
    finally:
        del home.env["AI_AGENT"]


def test_setup_run_again_never_turns_on_a_part_the_user_turned_off_in_a_chat(home):
    off_by_chat = {"by": "model", "value": "off"}
    with given("the user turned the chat names off in a chat, and a later setup answer has options that turn them on"):
        home.install()
        say_in_a_chat(home, "off", "chat_names")
        path = os.path.join(home.root, "answer.json")
        home.write_json(path, {"questions": [{"id": "use", "text": "Work or home?", "options": [
            {"label": "Work", "does": "Sets work parts.",
             "flags": {"chat_names": "on", "critic": "on", "task_list": "off"}},
            {"label": "Home", "does": "Turns the chat names on.", "flags": {"chat_names": "on"}}]}]})
    with when("hub makes the dialog"):
        dialog = json.loads(setup(home, "--answer", path).stdout)
    with then("the option that only turns them on is gone, and the other one says that they stay off"):
        options = dialog["questions"][0]["options"]
        assert [option["label"] for option in options] == ["Work", "Skip"]
        assert options[0]["does"] == "Sets work parts. Setup leaves chat_names off, as you chose."
    with when("the user turns critic off in a chat while the dialog is open, and then picks Work"):
        say_in_a_chat(home, "off", "critic")
        summary = setup(home, "--reply", replies(dialog, {"use": "Work"})).stdout
    with then("both parts stay off as the chat stored them, and the rest of the option applies"):
        stored = home.settings()["flags"]
        assert stored["chat_names"] == off_by_chat and stored["critic"] == off_by_chat
        assert stored["task_list"] == {"by": "setup", "value": "off"}
        assert "- chat_names" not in summary and "- critic" not in summary
    with when("setup turns critic off itself"):
        home.set_by("setup", "critic", "off")
    with then("the off is still the one from the chat, so no later setup can turn critic on"):
        assert home.settings()["flags"]["critic"] == off_by_chat


def test_setup_and_the_tuner_do_not_repeat_a_change_the_user_took_back_in_a_chat(home):
    claims, texts = "tier_rule.check_claims", "pr.instructions.texts_first"
    recorded = os.path.join(ANSWERS, "compare_rules.json")
    with given("setup turned an instruction off, because the user's own rules say it already"):
        on_day(home, 1)
        home.install()
        setup(home, "--answer", recorded)
        setup(home, "--reply", "{}")
        assert home.settings()["flags"][claims] == {"value": "off", "by": "setup"}
    with when("the user turns it on in a chat, and setup runs again with the same answer"):
        say_in_a_chat(home, "on", claims)
        setup(home, "--answer", recorded)
        summary = setup(home, "--reply", "{}").stdout
    with then("it stays on, setup lists no change to it, and no value is stored, so it follows a later default"):
        assert home.show("--all")["flags"][claims]["runs"] and claims not in summary
        assert claims not in home.settings()["flags"]
    with when("the tuner turns another instruction off, and the user takes that back in a chat with undo"):
        seed_signals(home, texts)
        session_start(home)
        path = os.path.join(home.root, "tuner-answer.json")
        home.write_json(path, {"pick": [texts]})
        home.step("tuner", "decide", "--answer", path)
        assert home.settings()["flags"][texts] == {"value": "off", "by": "tuner"}
        say_in_a_chat(home, "undo")
    with and_("a session starts two days later with new signals for it"):
        on_day(home, 3)
        seed_signals(home, texts)
        context = context_of(session_start(home))
    with then("the tuner does not propose it again, and the instruction still runs"):
        assert pending(home) == [] and "tuner decide" not in context
        assert home.show("--all")["flags"][texts]["runs"]


def test_an_instruction_the_user_turns_on_in_a_chat_while_setup_or_the_tuner_waits_for_an_answer_stays_on(home):
    claims, texts = "tier_rule.check_claims", "pr.instructions.texts_first"
    with given("setup has an answer that turns an instruction off, waits for the user's reply, and never changed that "
               "instruction before"):
        on_day(home, 1)
        home.install()
        setup(home, "--answer", os.path.join(ANSWERS, "compare_rules.json"))
        assert home.state_file("setup/pending.json")["instructions_off"] == [claims]
    with when("the user turns the instruction on in a chat, and then answers setup"):
        say_in_a_chat(home, "on", claims)
        summary = setup(home, "--reply", "{}").stdout
    with then("it still runs, and setup lists no change to it"):
        assert home.show("--all")["flags"][claims]["runs"] and claims not in summary
        assert not [line for line in home.history() if line.get("by") == "setup" and line["flag"] == claims]
    with when("the tuner proposes to turn another instruction off, and the user turns it on in a chat before the pick"):
        seed_signals(home, texts)
        session_start(home)
        assert [candidate["flag"] for candidate in pending(home)] == [texts]
        say_in_a_chat(home, "on", texts)
        path = os.path.join(home.root, "tuner-answer.json")
        home.write_json(path, {"pick": [texts]})
        home.step("tuner", "decide", "--answer", path)
    with then("it still runs, and the tuner changed nothing"):
        assert home.show("--all")["flags"][texts]["runs"] and pending(home) == []
        assert not [line for line in home.history() if line.get("by") == "tuner"]


def test_a_profile_fact_the_user_types_is_pinned_so_a_scan_leaves_it_and_a_tool_call_can_change_it(home):
    with given("a set-up machine"):
        work_laptop(home)
        home.install()
        dialog = json.loads(setup(home, "--answer", os.path.join(ANSWERS, "work_laptop.json")).stdout)
        setup(home, "--reply", replies(dialog, {"use": "work"}))
    with when("the user sets this machine's use to home in their own terminal"):
        said = home.step("profile", "set", "machines.laptop.use", "home").stdout
    with then("the fact is home and pinned, and the line says so"):
        assert profile(home)["machines"]["laptop"]["use"] == "home"
        assert "machines.laptop.use" in profile(home)["pins"]
        assert "pinned" in said
    with when("a scan runs"):
        home.step("profile", "scan")
    with then("the fact stays home"):
        assert profile(home)["machines"]["laptop"]["use"] == "home"
    with when("a command the model runs sets it back to work"):
        home.env["AI_AGENT"] = "claude-code_2-1-319_agent"
        home.step("profile", "set", "machines.laptop.use", "work")
    with then("the fact is work, still pinned"):
        assert profile(home)["machines"]["laptop"]["use"] == "work"
        assert "machines.laptop.use" in profile(home)["pins"]


# The tuner

SIGNAL_KEYS = {"flag", "event", "signal", "time"}


def on_day(home, day, hour=10, minute=0):
    home.env["HUB_TEST_NOW"] = f"2026-11-{day:02d}T{hour:02d}:{minute:02d}:00Z"


def set_up(home):
    """A machine where setup ran and changed nothing."""
    home.install()
    setup(home, "--answer", os.path.join(ANSWERS, "nothing.json"))
    setup(home, "--reply", "{}")


def dash_check_on_by_setup(home):
    """The dash check, off for a new user, turned on by setup. That is no pin, so the tuner may offer it."""
    home.set_by("setup", "demo_gate.dashes", "on")


def seed_signals(home, flag, warned=10, went_ahead=9):
    """Made-up lines in the signal log, in the shape a guard writes them."""
    with open(os.path.join(home.state, "signals.jsonl"), "a") as handle:
        for name, count in (("warned", warned), ("went_ahead", went_ahead)):
            for _ in range(count):
                handle.write(json.dumps({"flag": flag, "event": "PreToolUse", "signal": name,
                                         "time": home.env["HUB_TEST_NOW"]}) + "\n")


def pending(home):
    path = os.path.join(home.state, "tuner", "pending.json")
    return json.load(open(path))["candidates"] if os.path.exists(path) else []


def decide(home, answer):
    return home.step("tuner", "decide", "--answer", os.path.join(ANSWERS, answer))


def test_on_day_9_the_tuner_turns_off_the_dash_warning_with_one_line_and_an_undo_and_never_touches_a_pinned_flag(home):
    with given("a set-up machine on a fixed clock, where setup turned the dash check on, which is no pin, and the "
               "user pinned private_paths on"):
        on_day(home, 1)
        set_up(home)
        dash_check_on_by_setup(home)
        home.step("pin", "demo_gate.private_paths")
    with when("over nine days the dash check warns ten times, and nine times Claude goes ahead unchanged"):
        for number in range(10):
            on_day(home, 1 + number * 9 // 10)
            seed_signals(home, "demo_gate.dashes", warned=1, went_ahead=1 if number < 9 else 0)
    and_("the log also holds as many went-past lines for private_paths, which the user pinned")
    seed_signals(home, "demo_gate.private_paths")
    with then("the log holds ten warned and nine went_ahead lines for the dash check"):
        dashes = [line["signal"] for line in home.signals() if line["flag"] == "demo_gate.dashes"]
        assert dashes.count("warned") == 10 and dashes.count("went_ahead") == 9
    with when("the next day's first session starts"):
        on_day(home, 10)
        context = context_of(session_start(home))
    with then("the chat gets the one candidate and the command that decides it"):
        assert pending(home) == [{"flag": "demo_gate.dashes", "value": "off",
                                  "reason": "you went past it 9 times"}]
        assert "tuner decide" in context and "demo_gate.dashes" in context
        assert "private_paths" not in context
    with when("the recorded model answer picks the candidate, the pinned flag and scout"):
        decide(home, "tuner_picks_more.json")
    with then("only the dash check is off, stored as the tuner's, and the reason is in the history"):
        flags = home.settings()["flags"]
        assert flags["demo_gate.dashes"] == {"by": "tuner", "value": "off"}
        assert not home.show("--all")["flags"]["demo_gate.dashes"]["runs"]
        assert flags["demo_gate.private_paths"] == {"value": "on", "by": "user"}
        assert "scout" not in flags and home.show()["flags"]["scout"]["runs"]
        line = [line for line in home.history() if line.get("by") == "tuner"]
        assert len(line) == 1 and line[0]["reason"] == "you went past it 9 times"
        assert (line[0]["flag"], line[0]["old"], line[0]["new"]) == ("demo_gate.dashes", "on", "off")
    and_("the band holds one line for it, with the reason and an undo")
    strip = json.loads(home.step("screen", "--json").stdout)["strip"]
    tuned = [entry for entry in strip if entry["id"] == line[0]["id"]]
    assert len(tuned) == 1 and tuned[0]["reason"] == "you went past it 9 times"
    assert tuned[0]["buttons"] == [{"label": "Undo", "args": ["undo", line[0]["id"]]}]
    with when("the user takes the undo"):
        home.step("undo", line[0]["id"])
    with then("the dash check is back on, pinned"):
        assert home.settings()["flags"]["demo_gate.dashes"] == {"value": "on", "by": "user"}
    and_("every line of the signal log holds only the allowed keys")
    for signal in home.signals():
        assert set(signal) == SIGNAL_KEYS


def test_the_tuner_runs_at_most_once_a_day_and_only_with_new_signals(home):
    with given("a set-up machine on a fixed clock, where setup turned the dash check on, with signals that pick it"):
        on_day(home, 1, hour=9)
        set_up(home)
        dash_check_on_by_setup(home)
        seed_signals(home, "demo_gate.dashes")
    with when("two sessions start on one day, with a new signal between them"):
        first = context_of(session_start(home))
        seed_signals(home, "demo_gate.dashes", warned=1, went_ahead=1)
        on_day(home, 1, hour=20)
        second = context_of(session_start(home))
    with then("the tuner ran once"):
        assert "tuner decide" in first
        assert "tuner decide" not in second
    with when("a session starts the next day"):
        on_day(home, 2, hour=10)
        next_day = context_of(session_start(home))
    with then("it runs again, for the signal that came after the first run"):
        assert "tuner decide" in next_day
    with when("a session starts the day after, with no new signal since the last run"):
        on_day(home, 3, hour=11)
        quiet = context_of(session_start(home))
    with then("it does not run"):
        assert "tuner decide" not in quiet
    with when("a new signal comes, and a session starts"):
        seed_signals(home, "demo_gate.dashes", warned=1, went_ahead=0)
        on_day(home, 3, hour=12)
    with then("it runs"):
        assert "tuner decide" in context_of(session_start(home))


def test_the_tuner_never_picks_a_flag_a_project_file_sets(home):
    with given("the project file sets the dash check on, and the signals would pick it"):
        on_day(home, 1)
        set_up(home)
        home.step("on", "demo_gate.dashes", "--project")
        project = os.path.join(home.work, ".hub", "hub.json")
        before = open(project).read()
        seed_signals(home, "demo_gate.dashes")
    with when("the tuner runs at a session start"):
        context = context_of(session_start(home))
    with then("dashes was not a candidate, and the project file is unchanged"):
        assert pending(home) == [] and "tuner decide" not in context
        assert open(project).read() == before
        assert not os.path.exists(os.path.join(home.work, ".hub", "hub.local.json"))


def test_the_tuners_line_shows_once_as_a_system_message(home):
    with given("a tuner change to the dash check, which setup turned on, on a machine where the status band is off"):
        on_day(home, 1)
        set_up(home)
        dash_check_on_by_setup(home)
        home.step("off", "status_band")
        seed_signals(home, "demo_gate.dashes")
        session_start(home)
        decide(home, "tuner_picks_more.json")
        change = [line for line in home.history() if line.get("by") == "tuner"][0]
    with when("the next session starts"):
        on_day(home, 1, hour=11)
        claude = session_start(home)
    with then("Claude Code shows one line with the undo"):
        line = claude.output["systemMessage"]
        assert "demo_gate.dashes" in line and f'Say "undo {change["id"]}"' in line
        assert "\n" not in line
    with and_("the start text holds no second copy of the line"):
        assert line not in context_of(claude)
    with when("one more session starts"):
        again = session_start(home)
    with then("the line does not show again"):
        assert "systemMessage" not in again.output


def test_a_damaged_line_or_a_failing_step_costs_no_tuner_notice(home):
    with given("a tuner change whose line waits for the next chat, on a machine where the status band is off"):
        on_day(home, 1)
        set_up(home)
        dash_check_on_by_setup(home)
        home.step("off", "status_band")
        seed_signals(home, "demo_gate.dashes")
        session_start(home)
        decide(home, "tuner_picks_more.json")
        change = [line for line in home.history() if line.get("by") == "tuner"][0]
        undo = f'Say "undo {change["id"]}"'
    with and_("the signal log holds one line that was cut off and four that are no signal, then made-up warnings for "
              "scout, which the tuner may change"):
        with open(os.path.join(home.state, "signals.jsonl"), "a") as handle:
            handle.write('{"flag": "demo_ga\n[]\n"text"\n{"flag": "scout", "signal": "warned"}\n{"flag": [], "time": 3}\n')
        seed_signals(home, "scout")
    with when("a chat starts while the look at the waiting lines fails"):
        tuner = os.path.join(home.plugin, "lib", "hub", "tuner.py")
        working = open(tuner).read()
        failing = working.replace("def not_on_the_band(notices):\n",
                                  "def not_on_the_band(notices):\n    raise RuntimeError('planted failure')\n")
        assert failing != working
        with open(tuner, "w") as handle:
            handle.write(failing)
        data = dict(load_fixture("claude_code", "SessionStart.json"), cwd=home.work)
        failed = home.send("claude_code", "SessionStart", data, errors_expected=True)
    with then("the line can not show yet, and errors.log names the tuner part"):
        assert undo not in json.dumps(failed.output)
        assert "dispatch tuner\n" in home.errors()
    with when("the look works again, and the next day's chat starts"):
        with open(tuner, "w") as handle:
            handle.write(working)
        os.unlink(os.path.join(home.state, "errors.log"))
        on_day(home, 3)
        started = session_start(home)
    with then("the line shows, and the rules read past the damaged lines and find the next change, with no error"):
        assert undo in started.output["systemMessage"]
        assert [candidate["flag"] for candidate in pending(home)] == ["scout"]


def test_a_notice_that_always_fails_and_damaged_tuner_files_stop_no_other_notice_and_no_later_change(home):
    notices = os.path.join(home.state, "tuner", "notices.json")
    with given("a tuner change whose line waits for the next chat, on a machine where the status band is off"):
        on_day(home, 1)
        set_up(home)
        dash_check_on_by_setup(home)
        home.step("off", "status_band")
        seed_signals(home, "demo_gate.dashes")
        session_start(home)
        decide(home, "tuner_picks_more.json")
        change = [line for line in home.history() if line.get("by") == "tuner"][0]
    with and_("an older line before it, whose change lost its value in the history"):
        with open(os.path.join(home.state, "history.jsonl"), "a") as handle:
            handle.write(json.dumps({"id": "lost", "flag": "demo_gate.dashes", "scope": "user"}) + "\n")
        waiting = json.load(open(notices))
        waiting["claude_code"].insert(0, {"id": "lost", "text": "an older change"})
        home.write_json(notices, waiting)
    with when("a chat starts"):
        started = session_start(home)
    with then("the tuner's line shows, and nothing waits any more"):
        assert f'Say "undo {change["id"]}"' in started.output["systemMessage"]
        assert "claude_code" not in json.load(open(notices)) and home.errors() == ""
    for content in ("[1", "[]", '{"claude_code": 3, "candidates": [4], "time": 5, "signals": "many"}'):
        with when(f"the tuner's own files hold {content}, and the next chat starts"):
            for name in ("notices.json", "pending.json", "last-run.json"):
                with open(os.path.join(home.state, "tuner", name), "w") as handle:
                    handle.write(content)
            seed_signals(home, "scout")
            session_start(home)
        with then("the rules find the next change, with no error"):
            assert [candidate["flag"] for candidate in pending(home)] == ["scout"]
            assert home.errors() == ""


def test_a_history_hub_can_not_read_for_a_while_costs_no_notice_and_one_broken_notice_is_dropped_after_five_tries(home):
    notices = os.path.join(home.state, "tuner", "notices.json")
    history = os.path.join(home.state, "history.jsonl")

    def start_with_errors():
        data = dict(load_fixture("claude_code", "SessionStart.json"), cwd=home.work)
        return json.dumps(home.send("claude_code", "SessionStart", data, errors_expected=True).output)

    def waiting_ids():
        return [notice["id"] for notice in json.load(open(notices)).get("claude_code", [])]

    with given("a tuner change whose line waits for the next chat"):
        change = tuner_change(home)
        undo = f'Say "undo {change["id"]}"'
    with when("hub can not read its history, since a folder has that name, at six chat starts in a row"):
        os.rename(history, history + ".away")
        os.mkdir(history)
        shown = [undo in start_with_errors() for _ in range(6)]
    with then("no chat shows the line, and it still waits"):
        assert not any(shown) and waiting_ids() == [change["id"]]
    with when("the history is back, with a damaged line that undoes a list, and the next chat starts"):
        os.rmdir(history)
        os.rename(history + ".away", history)
        with open(history, "a") as handle:
            handle.write(json.dumps({**change, "id": "damaged", "undoes": [change["id"]]}) + "\n")
        os.unlink(os.path.join(home.state, "errors.log"))
        back = json.dumps(session_start(home).output)
    with then("the line shows once, with no error"):
        assert change["id"] in back and "claude_code" not in json.load(open(notices)) and home.errors() == ""
    for kind in ("OSError", "ValueError"):
        with given(f"one notice whose change sits in a repo with hub settings that raise {kind}, and a whole one"):
            repo = os.path.join(home.root, f"repo-{kind}")
            settings = os.path.join(repo, ".hub", "hub.json")
            os.makedirs(os.path.join(repo, ".git"))
            os.makedirs(settings if kind == "OSError" else os.path.dirname(settings))
            if kind == "ValueError":
                with open(settings, "w") as handle:
                    handle.write("{broken")
            whole = {**change, "id": f"whole-{kind}"}
            with open(history, "a") as handle:
                for line in (whole, {**change, "id": "broken", "scope": "project", "repo": repo}):
                    handle.write(json.dumps(line) + "\n")
            home.write_json(notices, {"claude_code": [{"id": "broken", "text": "a broken change"},
                                                      {"id": whole["id"], "text": f"the whole change for {kind}"}]})
        with when("the first chat starts"):
            first = start_with_errors()
        with then("the whole notice shows, and only the broken one waits"):
            assert f"the whole change for {kind}" in first and "a broken change" not in first
            assert waiting_ids() == ["broken"]
        with when("four more chats start"):
            still_waiting = []
            for _ in range(4):
                assert "a broken change" not in start_with_errors()
                still_waiting.append(waiting_ids())
        with then("the broken notice waits for three of them and is dropped at the fifth try"):
            assert still_waiting == [["broken"]] * 3 + [[]]


def test_a_band_record_hub_can_not_use_stops_no_tuner_stays_as_it_is_and_the_doctor_names_it(home):
    band = os.path.join(home.state, "tuner", "band.json")
    with given("a tuner change whose line waits for the next chat, and made-up warnings for scout"):
        undo = f'Say "undo {tuner_change(home)["id"]}"'
        seed_signals(home, "scout")
    with and_("the record of what the band showed does not parse"):
        with open(band, "w") as handle:
            handle.write("{broken")
    with when("the next day's chat starts"):
        on_day(home, 3)
        context = context_of(session_start(home))
    with then("the chat gets the line, and the rules run and find the next change, with no error"):
        assert undo in context
        assert [candidate["flag"] for candidate in pending(home)] == ["scout"]
    with and_("the next chat does not get the line again"):
        assert undo not in context_of(session_start(home))
    with when("the user turns scout off, which the band shows for a while"):
        home.step("off", "scout")
    for broken in ("{broken", "[]"):
        with when(f"the record holds {broken}, and the mod reads the screen for the band"):
            with open(band, "w") as handle:
                handle.write(broken)
            model = band_read(home)
        with then("the band gets its lines, the record is as it was, and the doctor names it"):
            assert model["strip"]
            assert open(band).read() == broken
            assert f"hub could not read {band}" in home.step("doctor", check=False).stdout
    with when("the user deletes the record"):
        os.unlink(band)
    with then("the doctor does not name it any more"):
        assert band not in home.step("doctor", check=False).stdout


def test_where_no_engine_line_shows_the_tuners_change_the_start_text_holds_it_once(home):
    with given("a tuner change to the dash check, which setup turned on, on a machine where the status band is on"):
        on_day(home, 1)
        set_up(home)
        dash_check_on_by_setup(home)
        seed_signals(home, "demo_gate.dashes")
        session_start(home)
        decide(home, "tuner_picks_more.json")
        change = [line for line in home.history() if line.get("by") == "tuner"][0]
    with when("the next session starts"):
        on_day(home, 1, hour=11)
        claude = session_start(home)
    with then("Claude Code shows no system message, and the start text holds the line with its undo"):
        assert "systemMessage" not in claude.output
        context = context_of(claude)
        assert "demo_gate.dashes" in context and f'Say "undo {change["id"]}"' in context
        assert "first reply" in context
    with when("one more session starts"):
        again = context_of(session_start(home))
    with then("the start text does not hold the line again"):
        assert f'Say "undo {change["id"]}"' not in again


def band_read(home):
    """What the mod reads for the band: the screen model, marked as the band's read."""
    return json.loads(home.step("screen", "--json", "--band").stdout)


def band_line(model):
    """The one strip line the band draws from a screen model, as register.tsx picks it, or None."""
    flags = model["band"]
    if not flags["runs"]:
        return None
    lines = [line for line in model["strip"] if line["buttons"]]
    notices = [line for line in lines if line["kind"] in ("change", "update")] if flags["notices"] else []
    offers = [line for line in lines if line["kind"] == "offer"] if flags["offers"] else []
    found = notices or offers
    return found[0] if found else None


def tuner_change(home):
    """A set-up machine on day 1 where the tuner turned off the dash check setup turned on. Returns the history line."""
    on_day(home, 1)
    set_up(home)
    dash_check_on_by_setup(home)
    seed_signals(home, "demo_gate.dashes")
    session_start(home)
    decide(home, "tuner_picks_more.json")
    return [line for line in home.history() if line.get("by") == "tuner"][0]


def test_when_the_band_showed_the_tuners_change_the_next_start_text_does_not_repeat_it(home):
    with given("a tuner change, and the band on in Claude Code with its mod running"):
        change = tuner_change(home)
    with when("the mod reads the screen for the band before the next session starts"):
        shown = band_line(band_read(home))
    with then("the band shows the change with its undo"):
        assert shown is not None and shown["id"] == change["id"]
    with when("the next session starts in Claude Code"):
        on_day(home, 1, hour=11)
        claude = session_start(home)
    with then("the start text does not hold the line a second time"):
        assert f'Say "undo {change["id"]}"' not in context_of(claude)
        assert "systemMessage" not in claude.output


def test_when_the_start_text_told_the_tuners_change_the_band_does_not_show_it_again(home):
    with given("a tuner change, and the band on in Claude Code"):
        change = tuner_change(home)
    with when("the next session starts 3 minutes later, inside the band's 5 minutes, before the mod reads the screen"):
        on_day(home, 1, minute=3)
        context = context_of(session_start(home))
    with then("the start text holds the line with its undo"):
        assert f'Say "undo {change["id"]}"' in context
    with when("the mod then reads the screen for the band"):
        model = band_read(home)
    with then("the band does not show that line again"):
        shown = band_line(model)
        assert shown is None or shown["id"] != change["id"]
    with and_("hub show still lists the change with its undo"):
        strip = json.loads(home.step("screen", "--json").stdout)["strip"]
        listed = [line for line in strip if line["id"] == change["id"]]
        assert listed and listed[0]["buttons"] == [{"label": "Undo", "args": ["undo", change["id"]]}]


def test_a_screen_read_without_the_band_mark_hides_no_notice(home):
    with given("a tuner change, and the band on in Claude Code"):
        change = tuner_change(home)
    with when("something other than the band reads the screen, and the next session starts"):
        home.step("screen", "--json")
        on_day(home, 1, hour=11)
        context = context_of(session_start(home))
    with then("the start text still holds the line"):
        assert f'Say "undo {change["id"]}"' in context


# The side call

def tuner_ask(home):
    return json.loads(home.step("tuner", "ask").stdout)


def screen_tuner(home):
    return json.loads(home.step("screen", "--json").stdout)["tuner"]


def test_where_the_mod_runs_the_candidates_go_to_its_side_call_and_the_chat_stays_clean(home):
    with given("a set-up machine on a fixed clock where setup turned the dash check on and the mod asked the tuner "
               "once, with nothing waiting"):
        on_day(home, 1)
        set_up(home)
        dash_check_on_by_setup(home)
        assert tuner_ask(home)["candidates"] == []
        seed_signals(home, "demo_gate.dashes")
    with when("the next day's first session starts"):
        on_day(home, 2)
        context = context_of(session_start(home))
    with then("the chat gets no tuner list, and the screen tells the mod that one candidate waits"):
        assert "tuner decide" not in context
        waiting = screen_tuner(home)
        assert waiting["pending"] == 1 and waiting["side_call"] and waiting["since"]
    with when("the mod asks for the request"):
        request = tuner_ask(home)
    with then("it names tuner.tune.model, the tuner's instructions and the candidate"):
        assert request["model"] == "haiku"
        assert '{"pick"' in request["system"] and "one line with an undo" in request["system"]
        assert "- demo_gate.dashes off: you went past it 9 times" in request["prompt"]
    with when("the model's answer goes to hub tuner decide on stdin"):
        decided = home.run([sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"), "tuner", "decide",
                            "--answer", "-"], stdin='{"pick": ["demo_gate.dashes"]}')
    with then("the dash check is off, stored as the tuner's, and nothing waits"):
        assert "demo_gate.dashes" in decided.stdout
        assert home.settings()["flags"]["demo_gate.dashes"] == {"by": "tuner", "value": "off"}
        assert not home.show("--all")["flags"]["demo_gate.dashes"]["runs"]
        last = home.history()[-1]
        assert (last["flag"], last["by"], last["old"], last["new"]) == ("demo_gate.dashes", "tuner", "on", "off")
        assert screen_tuner(home)["pending"] == 0
    with when("the mod has not asked for two weeks, and new signals come"):
        on_day(home, 17)
        home.set_by("setup", "demo_gate.dashes", "on")
        seed_signals(home, "demo_gate.dashes")
        late = context_of(session_start(home))
    with then("the chat gets the list again, since the mod may not run"):
        assert "tuner decide" in late
    with when("the mod asks again, then the user switches the side call off, and new signals come next day"):
        tuner_ask(home)
        home.step("off", "tuner.tune.side_call")
        on_day(home, 18)
        seed_signals(home, "demo_gate.dashes", warned=10, went_ahead=10)
        off = context_of(session_start(home))
    with then("the chat gets the list, and the screen says the side call is off"):
        assert "tuner decide" in off
        assert not screen_tuner(home)["side_call"]


def test_when_the_side_call_gives_up_the_next_chat_gets_the_list_once_and_the_mod_does_not_ask_again(home):
    with given("a set-up machine where setup turned the dash check on, the mod asked lately, and one candidate "
               "waits for it"):
        on_day(home, 1)
        set_up(home)
        dash_check_on_by_setup(home)
        tuner_ask(home)
        seed_signals(home, "demo_gate.dashes")
        on_day(home, 2)
        assert "tuner decide" not in context_of(session_start(home))
        since = screen_tuner(home)["since"]
    with when("the mod gives the candidates back for an older list"):
        home.step("tuner", "give-back", "--since", "2026-11-01T10:00:00Z")
    with then("nothing changes, so a late answer never hands over a newer list"):
        assert screen_tuner(home)["pending"] == 1
    with when("the mod gives back the list it tried, because its model call failed"):
        home.step("tuner", "give-back", "--since", since)
    with then("the screen tells the mod nothing waits for it"):
        assert screen_tuner(home)["pending"] == 0
    with when("the next session starts, and then one more"):
        on_day(home, 2, hour=11)
        first = context_of(session_start(home))
        second = context_of(session_start(home))
    with then("the first chat gets the list, the second does not, and the candidate still waits for a decision"):
        assert "tuner decide" in first and "- demo_gate.dashes off: you went past it 9 times" in first
        assert "tuner decide" not in second
        assert [candidate["flag"] for candidate in pending(home)] == ["demo_gate.dashes"]
        assert screen_tuner(home)["pending"] == 0


# The offer to turn off a reminder that few agents follow

REMINDER = "context_budget.agent_tokens"


def seed_outcomes(home, followed, not_followed, flag=REMINDER, reminded=0):
    """Made-up lines in the signal log, in the shape the context budget writes them."""
    with open(os.path.join(home.state, "signals.jsonl"), "a") as handle:
        for name, count in (("reminded", reminded), ("followed", followed), ("not_followed", not_followed)):
            for _ in range(count):
                handle.write(json.dumps({"flag": flag, "event": "PreToolUse", "signal": name,
                                         "time": home.env["HUB_TEST_NOW"]}) + "\n")


def turn_off_offers(home):
    strip = json.loads(home.step("screen", "--json").stdout)["strip"]
    return [line for line in strip if line["id"].startswith("turn-off:")]


def offered_reminder(home):
    """A set-up machine on day 1 with the offer open. Returns its strip line."""
    on_day(home, 1)
    set_up(home)
    seed_outcomes(home, followed=10, not_followed=20)
    session_start(home)
    [offer] = turn_off_offers(home)
    return offer


def test_hub_offers_to_turn_off_a_reminder_once_thirty_agents_were_judged_and_a_third_or_less_followed(home):
    with given("a set-up machine whose filter runs every six hours, with 29 judged agents, 9 of which followed"):
        on_day(home, 1)
        set_up(home)
        home.step("set", "tuner.tune.every_hours", "6")
        settings = home.settings()
        seed_outcomes(home, followed=9, not_followed=20, reminded=40)
        session_start(home)
    with then("there is no offer, however many reminders had no outcome"):
        assert turn_off_offers(home) == []
    with when("two more agents follow, so 11 of 31 did"):
        on_day(home, 2)
        seed_outcomes(home, followed=2, not_followed=0)
        session_start(home)
    with then("there is still no offer"):
        assert turn_off_offers(home) == []
    with when("two more do not follow, so 11 of 33 did, and a chat starts"):
        on_day(home, 3)
        seed_outcomes(home, followed=0, not_followed=2)
        context = context_of(session_start(home))
    with then("the strip has one offer with its reason and two buttons, and the band draws it"):
        offer = {"id": f"turn-off:{REMINDER}:2026-11-03T10:00:00Z", "kind": "offer", "mark": "-",
                 "time": "2026-11-03T10:00:00Z", "text": f"hub could turn off {REMINDER}",
                 "reason": "only 11 of 33 agents handed back within 10 replies",
                 "buttons": [{"label": "Turn off", "args": ["off", REMINDER]},
                             {"label": "Keep", "args": ["pin", REMINDER]}]}
        assert turn_off_offers(home) == [offer]
        assert band_line(band_read(home)) == offer
    with and_("hub changed nothing by itself, and no chat and no model is asked to decide"):
        assert home.settings() == settings and home.show("--all")["flags"][REMINDER]["runs"]
        assert "tuner decide" not in context and REMINDER not in context
        assert pending(home) == [] and tuner_ask(home)["candidates"] == []
    with when("one more agent follows, so the share is over the limit, and the filter runs"):
        on_day(home, 3, hour=17)
        seed_outcomes(home, followed=1, not_followed=0)
        session_start(home)
    with then("the offer is gone"):
        assert turn_off_offers(home) == []
    with when("the share falls under the limit again the next morning"):
        on_day(home, 4, hour=9)
        seed_outcomes(home, followed=0, not_followed=3)
        session_start(home)
    with then("the same offer is back and not a new one, with the new counts"):
        assert turn_off_offers(home) == [dict(offer, reason="only 12 of 37 agents handed back within 10 replies")]
    with when("the user gives no answer for two days"):
        on_day(home, 5)
        seed_outcomes(home, followed=0, not_followed=1)
        session_start(home)
    with then("the offer left the strip, and the reminder still runs"):
        assert turn_off_offers(home) == [] and home.show("--all")["flags"][REMINDER]["runs"]
    with when("thirty days passed since the offer"):
        home.env["HUB_TEST_NOW"] = "2026-12-03T10:00:00Z"
        seed_outcomes(home, followed=0, not_followed=1)
        session_start(home)
    with then("hub offers it once more"):
        assert [line["id"] for line in turn_off_offers(home)] == [f"turn-off:{REMINDER}:2026-12-03T10:00:00Z"]
    with when("the log holds 30 agents and none followed, and what hub kept of the offer is damaged"):
        with open(os.path.join(home.state, "tuner", "turn-off-offers.json"), "w") as handle:
            handle.write('{"offers": [3, {"flag": "' + REMINDER + '", "since": 5}]}')
        os.unlink(os.path.join(home.state, "signals.jsonl"))
        seed_outcomes(home, followed=0, not_followed=30, reminded=90)
        home.env["HUB_TEST_NOW"] = "2026-12-04T10:00:00Z"
        session_start(home)
    with then("the offer is made again and says none"):
        [line] = turn_off_offers(home)
        assert line["reason"] == "none of 30 agents handed back within 10 replies"


@pytest.mark.parametrize("said", ["turn off, then undo", "keep", "keep in a chat"])
def test_each_answer_to_the_offer_ends_it_for_good_and_undo_brings_the_reminder_back(home, said):
    with given("an open offer to turn off the reminder"):
        turn_off, keep = [button["args"] for button in offered_reminder(home)["buttons"]]
    if said == "turn off, then undo":
        with when("the user takes Turn off"):
            home.step(*turn_off)
        with then("the reminder is off, and the offer is gone"):
            assert not home.show("--all")["flags"][REMINDER]["runs"] and turn_off_offers(home) == []
        with when("the user takes the undo"):
            [change] = [line for line in home.history() if line.get("flag") == REMINDER]
            home.step("undo", change["id"])
        with then("it is on again and pinned"):
            assert home.settings()["flags"][REMINDER] == {"value": "on", "by": "user"}
    elif said == "keep":
        with when("the user takes Keep"):
            home.step(*keep)
    else:
        with when("the user says keep it in a chat, which follows the switch skill"):
            with open(os.path.join(PLUGIN, "skills", "switch", "SKILL.md")) as handle:
                assert '- For "keep X" or "keep X as it is", use `pin <flag>`.' in handle.read()
            say_in_a_chat(home, *keep)
    with when("the next day many more agents do not follow, and a chat starts"):
        on_day(home, 2)
        seed_outcomes(home, followed=0, not_followed=40)
        session_start(home)
    with then("the reminder runs, and hub does not offer it again"):
        assert home.show("--all")["flags"][REMINDER]["runs"] and turn_off_offers(home) == []


def test_only_a_reminder_the_user_left_alone_is_offered_and_never_a_protection_or_a_gate(home):
    project = os.path.join(home.work, ".hub", "hub.json")
    with given("as many ignored outcomes for a guard, a check of a gate, a flag with no outcome of its own and the "
               "reminder"):
        on_day(home, 1)
        set_up(home)
        dash_check_on_by_setup(home)
        for flag in ("setup_guard", "demo_gate.dashes", "coordinator.resume_first", "no_such.flag", REMINDER):
            seed_outcomes(home, followed=0, not_followed=40, flag=flag)
        session_start(home)
    with then("only the reminder is offered"):
        assert [line["buttons"][0]["args"] for line in turn_off_offers(home)] == [["off", REMINDER]]
    with when("a project file sets the reminder"):
        home.write_json(project, {"version": 1, "flags": {REMINDER: {"by": "user", "value": "on"}}})
    with then("it is not offered there"):
        assert turn_off_offers(home) == []
    with when("that file goes"):
        os.unlink(project)
    with then("it is offered again"):
        assert len(turn_off_offers(home)) == 1
    with when("the user's own settings pin it on"):
        home.switch_on(REMINDER)
    with then("it is not offered"):
        assert turn_off_offers(home) == []
    with given("every part that comes with hub, and the made-up gate"):
        sys.path.insert(0, os.path.join(PLUGIN, "lib"))
        from hub import protect, tree, tuner
        nodes = tree.load(os.path.join(home.plugin, "parts")).nodes.values()
        ignored = {"not_followed": 40}
        judged = [node for node in nodes if tuner.rarely_followed(node, ignored)]
    with then("the rule takes exactly the flags whose own manifest lists not_followed, and the two reminders are there"):
        assert judged == [node for node in nodes if "not_followed" in node.data.get("signals", [])]
        assert {REMINDER, "context_budget.steps"} <= {node.id for node in judged}
    with and_("none of them is a protection, sits in a gates part or can stop a call"):
        for node in judged:
            assert not protect.is_protected(node) and node.part.family != "gates", node.id
            assert not {"blocked", "refused"} & set(node.signals), node.id


def test_with_the_offer_switch_off_neither_the_band_nor_show_has_the_offer(home):
    with given("an open offer, which hub's show lists too"):
        words = offered_reminder(home)["text"]
        assert words in home.step("show").stdout
    with when("setup runs again"):
        setup(home, "--answer", os.path.join(ANSWERS, "nothing.json"))
        summary = setup(home, "--reply", "{}").stdout
    with then("its list of parts that stay off leaves the reminder out, because it is on"):
        assert "Works now" in summary and words not in summary
    with when("the user switches these offers off"):
        home.step("off", "tuner.tune.offer_off")
    with then("the offer is in neither"):
        assert turn_off_offers(home) == [] and words not in home.step("show").stdout
        shown = band_line(band_read(home))
        assert shown is None or shown["text"] != words


# The setup skill
SETUP_SKILL = os.path.join(PLUGIN, "skills", "hub-setup", "SKILL.md")
SKILL_STEP = "python3 -I ${CLAUDE_PLUGIN_ROOT}/lib/hub_switch.py"
# Verbs the setup skill may run without a prompt. None of them switches a flag the user names.
SETUP_VERBS = ("setup", "show --all", "profile")


def skill_parts(text):
    """(front matter as a dict, body) of a SKILL.md."""
    assert text.startswith("---\n"), "a SKILL.md starts with front matter"
    head, _, body = text[4:].partition("\n---\n")
    return dict(line.split(": ", 1) for line in head.splitlines()), body


def skill_commands(body):
    """{first words: the rest} of each step command the skill names in a code span."""
    found = {}
    for words in re.findall("`" + re.escape(SKILL_STEP) + r" ([^`]+)`", body):
        verb = next(verb for verb in SETUP_VERBS if words.startswith(verb))
        found[words.split(" ")[1] if verb == "setup" else verb] = words
    return found


def test_the_hub_setup_skill_runs_setup_with_one_dialog(home):
    with given("the plugin's hub-setup skill"):
        with open(SETUP_SKILL) as handle:
            head, body = skill_parts(handle.read())
        commands = skill_commands(body)
    with then("it is named hub-setup, and a chat may load it on its own, as the first-run text asks"):
        assert head["name"] == "hub-setup"
        assert "disable-model-invocation" not in head
        assert "set" in head["description"] and "hub" in head["description"]
    with and_("it may run only hub's setup, show --all and profile verbs without a prompt"):
        rules = [rule.strip() for rule in head["allowed-tools"].split(", ")]
        assert sorted(rules) == sorted(f"Bash({SKILL_STEP} {verb}{' *' if verb == 'setup' else ''})"
                                       for verb in SETUP_VERBS)
    with and_("it starts the setup agent and names the commands for the scan, the answer and the reply"):
        assert "Start the tuner agent" in body
        assert set(commands) == {"show --all", "profile", "--answer", "--reply"}
    with and_("it asks in one AskUserQuestion dialog"):
        assert "AskUserQuestion" in body
    with given("a work laptop on its first run"):
        work_laptop(home)
        home.install()
        step = [sys.executable, "-I", os.path.join(home.plugin, "lib", "hub_switch.py")]
    with then("the first-run start text sends the chat to the skill and says to ask in one dialog"):
        first = context_of(session_start(home))
        assert "hub-setup" in first and "one AskUserQuestion dialog" in first
    with and_("both texts say how to write an apostrophe of the user inside the quoted reply"):
        assert all("with any single quote inside written as '\\''" in text for text in (first, body))
    with when("the chat runs the skill's commands to look, with nothing set up yet"):
        home.run(step + shlex.split(commands["show --all"]))
        home.run(step + shlex.split(commands["profile"]))
    with then("looking writes no settings file, so the first run is still on"):
        assert not os.path.exists(home.user_file)
    with when("the chat passes the recorded answer to the skill's answer command"):
        words = shlex.split(commands["--answer"].replace("<file>", os.path.join(ANSWERS, "work_laptop.json")))
        dialog = json.loads(home.run(step + words).stdout)
    with then("it gets the questions to ask, with hub's own Remote Control question last"):
        assert [question["topic"] for question in dialog["questions"]] == ["gate_mode", "use", "remote_control"]
    with when("the chat passes the user's answers to the skill's reply command"):
        reply = replies(dialog, {"gate_mode": "warn", "use": "work"})
        words = shlex.split(commands["--reply"].replace("<json>", reply))
        summary = home.run(step + words).stdout
    with then("setup is done and the summary says what is on and what starts next session"):
        assert home.settings()["version"] == 1
        assert "Works now" in summary and "Starts next session" in summary


def test_every_text_names_an_agent_by_the_name_in_its_agent_file():
    """An agent file's name is its plain id, such as scout. The link ~/.claude/agents/hub-<id>.md is only a file name."""
    with given("every shipped agent file, with the name in its front matter"):
        parts = os.path.join(PLUGIN, "parts")
        names = {}
        for part in sorted(os.listdir(parts)):
            path = os.path.join(parts, part, "agent.md")
            if os.path.isfile(path):
                with open(path) as handle:
                    names[part] = re.search(r"^name: (\S+)$", handle.read(), re.M).group(1)
    with then("each agent is named by its part id, as scout and builder are"):
        assert names and all(name == part for part, name in names.items()), names
    with when("the texts and skills that tell a chat to start an agent are read"):
        found = []
        for root, _folders, files in os.walk(PLUGIN):
            if "__pycache__" in root:
                continue
            for file in files:
                if file.endswith(".md") and file != "agent.md":
                    with open(os.path.join(root, file)) as handle:
                        found += [(file, line) for line in handle.read().splitlines() if re.search(r"hub-\w+ agent", line)]
    with then("none calls an agent hub-<id>, which is not its name"):
        assert not found, found


# The user's background, which fits questions to them

BACKGROUND_QUESTION = {"id": "background", "text": "What do you work in?", "options": [
    {"label": "Software", "does": "Questions name the mechanism.", "user_background": "works in software",
     "flags": {"chat_names": "off"}},
    {"label": "Health care", "does": "Questions about code use plain words.", "user_background": "works in health care"}]}


def plain_question(number):
    return {"id": f"use{number}", "text": f"Question {number}?", "options": [
        {"label": "work", "does": "Work only.", "machine": {"use": "work"}}]}


def answer_file(home, questions, **facts):
    path = os.path.join(home.root, "answer.json")
    home.write_json(path, {"profile": {"this_machine": "laptop", **facts}, "questions": questions})
    return path


def asked_topics(dialog):
    return [question["topic"] for question in dialog["questions"]]


def files_holding(home, words):
    """Every file under the config and state folders that holds these words, by its name."""
    found = set()
    for folder in (home.config, home.state):
        for root, _folders, names in os.walk(folder):
            for name in names:
                with open(os.path.join(root, name), errors="replace") as handle:
                    if words in handle.read():
                        found.add(os.path.relpath(os.path.join(root, name), folder))
    return found


def test_setup_takes_the_background_from_the_users_rules_and_never_changes_one_the_user_set(home):
    with given("a first run where the user's own rules say what they do, so the agent's answer holds it, and the "
               "agent asks for it anyway"):
        work_laptop(home)
        home.install()
        session_start(home)
        path = answer_file(home, [BACKGROUND_QUESTION, plain_question(1), plain_question(2), plain_question(3)],
                           user_background="  structural engineer,\n 15 years ")
    with when("hub makes the dialog"):
        dialog = json.loads(setup(home, "--answer", path).stdout)
    with then("it leaves that question out before it counts, so the three others still fit the limit"):
        assert asked_topics(dialog) == ["use1", "use2", "use3", "remote_control"]
    with when("the user answers none of them"):
        summary = setup(home, "--reply", "{}").stdout
    with then("the profile holds the background, not pinned, and the summary says so and how to change it"):
        assert profile(home)["user_background"] == "structural engineer, 15 years"
        assert "user_background" not in profile(home).get("pins", [])
        [line] = [line for line in summary.splitlines() if "structural engineer, 15 years" in line]
        assert "on this machine" in line and "each new chat" in line and "Tell Claude" in line
    with and_("the next chat gets it, and no log or other file holds it beside the profile and the start text"):
        assert '"structural engineer, 15 years"' in home.show()["start_text"]
        assert {name for name in files_holding(home, "structural engineer")
                if not name.startswith("slots" + os.sep)} == {"profile.json"}
    with when("the rules say something new and setup runs again"):
        setup(home, "--answer", answer_file(home, [], user_background="bridge inspector"))
        setup(home, "--reply", "{}")
    with then("the profile follows the rules"):
        assert profile(home)["user_background"] == "bridge inspector"
    with when("the rules say nothing any more, and the agent asks for it"):
        dialog = json.loads(setup(home, "--answer", answer_file(home, [BACKGROUND_QUESTION])).stdout)
        setup(home, "--reply", "{}")
    with then("hub does not ask for what it already knows, and keeps it"):
        assert asked_topics(dialog) == ["remote_control"]
        assert profile(home)["user_background"] == "bridge inspector"
    with when("the user sets their own words, and setup and a scan run again with another answer"):
        home.step("profile", "set", "user_background", "teacher, 8 years")
        dialog = json.loads(setup(home, "--answer", answer_file(
            home, [BACKGROUND_QUESTION], user_background="software engineer")).stdout)
        summary = setup(home, "--reply", "{}").stdout
        home.step("profile", "scan")
    with then("setup asks nothing about it, says nothing about it and keeps the user's words"):
        assert asked_topics(dialog) == ["remote_control"]
        assert "software engineer" not in summary and "teacher" not in summary
        assert profile(home)["user_background"] == "teacher, 8 years"
    with and_("no log holds the user's words, and the switch skill says that undo does not bring the old ones back"):
        assert {name for name in files_holding(home, "teacher, 8 years")
                if not name.startswith("slots" + os.sep)} == {"profile.json"}
        with open(os.path.join(PLUGIN, "skills", "switch", "SKILL.md")) as handle:
            [line] = [line for line in handle if "profile set user_background" in line]
        assert "`undo` does not cover this" in line
    with when("the user empties it, and setup runs once more"):
        home.step("profile", "set", "user_background", "")
        dialog = json.loads(setup(home, "--answer", answer_file(home, [BACKGROUND_QUESTION])).stdout)
        setup(home, "--reply", "{}")
    with then("hub takes that as a wish to say nothing, and does not ask again"):
        assert asked_topics(dialog) == ["remote_control"] and profile(home)["user_background"] == ""
    with when("the user sets it to nothing at all, and setup runs again"):
        home.step("profile", "set", "user_background", "null")
        dialog = json.loads(setup(home, "--answer", answer_file(home, [BACKGROUND_QUESTION])).stdout)
        setup(home, "--reply", "{}")
    with then("that is the user's choice too, so hub still does not ask"):
        assert asked_topics(dialog) == ["remote_control"] and "user_background" not in profile(home)


def test_setup_asks_for_the_background_only_inside_its_limit_and_keeps_the_users_answer(home):
    with given("a first run where nothing says what the user does, and the agent asks four questions"):
        work_laptop(home)
        home.install()
        session_start(home)
        path = answer_file(home, [BACKGROUND_QUESTION, plain_question(1), plain_question(2), plain_question(3)])
    with when("hub makes the dialog"):
        dialog = json.loads(setup(home, "--answer", path).stdout)
    with then("it asks for the background as one of the three, with a skip"):
        assert asked_topics(dialog) == ["background", "use1", "use2", "remote_control"]
        assert [option["label"] for option in dialog["questions"][0]["options"]] == ["Software", "Health care", "Skip"]
    with when("the user skips it"):
        setup(home, "--reply", replies(dialog, {"background": "Skip"}))
    with then("the profile says nothing about them, and the start text has the rule with no line"):
        assert "user_background" not in profile(home)
        assert "hub's profile describes the user" not in home.show()["start_text"]
    with when("setup runs again, and the user types skip in their own letters, or the reply holds a list"):
        dialog = json.loads(setup(home, "--answer", path).stdout)
        odd = setup_refused(home, replies(dialog, {"background": ["pilot"]}))
        setup(home, "--reply", replies(dialog, {"background": " skip "}))
    with then("the typed skip is a skip, and the list is refused"):
        assert "has no option" in odd and "user_background" not in profile(home)
    with when("setup runs again and the user picks Software"):
        dialog = json.loads(setup(home, "--answer", path).stdout)
        setup(home, "--reply", replies(dialog, {"background": "Software"}))
    with then("the profile holds that option's words, pinned, and the option changed no flag, so no log names it"):
        assert profile(home)["user_background"] == "works in software"
        assert "user_background" in profile(home)["pins"]
        assert "chat_names" not in home.settings()["flags"]
    with when("the user takes it out, and setup asks another time, and they type their own answer"):
        data = profile(home)
        data.pop("user_background")
        data["pins"].remove("user_background")
        home.write_json(os.path.join(home.config, "profile.json"), data)
        dialog = json.loads(setup(home, "--answer", path).stdout)
        refused = setup_refused(home, replies(dialog, {"use1": "my own words"}))
        setup(home, "--reply", replies(dialog, {"background": "pilot, 5 years"}))
    with then("their words are the background, while other questions still take only their options"):
        assert profile(home)["user_background"] == "pilot, 5 years"
        assert "user_background" in profile(home)["pins"]
        assert "has no option" in refused
    with when("the tuner agent's file is read, and the user turns the rule off"):
        agent = os.path.join(home.root, ".claude", "agents", "hub-tuner.md")
        told = open(agent).read()
        home.step("off", "working_rules.questions.fit_the_user")
    with then("the agent was told to take the background from the rules and never guess, and now it is not told"):
        assert "user_background" in told and "Never guess it" in told
        assert "user_background" not in open(agent).read()
    with when("the agent sends a background and the question all the same"):
        home.step("profile", "set", "user_background", "")
        data = profile(home)
        data.pop("user_background")
        data["pins"].remove("user_background")
        home.write_json(os.path.join(home.config, "profile.json"), data)
        sent = [json.loads(setup(home, "--answer", answer_file(home, [BACKGROUND_QUESTION], **facts)).stdout)
                for facts in ({}, {"user_background": "baker"})]
        summary = setup(home, "--reply", "{}").stdout
    with then("setup asks nothing, keeps nothing and says nothing about it while the rule is off"):
        assert [asked_topics(dialog) for dialog in sent] == [["remote_control"]] * 2
        assert "baker" not in summary and "user_background" not in profile(home)


def setup_refused(home, reply):
    refused = home.step("setup", "--reply", reply, check=False)
    assert refused.returncode != 0
    return refused.stdout + refused.stderr


@pytest.mark.parametrize("picks", [{"remote_control": "On"}, {}], ids=["an answer", "no answer"])
def test_setup_says_which_part_it_turned_off_and_a_broken_claude_json_stops_nothing(home, picks):
    claude_json = os.path.join(home.root, ".claude.json")
    with given("DISABLE_AUTOUPDATER is set, and ~/.claude.json is empty, then cut off"):
        home.env["DISABLE_AUTOUPDATER"] = "1"
        home.install()
        with open(claude_json, "w") as handle:
            handle.write('{"mcpServers": {' if picks else "")
        dialog = json.loads(setup(home, "--answer", answer_file(home, [])).stdout)
    with when("the user answers setup's question, or leaves it out"):
        lines = setup(home, "--reply", replies(dialog, picks)).stdout.splitlines()
    with then("setup finishes, and says once that brew_update is off"):
        assert len([line for line in lines if "so brew_update is now off" in line]) == 1, lines
        assert home.settings()["flags"]["brew_update"]["value"] == "off"
        assert profile(home)["machines"]["laptop"]
    with and_("~/.claude.json is as it was"):
        with open(claude_json) as handle:
            assert handle.read() == ('{"mcpServers": {' if picks else "")

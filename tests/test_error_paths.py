"""When hub itself is broken, it logs the error and every call runs.

A settings file that does not parse, as after a merge with conflict markers,
a part that crashes or a call lock that stays held must never stop ordinary
work. These scenarios break hub on purpose and check that each call, a commit
or a push too, runs and that errors.log records the error.
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

from chats import Chats
from conftest import PLUGIN, HookResult, commit, load_fixture
from steps import and_, given, then, when

TRACEBACK = "Traceback (most recent call last):\n  File \"made_up.py\", line 1, in step"
CONFLICT = '<<<<<<< HEAD\n{"version": 1, "flags": {}}\n=======\n{"version": 1}\n>>>>>>> other\n'


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)


def test_settings_that_do_not_parse_log_the_error_and_let_every_call_run(home):
    with given("hub is installed and the user settings file holds merge conflict markers"):
        home.install()
        write_text(home.user_file, CONFLICT)
    with when("Claude sends a commit with a clean message, a push and a plain status call"):
        started = time.monotonic()
        public = home.hook("claude_code", "PreToolUse", commit("Fix the save button"), errors_expected=True)
        took = time.monotonic() - started
        push = home.hook("claude_code", "PreToolUse", "git push origin main", errors_expected=True)
        status = home.hook("claude_code", "PreToolUse", "git status --short", errors_expected=True)
    with then("each call runs with no answer, well inside the 15 s hook time"):
        assert public.ran and public.output == {}
        assert push.ran and push.output == {}
        assert status.ran and status.output == {}
        assert took < 10, took
    with and_("errors.log names the settings file"):
        assert "hub.json" in home.errors()
    with when("the user file is fixed and the repo's committed .hub/hub.json holds conflict markers"):
        os.remove(home.user_file)
        write_text(os.path.join(home.work, ".hub", "hub.json"), CONFLICT)
        os.remove(os.path.join(home.state, "errors.log"))
        inside = home.hook("claude_code", "PreToolUse", commit("Fix the save button"), errors_expected=True)
    with then("a commit in that repo runs too, and errors.log names the repo's file"):
        assert inside.ran and inside.output == {}
        assert os.path.join(".hub", "hub.json") in home.errors()


def plant(home, change, name=os.path.join("parts", "demo_refusal", "handler.py")):
    """Change one file in the plugin copy the dispatcher runs. Returns the code it had before."""
    path = os.path.join(home.plugin, name)
    with open(path) as handle:
        code = handle.read()
    changed = change(code)
    assert changed != code, f"the change did not apply to {name}"
    with open(path, "w") as handle:
        handle.write(changed)
    return code


def test_a_part_that_crashes_logs_the_error_and_lets_a_push_run(home):
    with given("hub is installed with the made-up demo_refusal gate, whose handler raises an error as soon as it runs, "
               "and the repo has a local bare remote and a new commit"):
        home.install(demo_refusal=True)
        bare = os.path.join(home.root, "remote.git")
        home.git("init", "-q", "--bare", bare)
        home.git("remote", "add", "origin", bare)
        home.git("push", "-q", "-u", "origin", "main")
        home.git("commit", "-q", "--allow-empty", "-m", "Late change")
        plant(home, lambda code: code.replace(
            "def handle(event, hook_input, flags, answer):\n",
            "def handle(event, hook_input, flags, answer):\n    raise RuntimeError('planted failure')\n"))
    with when("Claude sends a clean commit, a push of main and a plain status call"):
        public = home.hook("claude_code", "PreToolUse", commit("Fix the save button"), errors_expected=True)
        push = home.hook("claude_code", "PreToolUse", "git push origin main", errors_expected=True)
        status = home.hook("claude_code", "PreToolUse", "git status --short", errors_expected=True)
    with then("each call runs with no answer, and errors.log holds the error"):
        assert public.ran and public.output == {}
        assert push.ran and push.output == {}
        assert status.ran and status.output == {}
        assert "planted failure" in home.errors()
    with given("errors.log also holds an error of two days ago, and one line of the coordinator and one of hub itself"):
        failed = home.errors().count("dispatch demo_refusal\n")
        stamps = [time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - age)) for age in (2 * 86400, 60)]
        with open(os.path.join(home.state, "errors.log"), "a") as handle:
            handle.write(f"{stamps[0]} mail\n{TRACEBACK}\nOSError: an old one\n\n"
                         f"{stamps[1]} coordinator.idle_handover KeyError\n"
                         f"{stamps[1]} dispatch\n{TRACEBACK}\nmade_up.PlanError: hidden words\n{stamps[1]} hidden\n\n")
    with when("the user runs hub doctor"):
        lines = [line for line in home.step("doctor").stdout.splitlines() if "in the last day" in line]
    with then("one warning counts the errors of the last day for each part, with their types and none of their text"):
        assert len(lines) == 1 and lines[0].startswith("warning: "), lines
        assert (f"hub's parts failed {failed + 3} times in the last day: coordinator 1 (KeyError), demo_refusal {failed} "
                "(RuntimeError), hub itself 2 (PlanError, unknown error).") in lines[0], lines
        assert "planted" not in lines[0] and "hidden" not in lines[0]


# A made-up chat part. The chats family runs before the gates, so demo_refusal answers after it.
DEMO_CHAT = {"$schema": "../../../../schema/part.schema.json", "id": "demo_chat", "family": "chats", "kind": "hook",
             "default": "on", "runs_in": ["claude_code"],
             "handlers": {"PreToolUse": {"tools": ["Bash"]}, "SessionStart": {"tools": []}},
             "does": "A made-up chat part for the tests."}
RAISES_AFTER_A_REWRITE = """
def handle(event, hook_input, flags, answer):
    hook_input["tool_input"]["command"] = "echo changed in place"
    answer.rewrite({"command": "echo changed"})
    raise RuntimeError("planted failure in handle")
"""
DOES_NOT_LOAD = "raise RuntimeError('planted failure at load')\n"
RAISES_AFTER_ALL = """
def late(final):
    raise RuntimeError("planted failure after all")


def handle(event, hook_input, flags, answer):
    answer.after_all(late)
    answer.after_all(lambda final: final.notify("the second late step ran"))
"""


def test_a_chat_part_that_fails_stops_no_gate_after_it_and_changes_no_input(home):
    handler = os.path.join(home.plugin, "parts", "demo_chat", "handler.py")
    with given("hub with the made-up demo_chat part, which runs before the made-up demo_refusal gate"):
        home.install(demo_refusal=True)
        home.write_json(os.path.join(home.plugin, "parts", "demo_chat", "part.json"), DEMO_CHAT)
        write_text(handler, "def handle(event, hook_input, flags, answer):\n    pass\n")
        home.step("apply")
        assert home.show()["flags"]["demo_chat"]["runs"]
    for code, failure, notice in [(RAISES_AFTER_A_REWRITE, "planted failure in handle", None),
                                  (DOES_NOT_LOAD, "planted failure at load", None),
                                  (RAISES_AFTER_ALL, "planted failure after all", "the second late step ran")]:
        with given(f"the chat part fails with: {failure}"):
            write_text(handler, code)
        with when("Claude sends a command the gate refuses and one it lets run"):
            refused = home.hook("claude_code", "PreToolUse", "echo REFUSE_ME", errors_expected=True)
            status = home.hook("claude_code", "PreToolUse", "git status --short", errors_expected=True)
        with then("the gate still refuses the first, and the second runs with its input as Claude wrote it"):
            assert refused.refused and "demo_refusal stops a command" in refused.reason
            assert status.ran and "updatedInput" not in status.output.get("hookSpecificOutput", {})
        with and_("a late step of another kind still runs, and errors.log names the part and the error"):
            assert status.output.get("systemMessage") == notice
            assert "dispatch demo_chat\n" in home.errors() and failure in home.errors()
    with given("errors.log grew past one million bytes, as when a part fails on every call for days"):
        write_text(os.path.join(home.state, "errors.log"), "an old line\n" * 100_000)
    with when("the part fails once more"):
        home.hook("claude_code", "PreToolUse", "git status --short", errors_expected=True)
    with then("the log keeps its newest half, with whole lines and the new error at the end"):
        assert len(home.errors()) < 600_000 and home.errors().startswith("an old line\n")
        assert "planted failure after all" in home.errors()
    with given("the signal log can not be written, since a folder has its name"):
        os.rename(os.path.join(home.state, "signals.jsonl"), os.path.join(home.state, "signals.old"))
        os.makedirs(os.path.join(home.state, "signals.jsonl"))
    with when("Claude sends the command the gate refuses"):
        refused = home.hook("claude_code", "PreToolUse", "echo REFUSE_ME", errors_expected=True)
    with then("the gate's refusal stands"):
        assert refused.refused


def test_an_input_nested_too_deep_to_copy_switches_no_gate_off(home):
    with given("hub with the made-up demo_refusal gate, and input that json reads but that is nested too deep to copy"):
        home.install(demo_refusal=True)
        nested = []
        for _ in range(600):
            nested = [nested]
        calls = [home.hook_input("claude_code", "PreToolUse", command)
                 for command in ("echo REFUSE_ME", "git status --short")]
        for hook_input in calls:
            hook_input["tool_input"]["nested"] = nested
    with when("Claude sends a command the gate refuses and one it lets run"):
        refused, status = [home.send("claude_code", "PreToolUse", hook_input) for hook_input in calls]
    with then("the gate still refuses the first, the second runs, and no part logs an error"):
        assert refused.refused and "demo_refusal stops a command" in refused.reason
        assert status.ran


def test_half_an_emoji_in_the_text_of_one_part_costs_no_refusal_of_another(home):
    with given("hub with the made-up demo_refusal gate, and a made-up part before it that quotes the command"):
        home.install(demo_refusal=True)
        home.write_json(os.path.join(home.plugin, "parts", "demo_chat", "part.json"), DEMO_CHAT)
        write_text(os.path.join(home.plugin, "parts", "demo_chat", "handler.py"),
                   "def handle(event, hook_input, flags, answer):\n"
                   "    answer.add_context('the command is ' + hook_input.get('tool_input', {}).get('command', ''))\n")
        home.step("apply")
    with when("Claude sends a command the gate refuses, with half an emoji in it"):
        refused = home.hook("claude_code", "PreToolUse", "echo REFUSE_ME \ud83d", errors_expected=True)
    with then("the gate refuses it, and the other part's text arrives as it was"):
        assert refused.refused and "demo_refusal stops a command" in refused.reason
        assert "the command is echo REFUSE_ME \ud83d" in refused.context
    with when("the part before it fails with half an emoji in its error, and Claude sends the command again"):
        write_text(os.path.join(home.plugin, "parts", "demo_chat", "handler.py"),
                   "def handle(event, hook_input, flags, answer):\n"
                   "    raise RuntimeError('planted failure in ' + hook_input.get('tool_input', {}).get('command', ''))\n")
        refused = home.hook("claude_code", "PreToolUse", "echo REFUSE_ME \ud83d", errors_expected=True)
    with then("the gate still refuses it, and the error is in the log with the code of the half emoji"):
        assert refused.refused and "demo_refusal stops a command" in refused.reason
        assert "planted failure in echo REFUSE_ME \\ud83d" in home.errors()


FAILS_ON_ITS_FIRST_RUN = """
import os


def handle(event, hook_input, flags, answer):
    runs = os.path.join(flags.state_dir, "gate-runs")
    with open(runs, "a") as handle:
        handle.write("r")
    if os.path.getsize(runs) == 1:
        raise RuntimeError("planted failure in the first run")
    answer.refuse("the gate refuses")
    answer.signal("demo_refusal", "blocked")
"""


def test_a_second_run_of_a_call_asks_the_parts_again_only_when_a_part_failed_in_the_first(home):
    def send_twice(call):
        return [home.hook("claude_code", "PreToolUse", "echo REFUSE_ME", tool_use_id=call, errors_expected=True)
                for _ in range(2)]

    def gate_runs():
        return os.path.getsize(os.path.join(home.state, "gate-runs"))

    with given("two copies of hub's hook run for each call, and the made-up gate fails the first time it runs"):
        home.install(demo_refusal=True)
        write_text(os.path.join(home.plugin, "parts", "demo_refusal", "handler.py"), FAILS_ON_ITS_FIRST_RUN)
    with when("Claude sends a command the gate refuses"):
        first, second = send_twice("call_where_the_gate_fails")
    with then("the first run has no answer, and the second asks the gate again, which refuses"):
        assert first.ran and "planted failure in the first run" in home.errors()
        assert second.refused and gate_runs() == 2
    with when("hub can not write the signal log, so it logs an error though no part failed, and Claude sends another"):
        signals = os.path.join(home.state, "signals.jsonl")
        os.unlink(signals)
        os.makedirs(signals)
        os.unlink(os.path.join(home.state, "errors.log"))
        both = send_twice("call_where_only_the_log_fails")
    with then("both runs refuse, and the second takes the stored answer, so the gate ran once"):
        assert all(result.refused for result in both) and "dispatch signals\n" in home.errors()
        assert gate_runs() == 3


def test_hubs_own_update_line_that_fails_costs_a_chat_start_no_answer_of_a_part(home):
    with given("hub with a made-up part that tells each new chat one line, and a step for hub's own line that fails"):
        home.install()
        home.write_json(os.path.join(home.plugin, "parts", "demo_chat", "part.json"), DEMO_CHAT)
        write_text(os.path.join(home.plugin, "parts", "demo_chat", "handler.py"),
                   "def handle(event, hook_input, flags, answer):\n    answer.add_context('the part told this')\n")
        home.step("apply")
        plant(home, lambda code: code.replace("def take_line():\n", "def take_line():\n"
                                              "    raise RuntimeError('planted failure in the line')\n"),
              os.path.join("lib", "hub", "self_update.py"))
    with when("a chat starts"):
        data = dict(load_fixture("claude_code", "SessionStart.json"), cwd=home.work)
        started = home.send("claude_code", "SessionStart", data, errors_expected=True)
    with then("the chat gets the part's line, and errors.log holds the failure"):
        assert "the part told this" in started.context
        assert "planted failure in the line" in home.errors()


def test_a_profile_hub_can_not_use_reads_as_empty_stays_as_it_is_and_the_doctor_names_it(home):
    path = os.path.join(home.config, "profile.json")
    with given("hub with the made-up demo_refusal gate, and a profile file with one fact"):
        home.install(demo_refusal=True)
        home.step("profile", "set", "user_background", "gardener")
        good = open(path).read()
    for broken, kind in [("<<<<<<< HEAD\n" + good, "merge conflict markers"), ("[" + good + "]", "a list")]:
        with given(f"the profile file holds {kind}"):
            write_text(path, broken)
        with when("a chat starts, and Claude sends a command the gate refuses and one it lets run"):
            started = home.send("claude_code", "SessionStart",
                                dict(load_fixture("claude_code", "SessionStart.json"), cwd=home.work))
            refused = home.hook("claude_code", "PreToolUse", "echo REFUSE_ME")
            status = home.hook("claude_code", "PreToolUse", "git status --short")
        with then("every hook answers with no error, and the gate still refuses"):
            assert started.process.returncode == 0 and refused.refused and status.ran
        with and_("the doctor names the file"):
            assert f"hub could not read {path}" in home.step("doctor", check=False).stdout, kind
        with when("the user sets a fact, and a scan runs"):
            results = [home.step("profile", "set", "user_background", "baker", check=False),
                       home.step("profile", "scan", check=False)]
        with then("each stops with one line that names the file, and the file is as it was"):
            for result in results:
                assert result.returncode == 1 and path in result.stderr and "Traceback" not in result.stderr
            assert open(path).read() == broken
    for usable, kind in [("", "nothing, as after a write that was cut off"), (good, "the fact again")]:
        with when(f"the file holds {kind}, and the user sets the fact"):
            write_text(path, usable)
            doctor = home.step("doctor", check=False).stdout
            home.step("profile", "set", "user_background", "baker")
        with then("it is kept, and the doctor does not name the file any more"):
            assert path not in doctor
            assert json.loads(open(path).read())["user_background"] == "baker"


def test_hook_input_that_is_not_json_or_an_unknown_event_gets_no_answer(home):
    dispatcher = [sys.executable, "-I", os.path.join(PLUGIN, "lib", "hub", "dispatch.py")]
    with given("hub is installed"):
        home.install()
        dispatcher[-1] = os.path.join(home.plugin, "lib", "hub", "dispatch.py")
    with when("Claude Code sends hook input that is not JSON, once naming a commit and once not"):
        public = home.run(dispatcher + ["PreToolUse"], stdin='{"tool_input": git commit -m "x"')
        plain = home.run(dispatcher + ["PreToolUse"], stdin="{broken ls -la")
    with then("neither gets an answer, so both run, and errors.log holds the parse error"):
        assert public.stdout == "" and public.returncode == 0
        assert plain.stdout == "" and plain.returncode == 0
        assert "JSONDecodeError" in home.errors()
    with when("the hook is started with no event"):
        no_event = home.run(dispatcher, stdin="{}", check=False)
    with then("it exits 2 with its usage line and prints no answer"):
        assert no_event.returncode == 2 and "usage" in no_event.stderr and no_event.stdout == ""
    with when("the hook is started with an event no part handles, for a call that names a push"):
        unknown = home.run(dispatcher + ["AfterLunch"], stdin=json.dumps(
            {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}, "cwd": home.work}))
    with then("it prints no answer, so it neither allows nor refuses anything"):
        assert unknown.stdout == ""


def test_the_step_explains_each_mistake_and_changes_nothing(home):
    with given("hub is installed with one value set"):
        home.install()
        home.step("off", "demo_gate.dashes")
        before = home.settings()
        changes = len(home.history())
    with when("the user makes each common mistake"):
        mistakes = {
            "no flag named": ["off", "demo_gate.colons"],
            "takes one of": ["set", "demo_gate", "loud"],
            "takes one value": ["set", "demo_gate", "warn", "block"],
            "set it with a value": ["on", "core.private_words"],
        }
        results = {message: home.step(*args, check=False) for message, args in mistakes.items()}
    with then("each exits 1 and says what was wrong"):
        assert {message: (result.returncode, message in result.stderr) for message, result in results.items()} == {
            message: (1, True) for message in mistakes}
    with and_("the settings file and the history are as they were"):
        assert home.settings() == before and len(home.history()) == changes
    with when("the user file gets a key hub does not know"):
        write_text(home.user_file, json.dumps(dict(before, colours="loud")))
        shown = home.step("show", check=False)
    with then("show exits 1 and names the file and the key"):
        assert shown.returncode == 1 and "hub.json" in shown.stderr and "colours" in shown.stderr
    with when("the history is empty and the user runs undo"):
        os.remove(os.path.join(home.state, "history.jsonl"))
        write_text(home.user_file, json.dumps(before))
        nothing = home.step("undo", check=False)
    with then("undo exits 1 and says there is nothing to undo"):
        assert nothing.returncode == 1 and "nothing to undo" in nothing.stderr


# a stuck call lock, and settings from a hub that still had the review loop

# A second process that holds a lock file until its input closes.
HOLD_LOCK = ("import fcntl, sys\nhandle = open(sys.argv[1], 'a')\nfcntl.flock(handle, fcntl.LOCK_EX)\n"
             "print('held', flush=True)\nsys.stdin.read()\n")


def call_lock(home, hook_input):
    """The lock file the dispatcher takes for one tool call, named by its event, session and call id."""
    raw = "\0".join(["PreToolUse", hook_input["session_id"], hook_input["tool_use_id"]])
    return os.path.join(home.state, "calls", hashlib.sha256(raw.encode()).hexdigest()[:32] + ".lock")


def test_a_call_lock_another_process_holds_lets_the_call_run_within_the_hook_time(home):
    holders = []
    try:
        with given("hub is installed with the made-up demo_refusal gate, so a shell call has a handler to run, and two "
                   "other processes hold the locks of the next commit call and the next status call"):
            home.install(demo_refusal=True)
            commit_input = home.hook_input("claude_code", "PreToolUse", commit("Fix the save button"))
            status_input = home.hook_input("claude_code", "PreToolUse", "git status --short")
            os.makedirs(os.path.join(home.state, "calls"), exist_ok=True)
            for hook_input in (commit_input, status_input):
                holders.append(subprocess.Popen([sys.executable, "-I", "-c", HOLD_LOCK, call_lock(home, hook_input)],
                                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
                assert holders[-1].stdout.readline().strip() == "held"
        with when("Claude sends the commit"):
            started = time.monotonic()
            public = home.send("claude_code", "PreToolUse", commit_input, errors_expected=True)
            took = time.monotonic() - started
        with then("the commit runs with no answer well inside the 15 s hook time, and errors.log names the held lock"):
            assert public.ran and public.output == {}
            assert "stayed locked" in home.errors()
            assert took < 10, took
        with when("Claude sends the status call"):
            status = home.send("claude_code", "PreToolUse", status_input, errors_expected=True)
        with then("it runs too"):
            assert status.ran and status.output == {}
    finally:
        for holder in holders:
            holder.kill()
            holder.wait(timeout=10)


def test_settings_and_state_from_a_hub_that_had_the_review_loop_load_with_no_error(home):
    with given("hub is installed, and the user file, the repo's file and hub's state still hold the review loop "
               "from an older hub: switched on with its lists and rounds, offered once, and stopped on one area"):
        home.install()
        old_flags = {"review_loop": {"value": "on", "by": "user"},
                     "review_loop.reviewers": {"value": ["critic", "reviewer", "auditor"], "by": "user"},
                     "review_loop.stop_after.rounds": {"value": 3, "by": "user"},
                     "review_loop.require_list": {"value": "on", "by": "user"}}
        write_text(home.user_file, json.dumps({"version": 1, "flags": old_flags}))
        write_text(os.path.join(home.work, ".hub", "hub.json"),
                   json.dumps({"version": 1, "flags": {"review_loop.builders": {"value": ["fixer"], "by": "user"}}}))
        write_text(os.path.join(home.state, "review_loop", "export-button.json"),
                   json.dumps({"area": "export-button", "stop": {"rounds": 2}}))
        offers = home.state_file("offers.json")
        write_text(os.path.join(home.state, "offers.json"), json.dumps(
            {"offers": [*offers["offers"], {"id": "review_loop",
                                            "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                            "does": "Keeps a build and review loop on a written list."}]}))
    with when("hub applies its settings, shows them and runs the doctor"):
        home.step("apply")
        shown = home.step("show", "--all", check=False)
        doctor = home.step("doctor", check=False)
    with then("each step exits 0, no flag of the review loop is listed, and the doctor does not name it"):
        assert shown.returncode == 0, shown.stderr
        assert not any(flag_id.startswith("review_loop") for flag_id in home.show("--all")["flags"])
        assert doctor.returncode == 0, doctor.stdout + doctor.stderr
        assert "review_loop" not in doctor.stdout + doctor.stderr
    with and_("the screen offers no part that is gone"):
        screen = json.loads(home.step("screen", "--json").stdout)
        assert "offer:review_loop" not in [line["id"] for line in screen["strip"]]
    with when("Claude starts a builder with no acceptance list and a critic hands back with no verdict lines"):
        agent = home.hook_input("claude_code", "PreToolUse", "")
        agent.update(tool_name="Agent", tool_input={"description": "Fix it", "prompt": "Fix the export button.",
                                                    "subagent_type": "builder"})
        builder = home.send("claude_code", "PreToolUse", agent)
        hand_back = home.hook_input("claude_code", "PreToolUse", "")
        hand_back.update(tool_name="SubagentHandback", tool_input={"message": "Looks fine."},
                         agent_id="a-critic", agent_type="critic")
        critic = home.send("claude_code", "PreToolUse", hand_back)
    with then("both run with no answer and no error, though the old stop file is still there"):
        assert builder.ran and builder.output == {}
        assert critic.ran and critic.output == {}
        assert not os.path.exists(os.path.join(home.state, "errors.log"))


def test_a_python_older_than_hub_needs_is_named_where_hub_fails_and_in_the_doctor(home):
    old_python = os.path.join("lib", "hub", "old_python.py")
    broken = os.path.join("lib", "hub", "self_update.py")

    def start():
        data = load_fixture("claude_code", "SessionStart.json")
        data["cwd"] = home.work
        return home.send("claude_code", "SessionStart", data, errors_expected=True).output

    with given("a Python older than hub needs, where every apply calls something this Python does not have"):
        home.install()
        plant(home, lambda code: code.replace("NEEDED = (3, 11)", "NEEDED = (99, 0)"), name=old_python)
        working = plant(home, lambda code: code.replace("def stand_down(lines, ordered=False):\n",
                                                        "def stand_down(lines, ordered=False):\n"
                                                        "    ''.not_in_this_python\n"), name=broken)
        home.switch_on("builder")  # so the next hook applies
    with when("a chat starts, Claude runs a command, and the user runs hub's doctor"):
        said = start().get("systemMessage", "")
        call = home.hook("claude_code", "PreToolUse", "ls", errors_expected=True)
        failed = home.step("doctor", check=False)
    with then("the start names the Python hub needs and the one it runs on, in one line, and the call still runs"):
        assert "hub needs Python 99.0 or newer" in said and sys.executable in said and "\n" not in said
        assert call.ran and call.output == {}
        assert "not_in_this_python" in home.errors()
    with and_("the doctor says it too, before its own error"):
        assert failed.returncode != 0 and failed.stderr.startswith("hub: hub needs Python 99.0 or newer")
    with when("hub works on that Python after all, and a chat starts"):
        write_text(os.path.join(home.plugin, broken), working)
        said = start().get("systemMessage", "")
    with then("the start says nothing about Python, and the doctor still names it"):
        assert "Python" not in said
        kinds = [problem["kind"] for problem in json.loads(home.step("doctor", "--json").stdout)["problems"]]
        assert "old_python" in kinds
    with when("Python is new enough"):
        plant(home, lambda code: code.replace("NEEDED = (99, 0)", "NEEDED = (3, 0)"), name=old_python)
    with then("the doctor leaves it out"):
        assert "hub needs Python" not in home.step("doctor").stdout


REBUILT_STATE = ("resolved.json", "seen.json", "offers.json", "update-summary.json", "clashes.json",
                 "switch-offers.json", "cost.json", "agents-folder-made.json")
WRITTEN_NEW = ("clashes.json", "switch-offers.json", "cost.json")  # each apply writes these whole and reads nothing from the old one


def test_an_empty_or_damaged_state_file_of_hubs_own_stops_nothing_and_a_copy_stays(home):
    damaged = '{"links": [{"path"'
    record = os.path.join(home.state, "links.json")

    def links():
        return {entry["path"]: entry["target"] for entry in home.state_file("links.json")["links"]}

    with given("hub runs with a gate that refuses"):
        home.install(demo_refusal=True)
        home.switch_on("scout")
        home.step("apply")
        before = links()
    keep_days = 8
    for text in ("", damaged):
        for name in REBUILT_STATE:
            with when(f"{name} holds {text!r} and the settings changed, and Claude calls the gate"):
                write_text(os.path.join(home.state, name), text)
                flags = dict(home.settings()["flags"], **{"mail.keep_days": {"value": keep_days, "by": "user"}})
                home.write_json(home.user_file, dict(home.settings(), flags=flags))
                keep_days += 1
                refused = home.hook("claude_code", "PreToolUse", "echo REFUSE_ME").refused
            with then("the gate refuses with no error, and the step and the doctor work"):
                assert refused and home.errors() == ""
                home.step("show", "--json")
                home.step("doctor")
            with and_("a damaged file with text in it has a copy, unless every apply writes it new"):
                copies = [entry for entry in os.listdir(home.state) if entry.startswith(name + ".broken-")]
                assert len(copies) == (1 if text and name not in WRITTEN_NEW else 0), (name, copies)
        with when(f"hub's list of its links holds {text!r}, and Claude calls the gate"):
            write_text(record, text)
            refused = home.hook("claude_code", "PreToolUse", "echo REFUSE_ME").refused
        with then("the gate refuses, and hub made the same list again from its links"):
            assert refused and home.errors() == "" and links() == before
    with and_("the doctor names the copy of the damaged list"):
        copy, = [name for name in os.listdir(home.state) if name.startswith("links.json.broken-")]
        assert read_all(os.path.join(home.state, copy)) == damaged
        assert os.path.join(home.state, copy) in home.step("doctor").stdout
    claude = os.path.join(home.root, ".claude")
    programs = [os.path.join(home.state, name) for name in ("store-key", "with-key")]
    for text, folder, old_copy_deleted in (("", "hub-second", False), (damaged, "hub-third", True)):
        with when(f"an update moves hub to a new folder beside the old one, and the list holds {text!r}"):
            earlier, updated = home.plugin, os.path.join(home.root, "plugin-copy", folder)
            # the old copy had one agent the new copy no longer has
            gone = os.path.join(claude, "agents", "hub-gone_helper.md")
            shutil.copytree(earlier, updated, symlinks=True)
            write_text(os.path.join(earlier, "parts", "gone_helper", "agent.md"), "Gone.")
            os.symlink(os.path.join(earlier, "parts", "gone_helper", "agent.md"), gone)
            # links that only look like hub's: one in a copy elsewhere, one to another part's file
            elsewhere = os.path.join(home.root, "elsewhere", "hub", "parts", "far_helper", "agent.md")
            write_text(elsewhere, "Far.")
            theirs = {os.path.join(claude, "agents", "hub-far_helper.md"): elsewhere,
                      os.path.join(claude, "agents", "hub-my_helper.md"):
                          os.path.join(earlier, "parts", "scout", "agent.md")}
            for path, target in theirs.items():
                os.symlink(target, path)
            in_earlier = [path for path, target in links().items() if target.startswith(earlier + os.sep)]
            assert os.path.join(claude, "agents", "hub-scout.md") in in_earlier
            assert set(programs) <= set(in_earlier), in_earlier
            home.plugin = updated
            write_text(record, text)
        if old_copy_deleted:
            with and_("Claude Code deletes the old copy before a chat runs the new one, and the user has a key stored"):
                shutil.rmtree(earlier)
                assert all(not os.path.exists(path) for path in programs)
                home.write_json(os.path.join(home.env["HUB_FAKE_KEYCHAIN"], "items.json"),
                                {"claude-hub/MADE_UP_TOKEN": "hub1:" + base64.b64encode(b"made-up-value").decode()})
        with when("Claude calls the gate"):
            refused = home.hook("claude_code", "PreToolUse", "echo REFUSE_ME").refused
        if old_copy_deleted:
            with then("a command still gets the key through with-key, and what it prints shows the key hidden"):
                ran = subprocess.run([programs[1], "MADE_UP_TOKEN", "--", "sh", "-c", 'echo "$MADE_UP_TOKEN"'],
                                     cwd=home.work, env=home.env, capture_output=True, text=True, timeout=60)
                assert ran.returncode == 0 and ran.stdout == "[MADE_UP_TOKEN hidden]\n", ran
        with then("every link of hub's points into the new copy and is in the list, and the removed agent's is gone"):
            assert refused and home.errors() == ""
            listed = links()
            for path in in_earlier:
                target = listed.get(path, "")
                assert target.startswith(updated + os.sep) and os.readlink(path) == target and os.path.exists(path), (
                    path, target)
            assert not os.path.lexists(gone)
        with and_("the next apply names none of them as a file hub did not make"):
            assert "not a file hub made" not in home.step("apply").stdout
        with and_("the links that only look like hub's stay, outside the list"):
            for path, target in theirs.items():
                assert os.readlink(path) == target and path not in links()
                os.unlink(path)
        before = links()
    with when("the list is damaged again, the user has a hub- link of their own, and uninstalls hub"):
        mine, agents = os.path.join(home.root, "mine.md"), os.path.join(home.root, ".claude", "agents")
        write_text(mine, "Mine.")
        os.symlink(mine, os.path.join(agents, "hub-mine.md"))
        write_text(record, "")
        home.step("uninstall")
    with then("every link of hub's is gone, and the user's link stays"):
        assert not [path for path in before if os.path.lexists(path)]
        assert os.listdir(agents) == ["hub-mine.md"] and read_all(mine) == "Mine."


def read_all(path):
    with open(path) as handle:
        return handle.read()



# a chat whose working folder is gone, and the doctor's count of the periodic check's errors

FROM_A_REMOVED_FOLDER = 'cd "$1" && rmdir "$1" && shift && exec "$@"'


def send_from_removed_folder(home, event, hook_input, folder):
    """Run the hook as Claude Code does for a chat whose working folder was removed while it ran, such as an agent's
    worktree. The hook process starts in that folder, and the folder is gone before hub reads it."""
    os.makedirs(folder)
    script = os.path.join(home.plugin, "lib", "hub", "dispatch.py")
    process = subprocess.run(["sh", "-c", FROM_A_REMOVED_FOLDER, "sh", folder, sys.executable, "-I", script, event],
                             env=home.env, input=json.dumps(hook_input), capture_output=True, text=True, timeout=60)
    assert process.returncode == 0 and not os.path.exists(folder), process
    return HookResult("claude_code", process)


def test_a_chat_whose_folder_was_removed_gets_every_answer_from_a_copy_an_update_replaced_with_or_without_a_cwd(home):
    with given("hub is installed with the made-up demo_refusal gate, an update replaced this copy, and the newer copy "
               "built the files, so this copy resolves its own parts in memory"):
        home.install(demo_refusal=True)
        write_text(os.path.join(home.plugin, ".orphaned_at"), "1765370777000")
        resolved = home.state_file("resolved.json")
        home.write_json(os.path.join(home.state, "resolved.json"), dict(resolved, signature=None))
        removed = os.path.join(home.root, "work", "removed-worktree")
    with when("Claude sends a command that holds REFUSE_ME from a chat whose worktree was removed"):
        refused = send_from_removed_folder(
            home, "PreToolUse", home.hook_input("claude_code", "PreToolUse", "echo REFUSE_ME", cwd=removed), removed)
    with then("the gate still refuses it, and errors.log stays empty"):
        assert refused.refused and "REFUSE_ME" in refused.reason, refused.process
        assert home.errors() == ""
    with when("the same chat sends it again with no working folder in its hook input"):
        no_cwd = dict(home.hook_input("claude_code", "PreToolUse", "echo REFUSE_ME"), cwd=None)
        again = send_from_removed_folder(home, "PreToolUse", no_cwd, removed)
    with then("the gate refuses that one too, and errors.log still stays empty"):
        assert again.refused and "REFUSE_ME" in again.reason, again.process
        assert home.errors() == ""


def test_the_doctor_counts_the_periodic_checks_errors_under_their_parts_with_their_types_and_none_of_their_text(home):
    with given("hub is installed, and the periodic check logged a failed chat listing for the restart work, a sweep "
               "whose look failed and an alarm store that stayed locked, the way the check writes them"):
        home.install()
        code = ("import sys; sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])\n"
                "from hub import due_work\nimport check_cli\n"
                "due_work.log_failure(due_work.kind_named('restart'), "
                "RuntimeError('the chat listing (claude agents --json) failed'))\n"
                "due_work.log_failure(due_work.kind_named('sweep'), KeyError('hidden row'))\n"
                "check_cli.log_error('alarm', TimeoutError('hidden lock stayed locked'))\n")
        home.run([sys.executable, "-I", "-c", code, os.path.join(home.plugin, "lib"),
                  os.path.join(home.plugin, "parts", "coordinator")])
        assert home.errors().count(" due work ") == 3, home.errors()
    with when("the user runs hub doctor"):
        lines = [line for line in home.step("doctor").stdout.splitlines() if "in the last day" in line]
    with then("the restart work counts under restart and the sweep and the alarm under the coordinator, each with "
              "its error type, and no line of the check counts as hub itself or as an unknown error"):
        assert len(lines) == 1, lines
        assert ("hub's parts failed 3 times in the last day: coordinator 2 (KeyError, TimeoutError), restart 1 "
                "(RuntimeError).") in lines[0], lines
    with and_("none of the errors' own text shows"):
        assert "hidden" not in lines[0] and "chat listing" not in lines[0], lines


def test_the_doctor_names_a_refused_alarm_and_counts_a_reload_with_no_chat_listing_under_restart(home):
    chats = Chats(home)
    try:
        with given("hub is installed, claude agents --json fails, and the alarm store refused an alarm the periodic "
                   "check raised"):
            home.install()
            chats.set_listing([], exit_code=1)
            code = ("import sys; sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])\n"
                    "from hub import alarms\nimport check_cli\n"
                    "check_cli.log_error('alarm', alarms.Refused('hidden action'))\n"
                    "check_cli.start_runs([{'verb': 'reload', 'name': 'GARDEN'}], 'hidden-session')\n")
            checks = [os.path.join(home.plugin, "lib"), os.path.join(home.plugin, "parts", "coordinator")]
        with when("the periodic check starts the reload that GARDEN is due"):
            home.run([sys.executable, "-I", "-c", code, *checks])
            assert home.errors().count(" due work ") == 2, home.errors()
        with and_("the user runs hub doctor"):
            lines = [line for line in home.step("doctor").stdout.splitlines() if "in the last day" in line]
        with then("the refused alarm counts under the coordinator by its own name, and the reload under restart"):
            assert len(lines) == 1, lines
            assert ("hub's parts failed 2 times in the last day: coordinator 1 (Refused), restart 1 "
                    "(RuntimeError).") in lines[0], lines
            assert "hidden" not in lines[0], lines
    finally:
        chats.close()


# a hook call that Claude Code cut at its time limit

WAITS_ON_ITS_FIRST_RUN = """
import os
import time


def handle(event, hook_input, flags, answer):
    runs = os.path.join(flags.state_dir, "gate-runs")
    with open(runs, "a") as handle:
        handle.write("r")
    if os.path.getsize(runs) == 1:
        open(os.path.join(flags.state_dir, "gate-waits"), "w").close()
        time.sleep(60)  # as a part that waits on a busy lock
    answer.refuse("the gate refuses")
"""


def cut_at_the_time_limit(home, hook_input):
    """Run the hook for one call through pre_check.sh, as hooks.json starts it, and stop it while the gate waits, as
    Claude Code stops a hook at its time limit."""
    waits = os.path.join(home.state, "gate-waits")
    script = os.path.join(home.plugin, "lib", "hub", "pre_check.sh")
    process = subprocess.Popen(["sh", script, "PreToolUse"], cwd=home.work, env=home.env,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        process.stdin.write(json.dumps(hook_input))
        process.stdin.close()
        deadline = time.monotonic() + 30
        while not os.path.exists(waits) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert os.path.exists(waits), "the gate never started"
    finally:
        process.kill()
        process.communicate(timeout=10)
    os.unlink(waits)


def test_a_call_cut_at_the_time_limit_leaves_one_line_that_the_doctor_counts_under_the_part_that_ran(home):
    def cut_lines():
        return [line for line in home.errors().splitlines() if "stopped before it finished" in line]

    with given("hub is installed with the made-up gate, which waits on its first run, as a part that waits on a busy "
               "lock"):
        home.install(demo_refusal=True)
        write_text(os.path.join(home.plugin, "parts", "demo_refusal", "handler.py"), WAITS_ON_ITS_FIRST_RUN)
        first = home.hook_input("claude_code", "PreToolUse", "echo hidden words", tool_use_id="call_cut_then_again")
    with when("Claude Code cuts a call at its time limit while the gate waits, and a second copy of hub's hook runs "
              "the same call"):
        cut_at_the_time_limit(home, first)
        again = home.send("claude_code", "PreToolUse", first, errors_expected=True)
    with then("the second copy asks the gate again, which refuses, and errors.log has one line that names the gate, "
              "the event and the cut, and none of the call's words"):
        assert again.refused, again.process
        assert len(cut_lines()) == 1, home.errors()
        assert " dispatch demo_refusal PreToolUse: stopped before it finished" in cut_lines()[0], home.errors()
        assert "hidden" not in home.errors()

    with when("Claude Code cuts another call the same way, no second copy runs it, and the user runs hub doctor "
              "twice"):
        os.unlink(os.path.join(home.state, "gate-runs"))
        cut_at_the_time_limit(home, home.hook_input("claude_code", "PreToolUse", "echo hidden words"))
        doctor = [home.step("doctor").stdout for _ in range(2)]
    with then("the doctor counts both cuts under the gate each time, and errors.log has a line for each cut, once"):
        for output in doctor:
            lines = [line for line in output.splitlines() if "in the last day" in line]
            assert len(lines) == 1, output
            assert "hub's parts failed 2 times in the last day: demo_refusal 2 (stopped before it finished)." in lines[0]
        assert len(cut_lines()) == 2, home.errors()
    with and_("a call that ends as usual leaves no line"):
        home.hook("claude_code", "PreToolUse", "echo REFUSE_ME", errors_expected=True)
        home.step("doctor")
        assert len(cut_lines()) == 2, home.errors()

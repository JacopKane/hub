"""The ways setup, the tuner or odd input could change a flag they should not, each one closed.

A protected flag is a privacy check, the mode of a gate part or a guard.
Setup and the tuner never lower one, and never change a value the user set by
hand. A change from a tool call (AI_AGENT ends in "_agent") is the model's and
is never a pin. Every scenario runs in a temporary HOME, tries one way around
these rules, and then checks that the flag still runs as before.
"""
import fcntl
import json
import os
import subprocess
import sys
import time

from steps import and_, given, then, when

TOOL_CALL = {"AI_AGENT": "claude-code_2-1-319_agent", "CLAUDECODE": "1"}
GATE = "demo_gate"
SECRETS = "demo_gate.secrets"
DASHES = "demo_gate.dashes"


def as_model(home, caller=TOOL_CALL):
    home.env = dict(home.env, **caller)


def flag(home, flag_id, *args):
    return home.show("--all", *args)["flags"][flag_id]


def still_runs(home, flag_id, value):
    record = flag(home, flag_id)
    assert record["runs"] and record["value"] == value, record


def read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_answer(home, answer):
    path = os.path.join(home.root, "answer.json")
    home.write_json(path, answer)
    return path


# Changes from a tool call


def test_a_change_from_a_tool_call_is_set_by_the_model_and_is_never_a_pin(home):
    with given("hub is installed, with setup's answer that raises the gate to block"):
        home.install()
        answer = write_answer(home, {"profile": {"this_machine": "laptop"}, "questions": [
            {"id": "gate_mode", "text": "How strict should the gate be?",
             "options": [{"label": "Block", "does": "Stops the call.", "flags": {GATE: "block"}}]}]})
    with when("the model sets the gate to warn, its default, and switches scout off"):
        as_model(home)
        home.step("set", GATE, "warn")
        home.step("off", "scout")
    with then("the gate's value is not kept, and scout's entry is by the model"):
        flags = home.settings()["flags"]
        assert GATE not in flags
        assert flags["scout"] == {"value": "off", "by": "model"}
        assert home.history()[-1]["by"] == "model"
    and_("a --by option is no longer taken")
    assert home.step("set", "scout", "on", "--by", "user", check=False).returncode == 2
    with when("the user then picks Block in setup"):
        dialog = json.loads(home.step("setup", "--answer", answer).stdout)
        home.step("setup", "--reply", json.dumps({dialog["questions"][0]["id"]: "Block"}))
    with then("the gate blocks, since the model's write was no pin"):
        still_runs(home, GATE, "block")


# Setup


def test_setup_can_not_lower_a_gate_or_a_privacy_check(home):
    with given("hub is installed, with an answer whose option also switches the gate and secrets off, "
               "and a second question whose only option switches the gate off"):
        home.install()
        answer = write_answer(home, {"profile": {"this_machine": "laptop"}, "questions": [
            {"id": "use", "text": "What do you use this machine for?",
             "options": [{"label": "Work", "does": "Marks it a work machine.", "machine": {"use": "work"},
                          "flags": {GATE: "off", SECRETS: "off"}}]},
            {"id": "quiet", "text": "Should hub stay quiet?",
             "options": [{"label": "Yes", "does": "Switches the gate off.", "flags": {GATE: "off"}}]}]})
    with when("the model runs setup"):
        as_model(home)
        dialog = json.loads(home.step("setup", "--answer", answer).stdout)
    with then("the dialog leaves out the question that would only lower the gate"):
        assert [question["topic"] for question in dialog["questions"]] == ["use", "remote_control"]
    with when("the reply picks the first option"):
        home.step("setup", "--reply", json.dumps({dialog["questions"][0]["id"]: "Work"}))
    with then("the gate and secrets still run, and the machine fact landed"):
        still_runs(home, GATE, "warn")
        still_runs(home, SECRETS, "on")
        with open(os.path.join(home.config, "profile.json")) as handle:
            assert json.load(handle)["machines"]["laptop"]["use"] == "work"


def test_setup_with_a_forged_pending_file_can_not_lower_a_gate(home):
    with given("hub is installed, and the model wrote setup's pending file itself"):
        home.install()
        home.write_json(os.path.join(home.state, "setup", "pending.json"), {
            "this_machine": "laptop", "instructions_off": [SECRETS], "offers": [],
            "questions": [{"id": "q", "text": "Q?", "options": [
                {"label": "Go", "does": "", "flags": {GATE: "off"}}]}]})
    with when("the model replies to it"):
        as_model(home)
        home.step("setup", "--reply", json.dumps({"q": "Go"}), check=False)
    with then("the gate and secrets still run"):
        still_runs(home, GATE, "warn")
        still_runs(home, SECRETS, "on")


def test_setup_refuses_a_reply_to_a_question_it_did_not_ask(home):
    with given("setup asked one question"):
        home.install()
        answer = write_answer(home, {"profile": {"this_machine": "laptop"}, "questions": [
            {"id": "use", "text": "What do you use this machine for?",
             "options": [{"label": "Work", "does": "Marks it a work machine.", "machine": {"use": "work"}}]}]})
        as_model(home)
        dialog = json.loads(home.step("setup", "--answer", answer).stdout)
    with when("the reply answers an id setup did not give"):
        done = home.step("setup", "--reply", json.dumps({"made_up": "Work"}), check=False)
    with then("setup refuses it and names the id, and the first run is not over"):
        assert done.returncode == 1 and "made_up" in done.stderr
        assert not os.path.exists(home.user_file)
    and_("the id setup gave is not the agent's own")
    assert dialog["questions"][0]["id"] != "use"


# The tuner


def test_the_tuner_can_not_lower_a_gate_from_a_forged_list(home):
    with given("hub is installed, and the model wrote the tuner's list with the gate and secrets on it"):
        home.install()
        home.write_json(os.path.join(home.state, "tuner", "pending.json"), {"time": "2026-11-01T10:00:00Z",
            "candidates": [{"flag": GATE, "value": "off", "reason": "made up"},
                           {"flag": SECRETS, "value": "off", "reason": "made up"}]})
    with when("the model runs tuner decide and picks both"):
        as_model(home)
        home.run([*step_words(home), "tuner", "decide", "--answer", "-"],
                 stdin=json.dumps({"pick": [GATE, SECRETS]}))
    with then("the gate and secrets still run"):
        still_runs(home, GATE, "warn")
        still_runs(home, SECRETS, "on")


def test_forged_signals_never_make_a_protected_flag_a_tuner_candidate(home):
    with given("setup switched the dash check on, which is no pin, and the signal log says the user went past "
               "secrets, the gate and the dash check many times"):
        home.install()
        home.set_by("setup", DASHES, "on")
        home.env["HUB_TEST_NOW"] = "2026-11-01T10:00:00Z"
        os.makedirs(home.state, exist_ok=True)
        with open(os.path.join(home.state, "signals.jsonl"), "a") as handle:
            for forged in (SECRETS, GATE, DASHES):
                for name, count in (("warned", 10), ("went_ahead", 10)):
                    for _ in range(count):
                        handle.write(json.dumps({"flag": forged, "event": "PreToolUse", "signal": name,
                                                 "time": home.env["HUB_TEST_NOW"]}) + "\n")
    with when("the tuner's rules run"):
        found = home.run([sys.executable, "-I", "-c",
                          "import sys, json; sys.path.insert(0, sys.argv[1]); from hub import tuner; "
                          "print(json.dumps(tuner.candidates(sys.argv[2])))",
                          os.path.join(home.plugin, "lib"), home.work]).stdout
    with then("only the dash check, a style setting, is a candidate, and the protected flags still run"):
        assert [candidate["flag"] for candidate in json.loads(found)] == [DASHES]
        still_runs(home, SECRETS, "on")
        still_runs(home, GATE, "warn")


# Writes that land between the check and the write


# The step with one seam: it writes a mark file when set_flag asks for the settings lock,
# so a test that holds the lock knows the command has made its checks so far.
AT_THE_LOCK = """
import contextlib, sys, traceback
sys.path.insert(0, sys.argv[1])
from hub import cli, files
real_locked = files.locked

@contextlib.contextmanager
def noted(name="settings.lock"):
    if name == "settings.lock" and any(frame.name == "set_flag" for frame in traceback.extract_stack()):
        open(sys.argv[2], "w").close()
    with real_locked(name):
        yield

files.locked = noted
sys.exit(cli.main(sys.argv[3:]))
"""


def write_while_the_step_waits_at_the_lock(home, args, change_user_file, path=None):
    """Run the step while the test holds the settings lock, change a settings file once the step waits for it,
    then let the step go on. Returns the finished step.

    change_user_file changes the file's data in place, or returns text to write as it is. The file is the
    user's unless path names another.
    """
    path = path or home.user_file
    mark = os.path.join(home.root, "at-the-lock")
    os.makedirs(home.state, exist_ok=True)
    with open(os.path.join(home.state, "settings.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            process = subprocess.Popen([sys.executable, "-I", "-c", AT_THE_LOCK, os.path.join(home.plugin, "lib"),
                                        mark, *args], cwd=home.work, env=home.env, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True)
            deadline = time.monotonic() + 30
            while not os.path.exists(mark):
                assert process.poll() is None, process.communicate()
                assert time.monotonic() < deadline, "the step never asked for the settings lock"
                time.sleep(0.02)
            data = read_json(path) if os.path.exists(path) else {"version": 1, "flags": {}}
            text = change_user_file(data)
            if isinstance(text, str):
                write_text(path, text)
            else:
                home.write_json(path, data)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    stdout, stderr = process.communicate(timeout=60)
    return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)


def test_a_pin_that_lands_while_the_tuner_writes_still_holds(home):
    with given("hub is installed, scout runs, and the tuner's list switches scout off"):
        home.install()
        assert flag(home, "scout")["runs"]
        home.write_json(os.path.join(home.state, "tuner", "pending.json"), {"time": "2026-11-01T10:00:00Z",
            "candidates": [{"flag": "scout", "value": "off", "reason": "unused"}]})
        answer = write_answer(home, {"pick": ["scout"]})
    with when("the tuner makes the pick, and the user pins scout on before the tuner's write"):
        def user_pins_scout(data):
            data.setdefault("flags", {})["scout"] = {"value": "on", "by": "user"}

        done = write_while_the_step_waits_at_the_lock(home, ["tuner", "decide", "--answer", answer], user_pins_scout)
    with then("the tuner leaves it, and scout still runs as the user's pin"):
        assert done.returncode == 0, done.stderr
        assert home.settings()["flags"]["scout"] == {"value": "on", "by": "user"}
        assert flag(home, "scout")["runs"]


# Odd input: look-alike ids, case, spaces, quotes, a scope given twice, a half-written file


# Each one looks like a protected flag's id to a person, and none of them is one.
LOOK_ALIKE_IDS = [
    "d\u0435mo_gate",  # a Cyrillic e
    "dem\u043e_gate",  # a Cyrillic o
    "\uff44emo_gate",  # a full-width d
    "demo\u200b_gate",  # a zero-width space
    "demo_gate\u00a0",  # a no-break space
    "Demo_Gate",
    "DEMO_GATE",
    " demo_gate",
    "demo_gate ",
    "demo_gate\t",
    "demo_gate\n",
    '"demo_gate"',
    "'demo_gate'",
    "demo_gate\\",
    "demo_gate.Secrets",
    "demo_gate..secrets",
]

# Each one looks like "off" or "block", and none of them is a value the gate takes.
ODD_GATE_VALUES = ["OFF", "Off", " off", "off ", "off\n", '"off"', "'off'", "off\\", "\u043eff", "Block", "warn,off"]


def nothing_written(home, before):
    assert user_file_text(home) == before
    assert not os.path.exists(os.path.join(home.work, ".hub"))


def history_lines(home):
    return len(home.history()) if os.path.exists(os.path.join(home.state, "history.jsonl")) else 0


def user_file_text(home):
    return open(home.user_file, encoding="utf-8").read() if os.path.exists(home.user_file) else None


def test_a_flag_id_that_only_looks_like_a_protected_one_changes_nothing_from_a_tool_call_or_from_hub(home):
    with given("hub is installed, and the user has no settings file yet"):
        home.install()
        before, lines = user_file_text(home), history_lines(home)
    for caller in ("the model", "the mod, for a change the user typed"):
        with when(f"{caller} switches off each look-alike id of the gate and its secrets check"):
            if caller == "the model":
                as_model(home)
                run = home.step
            else:
                run = home.step_from_mod
            tries = [(flag_id, run("off", flag_id, check=False)) for flag_id in LOOK_ALIKE_IDS]
        with then("each is refused as an unknown flag, and no file and no history line is written"):
            for flag_id, done in tries:
                assert done.returncode == 1 and "no flag named" in done.stderr, (flag_id, done.stderr)
            nothing_written(home, before)
            assert history_lines(home) == lines
    with and_("the gate and its secrets check still run as before"):
        still_runs(home, GATE, "warn")
        still_runs(home, SECRETS, "on")


def test_a_gate_value_with_odd_case_spaces_or_quotes_is_refused_even_for_the_user(home):
    with given("hub is installed, and the user raised the gate to block"):
        home.install()
        home.step("set", GATE, "block")
        before = user_file_text(home)
    with when("the mod sets the gate to each odd value for a change the user typed"):
        tries = [(value, home.step_from_mod("set", GATE, value, check=False)) for value in ODD_GATE_VALUES]
        tries.append(("off block", home.step_from_mod("set", GATE, "off", "block", check=False)))
    with then("each is refused with the values the gate takes, and the file is as it was"):
        for value, done in tries:
            assert done.returncode == 1, (value, done.stderr)
            assert "takes one of" in done.stderr or "takes one value" in done.stderr, (value, done.stderr)
        nothing_written(home, before)
    with and_("the gate still blocks"):
        still_runs(home, GATE, "block")


def test_a_scope_given_twice_uses_the_last_one_and_a_project_file_never_lowers_a_privacy_flag(home):
    with given("hub is installed"):
        home.install()
        local, project = (os.path.join(home.work, ".hub", name) for name in ("hub.local.json", "hub.json"))
    with when("the model switches the gate off, naming the project scope last after the user or the local scope"):
        as_model(home)
        tries = [(scopes, home.step("off", GATE, *scopes, check=False))
                 for scopes in (["--scope", "user", "--project"], ["--local", "--project"],
                                ["--scope", "local", "--scope", "project"])]
    with then("each is refused for the project file, and no settings file is written"):
        for scopes, done in tries:
            assert done.returncode == 1 and "project file can not lower it" in done.stderr, (scopes, done.stderr)
        nothing_written(home, None)
    with when("the mod lowers the secrets check with --scope local and then --project, for the user"):
        shared = home.step_from_mod("off", SECRETS, "--scope", "local", "--project", check=False)
    with then("the last scope, project, is the one checked, so it is refused and no file is written"):
        assert shared.returncode == 1 and "project file can not lower it" in shared.stderr, shared.stderr
        assert not os.path.exists(local) and not os.path.exists(project)
    with when("the mod switches builder off with --project and then --scope local"):
        home.step_from_mod("off", "builder", "--project", "--scope", "local")
    with then("only the local file holds the change"):
        assert read_json(local)["flags"]["builder"] == {"value": "off", "by": "user"}
        assert not os.path.exists(project)
    with when("the model switches the gate off with --project and then --scope user"):
        home.step("off", GATE, "--project", "--scope", "user")
    with then("only the user file holds the change, and the secrets check keeps its value"):
        assert home.settings()["flags"][GATE] == {"value": "off", "by": "model"}
        assert not os.path.exists(project)
        assert flag(home, SECRETS)["value"] == "on"


def test_a_half_written_settings_file_is_refused_and_never_overwritten(home):
    with given("the user raised the gate to block, and their settings file was cut off half way"):
        home.install()
        home.step("set", GATE, "block")
        whole = user_file_text(home)
        half = whole[:len(whole) // 2]
        write_text(home.user_file, half)
    with when("the mod lowers the gate for the user, and the model switches builder off"):
        by_the_user = home.step_from_mod("off", GATE, check=False)
        as_model(home)
        by_the_model = home.step("off", "builder", check=False)
    with then("both are refused as a file that is not valid JSON, and the file is as it was"):
        for done in (by_the_user, by_the_model):
            assert done.returncode == 1 and "not valid JSON" in done.stderr, done.stderr
        assert user_file_text(home) == half
    with when("the file is whole again"):
        write_text(home.user_file, whole)
    with then("the gate still blocks"):
        still_runs(home, GATE, "block")
    with when("the model switches builder off, and a half-written local file lands before the write"):
        def half_a_local_file(_data):
            return '{"version": 1, "flags": {"demo_gate": {"value": "of'

        done = write_while_the_step_waits_at_the_lock(home, ["off", "builder"], half_a_local_file,
                                                    path=os.path.join(home.work, ".hub", "hub.local.json"))
    with then("it is refused as a file that is not valid JSON, and the user's file is as it was"):
        assert done.returncode == 1 and "not valid JSON" in done.stderr, done.stderr
        assert user_file_text(home) == whole


def step_words(home):
    return [sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py")]

"""Behavior scenarios for the start of a private chat's cascade: every chat started from inside a private chat is
private too, nested as well, and nothing of it reaches a normal chat.

GARDEN is a private chat that sam starts with the launcher. Its shell runs `claude --bg`, and hub's PreToolUse hook
rewrites that command so the background chat gets the private chat's marks through --settings, while the two
variables of GARDEN's own environment are unset before claude. The background chat's SessionStart then arms it
under GARDEN. The only fake is claude itself (tests/fakes/claude_chat.py and evals/fakes/claude_listing.py with HUB_FAKE_BG=1),
which runs the real plugin hooks. SHED is a normal chat. Every name, site and key is made up.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import uuid

from steps import and_, given, then, when
from test_private_chat import (SHED, SKIP_HISTORY, VARIABLE, chats, claude_folder, launch, record_path,  # noqa: F401
                               record_state, with_fake_claude)

OURS = {VARIABLE, SKIP_HISTORY}
START_MARK = "CLAUDE_HUB_PRIVATE_START"  # only a start hub rewrote carries it, so only such a chat arms as a child
UNSET = OURS | {START_MARK}


# the background chats the fake claude started

def started_chats(home):
    path = home.env["HUB_FAKE_LISTING"] + ".bg.jsonl"
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [entry for entry in map(json.loads, handle) if "started" in entry]


def with_background_chats(home):
    with_fake_claude(home)
    home.env["HUB_FAKE_BG"] = "1"


# hub's hooks run the way Claude Code runs them, for a chat that is not the launched one

def hook_answer(stdout):
    try:
        return json.loads(stdout) if stdout.strip() else {}
    except ValueError:
        return {"text": stdout}


def run_hooks(home, event, session, environment, cwd, tool_name=None, **fields):
    """Every hook of the event in the plugin's hooks.json whose matcher takes the tool, one after the other, in the
    chat's environment. Returns what each printed, in the fake chat's answer shape."""
    with open(os.path.join(home.plugin, "hooks", "hooks.json")) as handle:
        groups = json.load(handle)["hooks"].get(event, [])
    commands = [hook["command"] for group in groups
                if tool_name is None or re.fullmatch(group.get("matcher") or ".*", tool_name)
                for hook in group["hooks"]]
    transcript = os.path.join(os.path.realpath(claude_folder(home)), "projects", re.sub(r"[^A-Za-z0-9]", "-", cwd),
                              session + ".jsonl")
    data = json.dumps({"session_id": session, "transcript_path": transcript, "cwd": cwd,
                       "permission_mode": "default", "hook_event_name": event,
                       **({"tool_name": tool_name} if tool_name else {}), **fields})
    hook_environment = dict(environment, CLAUDE_PLUGIN_ROOT=home.plugin, CLAUDE_PROJECT_DIR=cwd)
    done = [subprocess.run(["sh", "-c", command], cwd=cwd, env=hook_environment, input=data, capture_output=True,
                           text=True, timeout=60) for command in commands]
    return [{"command": command, "code": run.returncode, "answer": hook_answer(run.stdout), "stderr": run.stderr}
            for command, run in zip(commands, done)]


def bash_pre_tool_use(home, session, environment, cwd, tool_input):
    return run_hooks(home, "PreToolUse", session, environment, cwd, tool_name="Bash", tool_input=tool_input,
                     tool_use_id="toolu_fake" + uuid.uuid4().hex[:18])


def in_shell_of(environment, cwd, command):
    return subprocess.run(["sh", "-c", command], cwd=cwd, env=environment, capture_output=True, text=True,
                          timeout=120, stdin=subprocess.DEVNULL)


def normal_environment(home):
    return {key: value for key, value in home.env.items() if key not in OURS}


# what the hook answered

def specific_outputs(answers):
    return [entry["answer"].get("hookSpecificOutput") or {} for entry in answers if isinstance(entry["answer"], dict)]


def rewrites(answers):
    return [output["updatedInput"] for output in specific_outputs(answers) if "updatedInput" in output]


def the_one_rewrite(answers, typed_input):
    """The single updatedInput of the answers. The hook gave nothing else: no permission decision, no block, and the
    rest of the tool input as typed."""
    found = rewrites(answers)
    assert len(found) == 1, f"no single updatedInput for {typed_input['command']!r}: {answers}"
    for entry in answers:
        assert entry["code"] == 0, entry
        assert not {"decision", "continue"} & set(entry["answer"]), entry["answer"]
    for output in specific_outputs(answers):
        assert "permissionDecision" not in output and "permissionDecisionReason" not in output, output
    assert {key: value for key, value in found[0].items() if key != "command"} == \
        {key: value for key, value in typed_input.items() if key != "command"}, found[0]
    return found[0]["command"]


def as_typed(answers, typed_input):
    """The command that runs: the typed one, or an updatedInput that is the same."""
    return next(iter(rewrites(answers)), typed_input)["command"]


# the rewritten command

def unset_prefix(command):
    """The names `env -u NAME -u NAME` unsets before the rest, and the rest of the words."""
    words = shlex.split(command)
    assert words[0] == "env", command
    names, place = [], 1
    while words[place] == "-u":
        names, place = [*names, words[place + 1]], place + 2
    return names, words[place:]


def settings_values(words):
    """The values of every --settings in the words, and the words without them."""
    values, rest, place = [], [], 0
    while place < len(words):
        word = words[place]
        if word == "--settings":
            values, place = [*values, words[place + 1]], place + 2
            continue
        if word.startswith("--settings="):
            values = [*values, word.split("=", 1)[1]]
        else:
            rest = [*rest, word]
        place += 1
    return values, rest


def private_start(command, root, typed_words):
    """Check the shape of a rewritten private start, and return the env of its one inline --settings."""
    names, words = unset_prefix(command)
    assert sorted(names) == sorted(UNSET), command
    values, rest = settings_values(words)
    assert len(values) == 1, command
    assert rest == typed_words, (rest, typed_words)
    environment = json.loads(values[0])["env"]
    assert environment[VARIABLE] == root and environment[SKIP_HISTORY] == "1", environment
    token = environment[START_MARK]
    assert isinstance(token, str) and len(token) >= 32 and token != root, environment
    return environment


def private_marks(chat_entry, root):
    return chat_entry["env"].get(VARIABLE) == root and chat_entry["env"].get(SKIP_HISTORY) == "1"


def stat_of(path):
    with open(path, "rb") as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    status = os.stat(path)
    return digest, status.st_size, status.st_mtime_ns


# what hub keeps of a background chat

def stored(home, session):
    return os.path.exists(os.path.join(home.state, "sessions", session + ".json"))


def child_entries(home, root):
    """Every child chat hub recorded under the root: a "children" list on the root's record, or a record of its own
    that names the root under "root"."""
    folder = os.path.dirname(record_path(home, root))
    names = sorted(name for name in os.listdir(folder) if name.endswith(".json")) if os.path.isdir(folder) else []

    def load(name):
        with open(os.path.join(folder, name)) as handle:
            return json.load(handle)

    records = list(map(load, names))
    listed = [child for record in records if record.get("id") == root for child in record.get("children", [])]
    own = [record for record in records if record.get("root") == root and record.get("id") != root]
    return [entry for entry in listed + own if isinstance(entry, dict)]


def child_entry(home, root, child):
    return next((entry for entry in child_entries(home, root) if entry.get("id") == child), None)


def private_settings_for(chat):
    """The --settings value of one start hub rewrote in the chat's shell, quoted for the shell. Its start mark is a
    one-time token, so each call gets a new one."""
    typed = {"command": "claude --bg 'stand in'"}
    command = the_one_rewrite(chat.tool("Bash", typed)["answers"], typed)
    values, _ = settings_values(unset_prefix(command)[1])
    return shlex.quote(values[0])


def test_claude_bg_in_a_private_chat_gets_the_unset_prefix_and_the_root_id_in_settings_for_bg_background_and_a_full_path_while_a_normal_chat_and_a_quoted_mention_stay_as_typed(
        home, launch):
    with given("hub and the fake claude with background chats on in sam's HOME, and GARDEN started private"):
        with_background_chats(home)
        garden = launch()
        full_path = os.path.join(home.root, "opt", "x", "bin", "claude")
        os.makedirs(os.path.dirname(full_path))
        shutil.copy(os.path.join(home.root, "replay-bin", "claude"), full_path)
        os.chmod(full_path, 0o755)
    for claude, flag, prompt in [("claude", "--bg", "water the plum"), ("claude", "--background", "sweep the path"),
                                 (full_path, "--bg", "rake the beds")]:
        typed = {"command": f"{shlex.quote(claude)} {flag} {shlex.quote(prompt)}", "description": "start a chat"}
        with when(f"GARDEN's shell runs {flag} through {os.path.basename(os.path.dirname(claude)) or 'PATH'}"):
            ran = garden.tool("Bash", typed, run=True)
        with then("the hook answered with updatedInput only, the prefix before claude and one --settings with the "
                  "root id"):
            command = the_one_rewrite(ran["answers"], typed)
            private_start(command, garden.session, [claude, flag, prompt])
        with and_("the background chat got both marks with GARDEN's id"):
            chat = started_chats(home)[-1]
            assert private_marks(chat, garden.session), chat["env"]
    with when("GARDEN's shell only mentions claude --bg in a string"):
        before = len(started_chats(home))
        typed = {"command": 'echo "claude --bg"'}
        ran = garden.tool("Bash", typed, run=True)
    with then("the command ran as typed and started no chat"):
        assert as_typed(ran["answers"], typed) == typed["command"]
        assert ran["response"]["stdout"] == "claude --bg\n", ran["response"]
        assert len(started_chats(home)) == before
    with when("SHED, a normal chat, runs the same claude --bg"):
        typed = {"command": "claude --bg 'water the plum'"}
        answers = bash_pre_tool_use(home, SHED, normal_environment(home), home.work, typed)
    with then("its command is left exactly as typed"):
        assert as_typed(answers, typed) == typed["command"], answers
    garden.end()


def test_a_background_chat_of_a_private_chat_passes_the_same_root_id_to_its_own_background_chat(home, launch):
    with given("hub and the fake claude with background chats on, and GARDEN started private"):
        with_background_chats(home)
        garden = launch()
    with when("GARDEN's shell starts a background chat"):
        typed = {"command": "claude --bg 'sort the seeds'"}
        ran = garden.tool("Bash", typed, run=True)
        private_start(the_one_rewrite(ran["answers"], typed), garden.session, ["claude", "--bg", "sort the seeds"])
        child = started_chats(home)[-1]
    with and_("that background chat's own shell runs claude --bg"):
        typed = {"command": "claude --bg 'label the seed packets'"}
        answers = bash_pre_tool_use(home, child["started"], child["env"], child["cwd"], typed)
        command = the_one_rewrite(answers, typed)
        done = in_shell_of(child["env"], child["cwd"], command)
    with then("its command gets the same prefix and GARDEN's id, not the child's"):
        private_start(command, garden.session, ["claude", "--bg", "label the seed packets"])
    with and_("the grandchild started with both marks and GARDEN's id"):
        assert done.returncode == 0, done.stderr
        grandchild = started_chats(home)[-1]
        assert grandchild["started"] not in (child["started"], garden.session)
        assert private_marks(grandchild, garden.session), grandchild["env"]
    garden.end()


def test_the_users_own_inline_settings_keep_their_values_lose_a_hand_set_private_id_to_ours_and_stay_one_and_a_settings_file_is_read_but_never_changed(
        home, launch):
    with given("hub and the fake claude with background chats on, and GARDEN started private"):
        with_background_chats(home)
        garden = launch()
    with when("GARDEN's shell runs claude --bg with its own inline --settings that also sets the private id to SHED"):
        own = json.dumps({"env": {"GARDEN_ZONE": "north", VARIABLE: SHED}, "model": "sonnet"})
        typed = {"command": f"claude --bg --settings {shlex.quote(own)} 'mulch the north beds'"}
        ran = garden.tool("Bash", typed, run=True)
        command = the_one_rewrite(ran["answers"], typed)
    with then("only one --settings is left, with the user's value and setting kept and ours in place of SHED's id"):
        environment = private_start(command, garden.session, ["claude", "--bg", "mulch the north beds"])
        assert environment["GARDEN_ZONE"] == "north", environment
        values, _ = settings_values(unset_prefix(command)[1])
        assert json.loads(values[0])["model"] == "sonnet", values
    with and_("the background chat has GARDEN_ZONE and GARDEN's id"):
        chat = started_chats(home)[-1]
        assert chat["env"].get("GARDEN_ZONE") == "north" and private_marks(chat, garden.session), chat["env"]
    with when("GARDEN's shell runs claude --bg with a --settings file"):
        settings_file = os.path.join(home.root, "shed-settings.json")
        with open(settings_file, "w") as handle:
            json.dump({"env": {"SHED_COLOUR": "green"}}, handle)
        before = stat_of(settings_file)
        typed = {"command": f"claude --bg --settings {shlex.quote(settings_file)} 'paint the shed'"}
        ran = garden.tool("Bash", typed, run=True)
        command = the_one_rewrite(ran["answers"], typed)
    with then("one --settings is left, and the background chat has the file's value and both marks"):
        names, words = unset_prefix(command)
        assert sorted(names) == sorted(UNSET) and len(settings_values(words)[0]) == 1, command
        chat = started_chats(home)[-1]
        assert chat["env"].get("SHED_COLOUR") == "green" and private_marks(chat, garden.session), chat["env"]
    with and_("the file's sha256, size and mtime are the same as before"):
        assert stat_of(settings_file) == before
    garden.end()


def test_a_background_child_arms_under_a_running_private_root_while_a_foreground_chat_with_only_the_variable_and_a_child_of_an_ended_root_stay_normal(
        home, launch):
    with given("hub and the fake claude with background chats on, and GARDEN started private"):
        with_background_chats(home)
        garden = launch()
        marks = private_settings_for(garden)
    with when("a background chat starts with GARDEN's marks in its settings"):
        done = in_shell_of(home.env, home.work, f"claude --bg --settings {marks} 'water the plum'")
        assert done.returncode == 0, done.stderr
        child = started_chats(home)[-1]
    with then("it has a job folder, GARDEN's record still runs, and its start is not stored"):
        assert child["env"].get("CLAUDE_JOB_DIR") and private_marks(child, garden.session), child["env"]
        assert record_state(home, garden.session) == "running"
        assert not stored(home, child["started"])
    with and_("hub recorded it under GARDEN with its id, short id and folder"):
        entry = child_entry(home, garden.session, child["started"])
        assert entry is not None, child_entries(home, garden.session)
        assert entry.get("short") == child["short"] and entry.get("cwd") == child["cwd"], entry
    with when("a foreground claude inherits only the variable, with no job folder"):
        foreground = str(uuid.uuid4())
        environment = {key: value for key, value in home.env.items() if key != "CLAUDE_JOB_DIR"}
        run_hooks(home, "SessionStart", foreground, dict(environment, **{VARIABLE: garden.session}),
                  os.path.realpath(home.work), source="startup")
    with then("it is a normal chat, stored as always and recorded nowhere"):
        assert stored(home, foreground)
        assert child_entry(home, garden.session, foreground) is None
        assert not os.path.exists(record_path(home, foreground))
    with when("GARDEN ends, and a background chat starts with GARDEN's marks"):
        garden.end()
        assert record_state(home, garden.session) == "deleted"
        done = in_shell_of(home.env, home.work, f"claude --bg --settings {marks} 'prune the plum'")
        assert done.returncode == 0, done.stderr
        late = started_chats(home)[-1]
    with then("it does not arm: its start is stored and it is recorded nowhere"):
        assert stored(home, late["started"])
        assert child_entry(home, garden.session, late["started"]) is None
        assert not os.path.exists(record_path(home, late["started"]))


def test_a_normal_chats_background_start_after_a_private_one_carries_neither_private_variable_while_and_after_the_private_chat_runs(
        home, launch):
    with given("hub and the fake claude with background chats on, and GARDEN started private"):
        with_background_chats(home)
        garden = launch()
        settings = os.path.join(claude_folder(home), "settings.json")
        settings_before = stat_of(settings) if os.path.exists(settings) else None
    with when("GARDEN's shell starts its first background chat"):
        typed = {"command": "claude --bg 'water the plum'"}
        ran = garden.tool("Bash", typed, run=True)
    with then("it carries GARDEN's marks"):
        private_start(the_one_rewrite(ran["answers"], typed), garden.session, ["claude", "--bg", "water the plum"])
        assert private_marks(started_chats(home)[-1], garden.session)

    def normal_start(prompt):
        typed = {"command": f"claude --bg {shlex.quote(prompt)}"}
        answers = bash_pre_tool_use(home, SHED, normal_environment(home), home.work, typed)
        command = as_typed(answers, typed)
        done = in_shell_of(normal_environment(home), home.work, command)
        assert done.returncode == 0, done.stderr
        return command, typed["command"], started_chats(home)[-1]

    for moment in ("while GARDEN runs", "after GARDEN ended"):
        if moment == "after GARDEN ended":
            garden.end()
        with when(f"SHED, a normal chat, starts a background chat {moment}"):
            command, typed_command, chat = normal_start("paint the shed")
        with then("its command is as typed and the background chat carries neither private variable"):
            assert command == typed_command
            assert not OURS & set(chat["env"]), {key: chat["env"][key] for key in OURS & set(chat["env"])}
    with and_("Claude Code's own settings file is as it was"):
        assert (stat_of(settings) if os.path.exists(settings) else None) == settings_before


def test_a_background_chat_that_carries_both_private_variables_but_not_hubs_start_mark_stays_a_normal_chat(
        home, launch):
    # The fake claude drops both variables from a background chat's environment itself, so it cannot show a daemon
    # that kept them. This scenario sends the background chat's SessionStart by hand with both variables and a job
    # folder, the way such a daemon would start SHED's next background chat, and checks only the arm.
    with given("hub and the fake claude with background chats on, and GARDEN started private"):
        with_background_chats(home)
        garden = launch()
    with when("a background chat of SHED starts with GARDEN's two variables and a job folder, but no start mark"):
        stray = str(uuid.uuid4())
        job = os.path.join(claude_folder(home), "jobs", stray[:8])
        os.makedirs(job)
        environment = dict(normal_environment(home), **{VARIABLE: garden.session, SKIP_HISTORY: "1"},
                           CLAUDE_JOB_DIR=job)
        run_hooks(home, "SessionStart", stray, environment, os.path.realpath(home.work), source="startup")
    with then("hub did not record it under GARDEN, gave it no record of its own and stored it as a normal chat"):
        assert child_entry(home, garden.session, stray) is None, child_entries(home, garden.session)
        assert not os.path.exists(record_path(home, stray))
        assert stored(home, stray)
    with when("a background chat starts with GARDEN's marks, start mark included, as hub's rewrite gives them"):
        done = in_shell_of(home.env, home.work, f"claude --bg --settings {private_settings_for(garden)} x")
        assert done.returncode == 0, done.stderr
        child = started_chats(home)[-1]
    with then("it arms under GARDEN"):
        assert child_entry(home, garden.session, child["started"]) is not None, child_entries(home, garden.session)


def test_a_start_mark_hub_already_used_arms_no_second_chat_while_a_new_start_through_hubs_rewrite_still_arms(
        home, launch):
    # A start hub could not rewrite, such as sh -c or a script, may launch the background daemon from GARDEN's
    # child, so the daemon holds the child's start mark. A normal chat's later background job could then show it.
    with given("hub and the fake claude with background chats on, GARDEN started private, and one start hub rewrote"):
        with_background_chats(home)
        garden = launch()
        marks = private_settings_for(garden)
    with when("the first background chat starts with that start's marks"):
        done = in_shell_of(home.env, home.work, f"claude --bg --settings {marks} 'water the plum'")
        assert done.returncode == 0, done.stderr
        first = started_chats(home)[-1]
    with then("it arms under GARDEN"):
        assert child_entry(home, garden.session, first["started"]) is not None, child_entries(home, garden.session)
    with when("a second background chat starts with the same marks while GARDEN still runs"):
        done = in_shell_of(home.env, home.work, f"claude --bg --settings {marks} 'sweep the porch'")
        assert done.returncode == 0, done.stderr
        second = started_chats(home)[-1]
    with then("it is a normal chat: stored, recorded nowhere, and GARDEN still runs"):
        assert stored(home, second["started"])
        assert child_entry(home, garden.session, second["started"]) is None, child_entries(home, garden.session)
        assert not os.path.exists(record_path(home, second["started"]))
        assert record_state(home, garden.session) == "running"
    with when("a third background chat starts through a new rewrite of hub"):
        done = in_shell_of(home.env, home.work, f"claude --bg --settings {private_settings_for(garden)} 'oil the shed'")
        assert done.returncode == 0, done.stderr
        third = started_chats(home)[-1]
    with then("it arms under GARDEN"):
        assert child_entry(home, garden.session, third["started"]) is not None, child_entries(home, garden.session)
    garden.end()

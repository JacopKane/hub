"""Sub-hubs for the coordinator chat: a domain on each topic, and the user's stop that takes the chats back.

The coordinator runs the real switch step in a temporary HOME, with the fake chat listing as the only seam.
These scenarios prove the topic list, dispose and the lines hub prints. They do not prove how HUB judges
when a sub-hub helps, which the eval cases score with the real model.
"""
import calendar
import json
import os
import re
import shutil
import subprocess
import sys
import time

import pytest

import chats as chats_module
from chats import Chats
from steps import and_, given, then, when
from test_no_idle import (at, dispose, held, hub_coordinates, idle, idle_notice, listing, message_from, prompt,
                          send, step, stop_line, sweep_line, turn_end)

GARDEN_TWIN = "00000000-0000-4000-8000-0000000000d1"
# Without its own session id, a test chat uses its name as one. Dispose would then take the name for a session id
# and never look it up.
SUBHUB_SESSIONS = {"SHED": "00000000-0000-4000-8000-0000000000d2", "PORCH": "00000000-0000-4000-8000-0000000000d3",
                   "GARDEN": "00000000-0000-4000-8000-0000000000d4"}
HUB_CHATS = ("SHED", "PORCH", "LOBBY", "GARDEN")


@pytest.fixture
def chats(home, monkeypatch):
    for name, session in SUBHUB_SESSIONS.items():
        monkeypatch.setitem(chats_module.SESSIONS, name, session)
    chats = Chats(home)
    yield chats
    chats.close()


def topics(home):
    return home.step("topics").stdout.splitlines()


def ended(home, form, name, chats):
    path = os.path.join(home.plugin, "parts", "subhub", "text", "subhub_ended.md")
    with open(path, encoding="utf-8") as handle:
        table = dict(line.split("=", 1) for line in handle.read().splitlines() if "=" in line)
    return table[form].format(name=name, chats=chats)


def in_garden(home, *names):
    for name in names:
        home.step("topics", "open", name, "--domain", "GARDEN")


def in_chat(home, chat, *args):
    code, out, err = chat.run(["python3", os.path.join(home.plugin, "lib", "hub_switch.py"), *args])
    assert code == 0, out + err
    return out


def live_subhub(home, chats, name):
    """A live chat whose record holds the sub-hub mark. chats subhub writes that mark once the record exists."""
    chat = chats.start(name, title=name, live=True, commands=True)
    path = os.path.join(home.state, "sessions", chat.session + ".json")
    with open(path, encoding="utf-8") as handle:
        record = json.load(handle)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(dict(record, subhub=name), handle)
    return chat


def in_subhub(home, chats, chat, event, **extra):
    """Sends one hook event from inside the sub-hub's own process and returns the context it gave the chat."""
    code, out, err = chat.hook(event, chats.input(chat.name, event, **extra))
    assert code == 0 and home.errors() == "", err + home.errors()
    return json.loads(out).get("hookSpecificOutput", {}).get("additionalContext", "") if out.strip() else ""


def loads_skill(home, chats, chat, skill):
    in_subhub(home, chats, chat, "PostToolUse", tool_name="Skill", tool_input={"skill": skill},
              tool_response={"success": True})


def subhub_line(home, file_name, **values):
    path = os.path.join(home.plugin, "parts", "subhub", "text", file_name)
    with open(path, encoding="utf-8") as handle:
        return handle.read().strip().replace("{{step}}", step(home)).format(**values)


def named_in(result, *names):
    """Whether the prompt's reminder names exactly these chats of HUB's."""
    return {name for name in HUB_CHATS if f"{name} (session" in result.context} == set(names)


def test_any_topic_gets_a_domain_that_stays_until_cleared_and_an_old_list_still_reads(home, chats):
    with given("HUB coordinates, and an older topic list that has no domains"):
        hub_coordinates(home, chats)
        home.step("topics", "open", "LOBBY")
    with when("HUB puts SHED and PORCH in GARDEN, and opens SHED again with no domain"):
        in_garden(home, "SHED", "PORCH")
        again = home.step("topics", "open", "SHED").stdout.strip()
    with then("topics prints both in GARDEN, LOBBY with none, and SHED kept its domain"):
        assert topics(home) == ["🟦 LOBBY", "🟩 SHED, in GARDEN", "🟧 PORCH, in GARDEN"]
        assert again == "🟩 SHED, in GARDEN"
    with when("HUB takes PORCH back with --domain none"):
        back = home.step("topics", "open", "PORCH", "--domain", "none").stdout.strip()
    with then("PORCH has no domain again, and SHED is still in GARDEN"):
        assert back == "🟧 PORCH"
        assert topics(home) == ["🟦 LOBBY", "🟩 SHED, in GARDEN", "🟧 PORCH"]
    with when("a domain name is empty"):
        empty = home.step("topics", "open", "SHED", "--domain", " ", check=False)
    with then("the step refuses it and SHED keeps GARDEN"):
        assert empty.returncode == 2 and "domain" in empty.stderr
        assert topics(home)[1] == "🟩 SHED, in GARDEN"


def test_stop_garden_gives_the_chats_back_even_when_the_close_is_refused_or_only_asked(home, chats):
    with given("HUB coordinates with restart off, and SHED and PORCH are in GARDEN"):
        hub_coordinates(home, chats, restart=False)
        home.step("off", "restart")
        listing(chats, idle(chats, "SHED"), idle(chats, "PORCH"), idle(chats, "GARDEN", kind="background"))
        prompt(chats)
        send(chats, "GARDEN")
        in_garden(home, "SHED", "PORCH")
    with when("the user says stop GARDEN, and the dispose is refused because restart is off"):
        refused = dispose(home, "GARDEN")
    with then("the close is refused, the topics already have no domain, and the line says GARDEN was not closed"):
        assert refused.returncode == 1 and "restart" in refused.stderr
        assert topics(home) == ["🟦 SHED", "🟩 PORCH"]
        assert refused.stdout.strip() == ended(home, "refused", "GARDEN", "SHED and PORCH")
    with when("GARDEN takes the chats again, and a second live chat is also named GARDEN"):
        in_garden(home, "SHED", "PORCH")
        listing(chats, idle(chats, "SHED"), idle(chats, "PORCH"), idle(chats, "GARDEN", kind="background"),
                idle(chats, "GARDEN", session=GARDEN_TWIN))
        twin = dispose(home, "GARDEN")
    with then("dispose can not tell which GARDEN is meant, and still gives the chats back first"):
        assert twin.returncode == 1 and "More than one live chat is named GARDEN" in twin.stderr
        assert topics(home) == ["🟦 SHED", "🟩 PORCH"]
        assert twin.stdout.strip() == ended(home, "refused", "GARDEN", "SHED and PORCH")
    with when("restart is on, GARDEN takes one chat again and the dispose only asks GARDEN"):
        home.step("on", "restart")
        in_garden(home, "SHED")
        listing(chats, idle(chats, "SHED"), idle(chats, "PORCH"), idle(chats, "GARDEN", kind="background"))
        asked = dispose(home, "GARDEN")
    with then("the line says GARDEN was asked to close and names SHED alone"):
        assert asked.returncode == 0
        assert asked.stdout.strip().splitlines()[-1] == ended(home, "asked", "GARDEN", "SHED")
        assert topics(home) == ["🟦 SHED", "🟩 PORCH"]
    with when("HUB disposes a chat that holds no domain"):
        plain = dispose(home, "PORCH")
    with then("no sub-hub line is printed"):
        assert "look after" not in plain.stdout


def test_a_dispose_refused_for_a_chat_hub_does_not_own_keeps_the_domain(home, chats):
    with given("HUB coordinates, PORCH is in PATIO, and PATIO is a live chat HUB never started or gave work to"):
        hub_coordinates(home, chats)
        home.step("topics", "open", "PORCH", "--domain", "PATIO")
        listing(chats, idle(chats, "PORCH"), idle(chats, "PATIO"))
    with when("HUB runs chats dispose PATIO"):
        refused = dispose(home, "PATIO")
    with then("the dispose is refused, PORCH is still in PATIO, and no sub-hub line is printed"):
        assert refused.returncode == 1 and "not a chat the coordinator started" in refused.stderr
        assert topics(home) == ["🟦 PORCH, in PATIO"]
        assert "look after" not in refused.stdout


# chats load and chats subhub

START = calendar.timegm(time.strptime("2026-03-02T14:00:00Z", "%Y-%m-%dT%H:%M:%SZ"))  # NOW in test_no_idle


def at(minutes):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(START + minutes * 60))


def notice(name):
    return (f'[Cross-session idle notice] "{name}", which you asked to be notified about, is idle now - it finished '
            "a turn at 14:00. Its harness reports: «done». This is an automated notice from that session's harness.")


def note_from(name, words="notes for HUB"):
    return f'<cross-session-message from="uds:/s/{name.lower()}.sock" from-name="{name}">{words}</cross-session-message>'


def idle_state(home):
    path = os.path.join(home.state, "coordinator_idle.json")
    if not os.path.exists(path):
        return {}
    with open(path) as handle:
        return json.load(handle)


def hub_chat(home, mode="auto", model="claude-opus-4-5", args=()):
    """HUB's own transcript, in the mode and on the model it runs with, and the words its process started with."""
    session = chats_module.SESSIONS["HUB"]
    folder = os.path.join(home.root, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", home.work))
    os.makedirs(folder, exist_ok=True)
    records = [{"type": "user", "sessionId": session, "cwd": home.work, "permissionMode": mode,
                "message": {"role": "user", "content": "what is next?"}},
               {"type": "assistant", "sessionId": session, "cwd": home.work,
                "message": {"role": "assistant", "model": model, "content": [{"type": "text", "text": "ok"}]}},
               {"type": "custom-title", "customTitle": "HUB", "sessionId": session}]
    with open(os.path.join(folder, session + ".jsonl"), "w") as handle:
        handle.write("".join(json.dumps(record) + "\n" for record in records))
    record_path = os.path.join(home.state, "sessions", session + ".json")
    with open(record_path) as handle:
        data = json.load(handle)
    with open(record_path, "w") as handle:
        json.dump(dict(data, args=["claude", "-n", "HUB", *args]), handle)


def trusted(home, *folders):
    path = os.path.join(home.root, ".claude.json")
    data = {"projects": {folder: {"hasTrustDialogAccepted": True} for folder in folders}}
    with open(path, "w") as handle:
        json.dump(data, handle)


def started(chats):
    """Each background start the fake saw: {"started", "short", "args", ...}."""
    path = chats.listing_file + ".bg.jsonl"
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [entry for entry in map(json.loads, handle) if "started" in entry]


def record_of(home, session):
    path = os.path.join(home.state, "sessions", session + ".json")
    if not os.path.exists(path):
        return None
    with open(path) as handle:
        return json.load(handle)


def subhub(home, name):
    return home.step("chats", "subhub", name, check=False)


def load(home):
    return home.step("chats", "load", check=False)


def started_line(home, name, chats):
    with open(os.path.join(home.plugin, "parts", "subhub", "text", "subhub_started.md"), encoding="utf-8") as handle:
        return handle.read().strip().format(name=name, chats=chats)


@pytest.fixture
def sleeper():
    """A process that stands in for a live background chat, stopped at the end even when the scenario fails."""
    process = subprocess.Popen(["sleep", "600"])
    yield process
    process.terminate()
    process.wait(timeout=10)


def background_home(home, chats, sleeper, *rows):
    """HUB with SHED and PORCH in GARDEN, trusted folders and the fake's background start, which lists a new GARDEN
    live under the sleeper's pid."""
    hub_coordinates(home, chats)
    trusted(home, home.work)
    home.env.update(HUB_FAKE_BG="1", HUB_FAKE_PLUGIN=home.plugin, HUB_CHATS_RESUME_WAIT="3")
    chats.set_listing([chats.row("HUB", pid=os.getpid()), idle(chats, "SHED"), idle(chats, "PORCH"), *rows],
                      started=[("GARDEN", sleeper.pid), ("DECK", sleeper.pid)])
    in_garden(home, "SHED", "PORCH")


def test_chats_load_counts_who_starts_hubs_turns_for_six_hours_and_how_long_idle_chats_wait(home, chats):
    with given("HUB coordinates SHED, PORCH and LOBBY, and an older idle state with no turns"):
        hub_coordinates(home, chats)
        listing(chats, idle(chats, "SHED"), idle(chats, "PORCH"), idle(chats, "LOBBY"))
        prompt(chats)
        for name in ("SHED", "PORCH", "LOBBY"):
            send(chats, name)
        old = idle_state(home)
        old.pop("turns", None)
        with open(os.path.join(home.state, "coordinator_idle.json"), "w") as handle:
            json.dump(old, handle)
    with when("chats load runs on that older state"):
        before = load(home)
    with then("it still reads and counts no chat's turns"):
        assert before.returncode == 0, before.stderr
        assert "SHED started" not in before.stdout
    with when("the user types at minute 10, then SHED's idle notices and PORCH's notes start HUB's turns at minute 40, "
              "and the user types twice more"):
        home.env["HUB_TEST_NOW"] = at(10)
        prompt(chats, "status?")
        home.env["HUB_TEST_NOW"] = at(40)
        for text in (notice("SHED"), notice("SHED"), note_from("SHED"), note_from("PORCH"),
                     notice("PORCH") + "\n" + note_from("PORCH"), "what is next?", "and now?"):
            prompt(chats, text)
        counted = load(home)
    with then("load counts the turns each chat started, idle notices and messages apart, and none for LOBBY"):
        assert counted.returncode == 0, counted.stderr
        lines = counted.stdout.splitlines()
        assert "In the last 6 hours HUB had 8 turns, and the user typed 3 of them." in lines
        assert "SHED started 3 turns, 2 with its idle notice and 1 with a message." in lines
        assert "PORCH started 2 turns, 1 with its idle notice and 2 with a message." in lines
        assert not any(line.startswith("LOBBY started") for line in lines)
    with and_("it shows how long idle LOBBY has waited"):
        assert any(line.startswith("LOBBY is idle and has waited 30 minutes") for line in lines), lines
    with when("seven hours pass and SHED's notice starts one more turn"):
        home.env["HUB_TEST_NOW"] = at(40 + 7 * 60)
        prompt(chats, notice("SHED"))
        later = load(home).stdout.splitlines()
    with then("only that turn is left in the six hours"):
        assert "In the last 6 hours HUB had 1 turn, and the user typed 0 of them." in later
        assert "SHED started 1 turn, 1 with its idle notice and 0 with a message." in later
        assert not any(line.startswith("PORCH started") for line in later)


def test_chats_subhub_starts_one_background_sub_hub_with_hubs_own_flags_and_marks_only_that_chat(home, chats, sleeper):
    with given("HUB runs in auto mode on a named model with --effort max and an --mcp-config file"):
        background_home(home, chats, sleeper)
        hub_chat(home, mode="auto", model="claude-opus-4-5", args=["--effort", "max", "--mcp-config", "servers.json"])
    with when("HUB runs chats subhub GARDEN"):
        result = subhub(home, "GARDEN")
    with then("one background GARDEN starts with HUB's mode, model and effort, and no --mcp-config"):
        assert result.returncode == 0, result.stderr
        [start] = started(chats)
        args = start["args"]
        assert args[:3] == ["--bg", "-n", "GARDEN"]
        assert " ".join(args).count("--permission-mode auto") == 1
        assert "--model claude-opus-4-5" in " ".join(args) and "--effort max" in " ".join(args)
        assert "--mcp-config" not in args and "servers.json" not in args
    with and_("its first line loads hub-subhub and names SHED and PORCH"):
        first = args[-1]
        assert args[-2] == "--" and "hub-subhub" in first and "SHED" in first and "PORCH" in first
    with and_("its record carries the domain, HUB's idle state lists it, and the user's line says stop GARDEN"):
        assert record_of(home, start["started"]).get("subhub") == "GARDEN"
        assert start["started"] in idle_state(home)["chats"]
        assert started_line(home, "GARDEN", "SHED and PORCH") in result.stdout.splitlines()
        assert "SendMessage to GARDEN" in result.stdout
    with when("HUB runs chats subhub GARDEN again"):
        again = subhub(home, "GARDEN")
    with then("no second GARDEN starts, and the output gives GARDEN's address"):
        assert again.returncode == 0, again.stderr
        assert len(started(chats)) == 1
        assert "GARDEN already runs" in again.stdout and "SendMessage to GARDEN" in again.stdout
    with when("GARDEN's record points at its live process and chats load runs"):
        data = record_of(home, start["started"])
        start_time = subprocess.run([sys.executable, "-I", "-c",
                                     "import sys; sys.path.insert(0, sys.argv[1]); from hub import sessions; "
                                     "print(sessions.process_info(int(sys.argv[2]))['start'])",
                                     os.path.join(home.plugin, "lib"), str(sleeper.pid)],
                                    capture_output=True, text=True, check=True).stdout.strip()
        with open(os.path.join(home.state, "sessions", start["started"] + ".json"), "w") as handle:
            json.dump(dict(data, pid=sleeper.pid, start=start_time), handle)
        loaded = load(home).stdout.splitlines()
    with then("load lists GARDEN as a live sub-hub with its chats, and both modes with no advice"):
        assert "GARDEN is a live sub-hub with SHED and PORCH." in loaded
        assert "Your permission mode is auto, and a sub-hub would start in auto." in loaded


@pytest.mark.parametrize("mode, launched", [("default", "default"), ("bypassPermissions", "default"),
                                             ("plan", "plan"), ("acceptEdits", "acceptEdits")])
def test_a_sub_hub_starts_in_a_mode_that_never_skips_permissions_and_load_names_both_modes(home, chats, sleeper,
                                                                                            mode, launched):
    with given(f"HUB runs in {mode}, with an effort word that holds a quote"):
        background_home(home, chats, sleeper)
        hub_chat(home, mode=mode, args=["--effort", "max'x"])
    with when("HUB runs chats load and chats subhub GARDEN"):
        loaded = load(home).stdout.splitlines()
        result = subhub(home, "GARDEN")
    with then(f"the launch has --permission-mode {launched} once, no effort, and load names both modes"):
        assert result.returncode == 0, result.stderr
        args = " ".join(started(chats)[0]["args"])
        assert args.count("--permission-mode") == 1 and f"--permission-mode {launched}" in args
        assert "--effort" not in args
        assert f"Your permission mode is {mode}, and a sub-hub would start in {launched}." in loaded


def test_chats_subhub_says_a_name_is_taken_by_a_chat_hub_did_not_start_as_a_sub_hub(home, chats, sleeper):
    with given("HUB coordinates, and an interactive chat named PATIO runs that hub did not start"):
        background_home(home, chats, sleeper)
        hub_chat(home)
        in_garden(home, "SHED")
        home.step("topics", "open", "PORCH", "--domain", "PATIO")
        chats.start("PATIO", title="PATIO")
        rows = [chats.row("HUB", pid=os.getpid()), idle(chats, "SHED"), idle(chats, "PORCH")]
        chats.set_listing([*rows, idle(chats, "PATIO")], started=[("PATIO", sleeper.pid), ("GARDEN", sleeper.pid)])
    with when("HUB runs chats subhub PATIO"):
        taken = subhub(home, "PATIO")
    with then("the name is taken, nothing starts, PATIO is not marked and dispose still refuses it as not HUB's"):
        assert taken.returncode == 1 and "PATIO" in taken.stderr and "taken" in taken.stderr
        assert started(chats) == []
        assert "subhub" not in (record_of(home, "PATIO") or {})
        assert "PATIO" not in idle_state(home).get("chats", {})
        refused = dispose(home, "PATIO")
        assert refused.returncode == 1 and "not a chat the coordinator started" in refused.stderr
    with when("PATIO runs in the background instead"):
        chats.set_listing([*rows, idle(chats, "PATIO", kind="background")], started=[("PATIO", sleeper.pid)])
        background = subhub(home, "PATIO")
    with then("the name is still taken"):
        assert background.returncode == 1 and "taken" in background.stderr
        assert started(chats) == []
    with when("only an ended background PATIO with no pid is listed"):
        chats.set_listing([*rows, chats.row("PATIO", kind="background")], started=[("PATIO", sleeper.pid)])
        ended_start = subhub(home, "PATIO")
    with then("it does not count, and PATIO starts as a sub-hub of PORCH"):
        assert ended_start.returncode == 0, ended_start.stderr
        [start] = started(chats)
        assert start["args"][:3] == ["--bg", "-n", "PATIO"]
        assert started_line(home, "PATIO", "PORCH") in ended_start.stdout.splitlines()
    with when("a GARDEN runs whose record lost its mark, as after a restart round"):
        rows_now = json.load(open(chats.listing_file))["rows"]
        chats.set_listing([*rows_now, idle(chats, "GARDEN", kind="background")])
        lost = subhub(home, "GARDEN")
    with then("the name GARDEN is taken too"):
        assert lost.returncode == 1 and "taken" in lost.stderr
        assert len(started(chats)) == 1
    with when("a domain has no open topic"):
        empty = subhub(home, "DECK")
    with then("nothing starts, and the line says which step puts chats in it"):
        assert empty.returncode == 1 and "topics open" in empty.stderr
        assert len(started(chats)) == 1


@pytest.mark.parametrize("prompt_first", [False, True], ids=["before_the_next_prompt", "after_the_next_prompt"])
def test_a_sub_hub_the_listing_shows_late_is_still_hubs_to_dispose(home, chats, sleeper, prompt_first):
    with given("HUB coordinates SHED and PORCH in GARDEN, and the listing will not show the GARDEN it starts"):
        background_home(home, chats, sleeper)
        hub_chat(home)
        rows = [chats.row("HUB", pid=os.getpid()), idle(chats, "SHED"), idle(chats, "PORCH")]
        chats.set_listing(rows)
    with when("HUB runs chats subhub GARDEN and the wait runs out"):
        late = subhub(home, "GARDEN")
    with then("the step says GARDEN started, is not marked and is disposed once it shows"):
        assert late.returncode == 1
        assert ("so it is not marked as a sub-hub. Run chats dispose GARDEN once it shows to close it and give its "
                "chats back.") in late.stderr
        [start] = started(chats)
    order = "after HUB's next prompt comes" if prompt_first else "before HUB's next prompt"
    with when(f"GARDEN shows in the listing and the user says stop GARDEN {order}"):
        chats.set_listing([*rows, idle(chats, "GARDEN", session=start["started"], kind="background")])
        if prompt_first:
            prompt(chats)
        stopped = dispose(home, "GARDEN")
    with then("dispose takes GARDEN as HUB's chat and gives SHED and PORCH back"):
        assert "not a chat the coordinator started" not in stopped.stderr
        assert stopped.returncode == 0, stopped.stderr
        assert topics(home) == ["🟦 SHED", "🟩 PORCH"]


def test_a_sub_hub_whose_start_printed_no_short_id_is_still_hubs_to_dispose_if_it_shows(home, chats, sleeper):
    with given("HUB coordinates SHED and PORCH in GARDEN, and claude --bg prints no short id"):
        background_home(home, chats, sleeper)
        hub_chat(home)
        home.env.pop("HUB_FAKE_BG")
        rows = [chats.row("HUB", pid=os.getpid()), idle(chats, "SHED"), idle(chats, "PORCH")]
        chats.set_listing(rows)
    with when("HUB runs chats subhub GARDEN"):
        unsure = subhub(home, "GARDEN")
    with then("the step says the start printed no short id, and how to close GARDEN if it shows"):
        assert unsure.returncode == 1
        assert "printed no short id" in unsure.stderr
        assert "Run chats dispose GARDEN if it shows to close it and give its chats back." in unsure.stderr
    with when("GARDEN shows in the listing anyway, HUB's next prompt comes and the user says stop GARDEN"):
        chats.set_listing([*rows, idle(chats, "GARDEN", kind="background")])
        prompt(chats)
        stopped = dispose(home, "GARDEN")
    with then("dispose takes GARDEN as HUB's chat and gives SHED and PORCH back"):
        assert "not a chat the coordinator started" not in stopped.stderr
        assert stopped.returncode == 0, stopped.stderr
        assert topics(home) == ["🟦 SHED", "🟩 PORCH"]


def slow_background_start(home):
    """A claude first on PATH whose background start runs past the launch limit, which this home's copy of hub
    lowers to 2 s. Every other call goes to the fake claude."""
    path = os.path.join(home.plugin, "parts", "coordinator", "chats_cli.py")
    with open(path, encoding="utf-8") as handle:
        code = handle.read()
    assert "LAUNCH_SECONDS = 30\n" in code
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(code.replace("LAUNCH_SECONDS = 30\n", "LAUNCH_SECONDS = 2\n"))
    fake = shutil.which("claude", path=home.env["PATH"])
    folder = os.path.join(home.root, "slow-start")
    os.makedirs(folder)
    script = os.path.join(folder, "claude")
    with open(script, "w", encoding="utf-8") as handle:
        handle.write(f"#!{sys.executable}\nimport os, sys, time\n"
                     "if '--bg' in sys.argv[1:]:\n    time.sleep(60)\n"
                     f"os.execv({fake!r}, [{fake!r}, *sys.argv[1:]])\n")
    os.chmod(script, 0o755)
    home.env["PATH"] = folder + os.pathsep + home.env["PATH"]


def test_a_sub_hub_whose_start_runs_past_the_launch_limit_is_still_hubs_to_dispose_if_it_shows(home, chats, sleeper):
    with given("HUB coordinates SHED and PORCH in GARDEN, and claude --bg is still running at the launch limit"):
        background_home(home, chats, sleeper)
        hub_chat(home)
        slow_background_start(home)
        rows = [chats.row("HUB", pid=os.getpid()), idle(chats, "SHED"), idle(chats, "PORCH")]
        chats.set_listing(rows)
    with when("HUB runs chats subhub GARDEN"):
        slow = subhub(home, "GARDEN")
    with then("the step says the start did not end in time, and how to close GARDEN if it shows"):
        assert slow.returncode == 1
        assert "The background start of GARDEN did not end within 2 s" in slow.stderr
        assert "Run chats dispose GARDEN if it shows to close it and give its chats back." in slow.stderr
    with when("GARDEN shows in the listing and the user says stop GARDEN before HUB's next prompt"):
        chats.set_listing([*rows, idle(chats, "GARDEN", kind="background")])
        stopped = dispose(home, "GARDEN")
    with then("dispose takes GARDEN as HUB's chat and gives SHED and PORCH back"):
        assert "not a chat the coordinator started" not in stopped.stderr
        assert stopped.returncode == 0, stopped.stderr
        assert topics(home) == ["🟦 SHED", "🟩 PORCH"]


def test_hub_leaves_a_live_subhubs_chats_to_it_and_takes_back_each_one_that_asks_the_user_or_leaves(home, chats):
    with given("HUB gave SHED, PORCH, LOBBY and GARDEN work, SHED and PORCH are in GARDEN, and GARDEN is a live sub-hub"):
        hub_coordinates(home, chats)
        shed = chats.start("SHED", title="SHED", live=True, commands=True)
        garden = live_subhub(home, chats, "GARDEN")
        listing(chats, idle(chats, "SHED"), idle(chats, "PORCH"), idle(chats, "LOBBY"),
                idle(chats, "GARDEN", kind="background"))
        prompt(chats)
        for name in HUB_CHATS:
            send(chats, name)
        in_garden(home, "SHED", "PORCH")
        home.step("topics", "open", "LOBBY")
        home.env["HUB_TEST_NOW"] = at(6)
    with when("the user types in HUB while all four are idle, and HUB tries to end its turn"):
        typed = prompt(chats)
        stop = turn_end(chats)
    with then("the reminder and the held turn end name LOBBY alone, since GARDEN's group still has live chats"):
        assert sweep_line(home, "LOBBY") in typed.context and named_in(typed, "LOBBY")
        assert held(stop) and stop.output["reason"] == stop_line(home, "LOBBY")
    with when("HUB sends SHED, GARDEN and LOBBY a step without the idle notice, and GARDEN once more while it works"):
        to_shed = send(chats, "SHED", flagged=False)
        to_garden = send(chats, "GARDEN", flagged=False)
        to_lobby = send(chats, "LOBBY", flagged=False)
        listing(chats, idle(chats, "SHED"), idle(chats, "PORCH"), idle(chats, "LOBBY"),
                idle(chats, "GARDEN", status="busy", kind="background"))
        to_busy_garden = send(chats, "GARDEN", flagged=False, message="SHED: the deck is done.")
        listing(chats, idle(chats, "SHED"), idle(chats, "PORCH"), idle(chats, "LOBBY"),
                idle(chats, "GARDEN", kind="background"))
    with then("SHED and GARDEN take it, busy or idle, and only LOBBY's send is refused"):
        assert not to_shed.refused and not to_garden.refused and not to_busy_garden.refused
        assert to_lobby.refused and "LOBBY" in to_lobby.reason
    with when("SHED asks the user with board task ask and goes idle, and the user types in HUB"):
        in_chat(home, shed, "board", "task", "ask", "deck order", "--question", "Which order?",
                "--option", "swap it", "B comes first")
        asking = prompt(chats)
    with then("the reminder names SHED again, because the question and its answer stay with HUB"):
        assert named_in(asking, "LOBBY", "SHED")
    with when("the user puts the question off with later"):
        in_chat(home, shed, "board", "task", "answer", "deck order", "later")
        put_off = prompt(chats)
    with then("the row still waits on the user, so SHED is still HUB's"):
        assert named_in(put_off, "LOBBY", "SHED")
    with when("the user answers the question"):
        in_chat(home, shed, "board", "task", "answer", "deck order", "B comes first")
        answered = prompt(chats)
    with then("the row ended, and SHED is GARDEN's again"):
        assert named_in(answered, "LOBBY")
    with when("HUB closes SHED's topic, which keeps its badge for a day"):
        home.step("topics", "close", "SHED")
        closed = prompt(chats)
    with then("SHED is not in GARDEN any more and is HUB's, while GARDEN still has PORCH"):
        assert named_in(closed, "LOBBY", "SHED")
    with when("HUB takes PORCH back with --domain none"):
        home.step("topics", "open", "PORCH", "--domain", "none")
        empty = prompt(chats)
    with then("PORCH is HUB's again, and so is GARDEN, since its group has no live chat left"):
        assert named_in(empty, "LOBBY", "SHED", "PORCH", "GARDEN")
    with when("HUB puts SHED and PORCH in GARDEN again, and the user turns the subhub part off"):
        in_garden(home, "SHED", "PORCH")
        back = prompt(chats)
        home.step("off", "subhub")
        part_off = prompt(chats)
        refused_off = send(chats, "SHED", flagged=False)
    with then("while the part is off no chat counts as owned, so all four are HUB's and SHED's send is refused"):
        assert named_in(back, "LOBBY")
        assert named_in(part_off, *HUB_CHATS)
        assert refused_off.refused
    with when("the part is on again, and GARDEN's process stops with no dispose"):
        home.step("on", "subhub")
        on_again = prompt(chats)
        garden.end()
        stopped = prompt(chats)
        refused_stopped = send(chats, "PORCH", flagged=False)
    with then("GARDEN owns them only while it runs, so HUB takes them back and refuses a send to PORCH once"):
        assert named_in(on_again, "LOBBY")
        assert {"SHED", "PORCH", "LOBBY"} <= {name for name in HUB_CHATS if f"{name} (session" in stopped.context}
        assert refused_stopped.refused
        assert home.errors() == ""


def test_a_subhub_is_told_to_load_its_skill_until_it_does_and_hears_at_each_prompt_when_its_group_is_empty(
        home, chats):
    with given("HUB coordinates, SHED and PORCH are in GARDEN, and GARDEN got the mark after its own start"):
        hub_coordinates(home, chats)
        in_garden(home, "SHED", "PORCH")
        garden = live_subhub(home, chats, "GARDEN")
        listing(chats, idle(chats, "SHED"), idle(chats, "PORCH"), idle(chats, "GARDEN", kind="background"))
        start_line = subhub_line(home, "subhub_start.md", name="GARDEN")
        empty_line = subhub_line(home, "subhub_empty.md")
    with when("GARDEN's first prompt is SHED's idle notice, and the next is a message from PORCH"):
        first = in_subhub(home, chats, garden, "UserPromptSubmit", prompt=idle_notice("SHED"))
        second = in_subhub(home, chats, garden, "UserPromptSubmit", prompt=message_from("PORCH"))
    with then("both carry the start line with GARDEN's name and hub's step, and no empty-group line"):
        assert start_line in first and start_line in second
        assert "{" not in start_line and step(home) in start_line
        assert empty_line not in first
    with when("GARDEN loads hub-subhub, and its next prompt comes"):
        loads_skill(home, chats, garden, "hub-subhub")
        loaded = in_subhub(home, chats, garden, "UserPromptSubmit", prompt=idle_notice("SHED"))
    with then("the start line is gone"):
        assert start_line not in loaded and empty_line not in loaded
    with when("GARDEN is compacted"):
        compacted = in_subhub(home, chats, garden, "SessionStart", source="compact")
        after_compact = in_subhub(home, chats, garden, "UserPromptSubmit", prompt=idle_notice("SHED"))
    with then("the start line is back at the start and at each prompt until GARDEN loads the skill again"):
        assert start_line in compacted and start_line in after_compact
    with when("GARDEN loads the skill by its plugin name and is resumed"):
        loads_skill(home, chats, garden, "hub:subhub")
        resumed = in_subhub(home, chats, garden, "SessionStart", source="resume")
        after_resume = in_subhub(home, chats, garden, "UserPromptSubmit", prompt=idle_notice("PORCH"))
    with then("a resume keeps the loaded skill, so no start line"):
        assert start_line not in resumed and start_line not in after_resume
    with when("HUB closes SHED's topic and takes PORCH back, and two prompts come to GARDEN"):
        home.step("topics", "close", "SHED")
        home.step("topics", "open", "PORCH", "--domain", "none")
        empty = [in_subhub(home, chats, garden, "UserPromptSubmit", prompt=message_from(name)) for name in
                 ("SHED", "PORCH")]
        tool_call = in_subhub(home, chats, garden, "PreToolUse", tool_name="Bash", tool_input={"command": "ls"})
    with then("each prompt says the group is empty, and a tool call does not"):
        assert all(empty_line in context for context in empty)
        assert empty_line not in tool_call
    with when("HUB puts PORCH in GARDEN again"):
        in_garden(home, "PORCH")
        filled = in_subhub(home, chats, garden, "UserPromptSubmit", prompt=message_from("PORCH"))
    with then("the empty-group line stops"):
        assert empty_line not in filled
    with when("the user turns the subhub part off, and GARDEN is compacted and prompted"):
        home.step("off", "subhub")
        off_start = in_subhub(home, chats, garden, "SessionStart", source="compact")
        off_prompt = in_subhub(home, chats, garden, "UserPromptSubmit", prompt=message_from("PORCH"))
    with then("GARDEN hears its group is empty at each prompt, and gets no start line though it has not loaded"):
        assert empty_line in off_prompt
        assert start_line not in off_start and start_line not in off_prompt
    with when("the part is on again while PORCH is still in GARDEN"):
        home.step("on", "subhub")
        on_prompt = in_subhub(home, chats, garden, "UserPromptSubmit", prompt=message_from("PORCH"))
    with then("the empty-group line stops, and the start line is back since the compaction dropped the skill"):
        assert empty_line not in on_prompt and start_line in on_prompt
    with and_("SHED, a chat with no mark, never gets either line"):
        shed = chats.send("SHED", "UserPromptSubmit", prompt="next step")
        assert start_line not in shed.context and empty_line not in shed.context
        assert "sub-hub" not in shed.context

"""The coordinator brings back a closed chat that owned the work before it starts a fresh one.

LOBBY coordinates. Closed chats are transcripts in a fake config folder,
written the way Claude Code writes them, with made-up names and ids. The
chat listing is the fake `claude agents --json`, and osascript is the
recording fake, so no real terminal, chat or transcript is touched. Every
transcript also holds sentinel words in its messages and titles, which must
never show up in anything hub prints or logs.
"""
import calendar
import importlib
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import time

import pytest

from chats import Chats
from conftest import PLUGIN
from steps import and_, given, then, when

NOW = "2026-03-02T14:00:00Z"
NOW_EPOCH = calendar.timegm(time.strptime(NOW, "%Y-%m-%dT%H:%M:%SZ"))
HOUR, DAY = 3600, 86400
ORDERS = "00000000-0000-4000-8000-0000000000b1"
ORDERS_OLDER = "00000000-0000-4000-8000-0000000000b2"
SHOP = "00000000-0000-4000-8000-0000000000b3"
WEB = "00000000-0000-4000-8000-0000000000b4"
UNNAMED = "00000000-0000-4000-8000-0000000000b5"
BILLING = "00000000-0000-4000-8000-0000000000b6"
BROKEN = "00000000-0000-4000-8000-0000000000b7"
AUDIT = "00000000-0000-4000-8000-0000000000b9"
GARDEN = "00000000-0000-4000-8000-0000000000ba"
WATER_PLAN = "00000000-0000-4000-8000-0000000000bb"
SHED = "00000000-0000-4000-8000-0000000000bd"
ITERM_TAB ="00000000-0000-4000-8000-0000000000c1"
MODEL = "claude-opus-4-5"
SENTINELS = ["zebracorn", "quokkafern", "marmotlilac", "ibexplume", "okapimint"]
SWITCH = "coordinator.resume_first"
WORKER = {"description": "[sonnet] Place the order for acme", "subagent_type": "worker",
          "prompt": "Order the parts for acme and report."}


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


# transcripts, written the way Claude Code writes them

def user(session, cwd, mode="auto"):
    return {"type": "user", "sessionId": session, "cwd": cwd, "permissionMode": mode,
            "message": {"role": "user", "content": f"please {SENTINELS[0]}"}}


def assistant(session, cwd, model=MODEL):
    return {"type": "assistant", "sessionId": session, "cwd": cwd,
            "message": {"role": "assistant", "model": model, "content": [{"type": "text", "text": SENTINELS[1]}]}}


def title(session, name):
    return {"type": "custom-title", "customTitle": name, "sessionId": session}


def ai_title(session):
    return {"type": "ai-title", "aiTitle": SENTINELS[2], "sessionId": session}


def last_prompt(session):
    return {"type": "last-prompt", "lastPrompt": SENTINELS[3], "sessionId": session}


def folder_of(home, name):
    path = os.path.join(home.root, "work", name)
    os.makedirs(path, exist_ok=True)
    return path


def dashed(path):
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def transcript_path(home, cwd, session):
    folder = os.path.join(home.root, ".claude", "projects", dashed(cwd))
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, session + ".jsonl")


def seed(home, cwd, session, records, age):
    """A transcript in cwd's project folder, last written age seconds before NOW."""
    path = transcript_path(home, cwd, session)
    with open(path, "w") as handle:
        handle.write("".join(json.dumps(record) + "\n" for record in records))
    os.utime(path, (NOW_EPOCH - age, NOW_EPOCH - age))
    return path


def size_text(path):
    size = os.path.getsize(path)
    return f"{size / 1048576:.1f} MB" if size >= 1048576 else f"{max(1, round(size / 1024))} KB"


def closed_chats(home, chats):
    """ORDERS closed an hour ago, an older ORDERS, BILLING with no model, SHOP live, WEB too old, one unnamed."""
    shop, elsewhere, billing = folder_of(home, "shop"), folder_of(home, "elsewhere"), folder_of(home, "billing")
    orders = seed(home, shop, ORDERS, [
        user(ORDERS, shop), assistant(ORDERS, shop), title(ORDERS, "ORDERS"), ai_title(ORDERS),
        # The chat moved on to another folder at the end, and its last answer was a synthetic one.
        user(ORDERS, elsewhere), assistant(ORDERS, elsewhere, "<synthetic>"), title(ORDERS, "ORDERS"),
        last_prompt(ORDERS)], HOUR)
    seed(home, shop, ORDERS_OLDER, [user(ORDERS_OLDER, shop), assistant(ORDERS_OLDER, shop),
                                    title(ORDERS_OLDER, "ORDERS")], 2 * DAY)
    seed(home, shop, SHOP, [user(SHOP, shop), assistant(SHOP, shop), title(SHOP, "SHOP")], 2 * HOUR)
    seed(home, shop, WEB, [user(WEB, shop), assistant(WEB, shop), title(WEB, "WEB")], 40 * DAY)
    seed(home, shop, UNNAMED, [user(UNNAMED, shop), assistant(UNNAMED, shop), ai_title(UNNAMED)], HOUR)
    # BILLING's folder is only in its first lines, its last 256 KB name another one, and it has no answer at all.
    filler = [user(BILLING, elsewhere, mode="default")] * 1500
    seed(home, billing, BILLING, [user(BILLING, billing), *filler, title(BILLING, "BILLING"), last_prompt(BILLING)],
         3 * HOUR)
    # A subagent's transcript sits in a folder of its own and is never a chat.
    helper = os.path.join(os.path.dirname(orders), ORDERS, "subagents", "agent-1.jsonl")
    os.makedirs(os.path.dirname(helper))
    with open(helper, "w") as handle:
        handle.write(json.dumps(title(ORDERS, "HELPER")) + "\n")
    chats.set_listing([chats.row("SHOP", pid=os.getpid(), session=SHOP)])
    return {"orders": orders, "shop": shop, "billing": billing}


def lobby_coordinates(home, chats):
    home.install()
    home.step("set", "coordinator.name", "LOBBY")
    home.env.update(HUB_TEST_NOW=NOW, TZ="UTC")
    chats.start("LOBBY", title="LOBBY")
    chats.send("LOBBY", "UserPromptSubmit", prompt="reorder the parts for acme")


def step_path(home):
    return os.path.join(home.plugin, "lib", "hub_switch.py")


def updated(result):
    return result.output.get("hookSpecificOutput", {}).get("updatedInput")


def os_calls(home):
    path = os.path.join(home.env["HUB_FAKE_TOOLS"], "calls.jsonl")
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [json.loads(line) for line in handle]


def resume_while_it_comes_back(home, chats, session, name, launched, env):
    """Run `chats resume`, and once its launch shows, let the listing show the chat live, as Claude Code would."""
    process = subprocess.Popen([sys.executable, step_path(home), "chats", "resume", session], cwd=home.work,
                               env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    end = time.time() + 30
    while time.time() < end and not launched() and process.poll() is None:
        time.sleep(0.1)
    chats.set_listing([chats.row("SHOP", pid=os.getpid(), session=SHOP),
                       chats.row(name, pid=os.getpid(), session=session)])
    out, err = process.communicate(timeout=60)
    return process.returncode, out, err


def no_sentinel(*texts):
    joined = "\n".join(texts)
    return not any(word in joined for word in SENTINELS)


def test_a_closed_owner_comes_back_instead_of_a_fresh_worker(home, chats):
    with given("ORDERS closed an hour ago, an older ORDERS, BILLING, SHOP live, WEB 40 days old and an unnamed chat"):
        lobby_coordinates(home, chats)
        seeded = closed_chats(home, chats)
    with when("LOBBY, in auto mode, starts a worker to place the order"):
        first = chats.tool("LOBBY", "Agent", WORKER, permission_mode="auto")
    with then("it is refused once and its input is never rewritten"):
        assert first.refused and updated(first) is None
    with and_("the reason lists the newest ORDERS, with its id, last activity, own folder and size"):
        orders_row = (f"ORDERS (session {ORDERS}, active 1 hour ago, folder {seeded['shop']}, "
                      f"{size_text(seeded['orders'])})")
        assert orders_row in first.reason
        assert "not a safety refusal" in first.reason and "chats resume <session>" in first.reason
        assert f"turn off {SWITCH}" in first.reason
    with and_("BILLING, which the job does not name, SHOP, WEB, the unnamed chat, the older ORDERS and the subagent "
              "are left out"):
        for absent in ("BILLING", "SHOP", "WEB", UNNAMED, ORDERS_OLDER, "HELPER"):
            assert absent not in first.reason
    with when("LOBBY sends the same call again"):
        again = chats.tool("LOBBY", "Agent", WORKER, permission_mode="auto")
    with then("it runs"):
        assert again.ran and updated(again) is None
    with when("LOBBY, in an iTerm tab, brings ORDERS back"):
        with open(os.path.join(home.env["HUB_FAKE_TOOLS"], "iterm.json"), "w") as handle:
            json.dump([[ITERM_TAB, "ttys099"]], handle)
        env = dict(home.env, TERM_PROGRAM="iTerm.app", ITERM_SESSION_ID=f"w0t0p0:{ITERM_TAB}")

        def tab_opened():
            return any("create tab" in " ".join(call["args"]) for call in os_calls(home) if call["tool"] == "osascript")

        code, out, err = resume_while_it_comes_back(home, chats, ORDERS, "ORDERS", tab_opened, env)
    with then("a new tab beside LOBBY's moves to ORDERS' own folder and runs claude --resume there, under its name, mode and model"):
        script = next(" ".join(call["args"]) for call in os_calls(home) if "create tab" in " ".join(call["args"]))
        line = (f"cd {shlex.quote(seeded['shop'])} && claude --resume {ORDERS} -n ORDERS "
                f"--permission-mode auto --model {MODEL}")
        assert f'if id of each_session is "{ITERM_TAB}" then' in script
        assert f'write text ((character id 21) & " {line}")' in script
    with and_("it waited until the listing showed ORDERS, and prints where to send the work"):
        assert code == 0, err
        assert "ORDERS is back" in out and "SendMessage" in out
    with when("in a plain terminal, LOBBY brings back BILLING, whose transcript holds no answer"):
        launches = home.env["HUB_FAKE_LISTING"] + ".launches"
        env = {name: value for name, value in home.env.items() if name not in ("TERM_PROGRAM", "TMUX")}
        code, out, err = resume_while_it_comes_back(home, chats, BILLING, "BILLING",
                                                     lambda: os.path.exists(launches), env)
    with then("it resumes in the background in BILLING's first folder, with no --model and no mode flag"):
        assert code == 0, err
        with open(launches) as handle:
            launch = json.loads(handle.readline())
        assert launch == {"args": ["--bg", "--resume", BILLING], "cwd": seeded["billing"]}
        assert "BILLING is back" in out
    with when("ORDERS closes again, and LOBBY brings it back from an iTerm tab where no new tab opens"):
        env = dict(home.env, TERM_PROGRAM="iTerm.app", ITERM_SESSION_ID="w0t0p0:gone-tab")

        def second_launch():
            with open(launches) as handle:
                return len(handle.readlines()) >= 2

        code, out, err = resume_while_it_comes_back(home, chats, ORDERS, "ORDERS", second_launch, env)
    with then("it resumes in the background instead, with its mode and model"):
        assert code == 0, err
        with open(launches) as handle:
            launch = json.loads(handle.readlines()[1])
        assert launch == {"args": ["--bg", "--resume", ORDERS, "--permission-mode", "auto", "--model", MODEL],
                          "cwd": seeded["shop"]}
        assert "ORDERS is back" in out


def test_only_a_closed_chat_the_job_names_stops_a_fresh_start(home, chats):
    with given("LOBBY coordinates, and GARDEN and WATER PLAN closed an hour and two hours ago"):
        lobby_coordinates(home, chats)
        garden, water = folder_of(home, "garden"), folder_of(home, "water")
        seed(home, garden, GARDEN, [user(GARDEN, garden), assistant(GARDEN, garden), title(GARDEN, "GARDEN")], HOUR)
        seed(home, water, WATER_PLAN, [user(WATER_PLAN, water), assistant(WATER_PLAN, water),
                                       title(WATER_PLAN, "WATER PLAN")], 2 * HOUR)
        chats.set_listing([])
    with when("LOBBY starts a worker for a seed order, which names neither chat"):
        unrelated = chats.tool("LOBBY", "Agent", {"description": "[sonnet] Place the seed order",
                                                  "subagent_type": "worker",
                                                  "prompt": "Order seeds for acme and report."})
    with then("it runs, since no closed chat owns that job"):
        assert unrelated.ran and updated(unrelated) is None
    with when("LOBBY starts workers whose words only come near a name, and one with no words at all"):
        near_misses = [chats.tool("LOBBY", "Agent", job) for job in (
            {"description": "[sonnet] Write gardening notes", "subagent_type": "worker",
             "prompt": "Write a water report for acme."},
            {"description": "", "subagent_type": "worker", "prompt": ""},
        )]
        launch = chats.tool("LOBBY", "Bash", {"command": 'claude -n SEEDS "Place the seed order"'})
    with then("each runs, since gardening is not GARDEN and water alone is not WATER PLAN"):
        assert all(result.ran for result in near_misses) and launch.ran
    with when("in the same prompt, LOBBY starts a worker whose job names GARDEN"):
        named = chats.tool("LOBBY", "Agent", {"description": "[sonnet] Fix the garden sensor job",
                                              "subagent_type": "worker",
                                              "prompt": "The garden sensor job in GARDEN stopped. Fix it."})
    with then("it is refused once and suggests GARDEN alone, since WATER PLAN is not named"):
        assert named.refused
        assert f"GARDEN (session {GARDEN}, active 1 hour ago, folder {garden}," in named.reason
        assert "WATER PLAN" not in named.reason and WATER_PLAN not in named.reason
    with when("LOBBY sends the same call again"):
        again = chats.tool("LOBBY", "Agent", {"description": "[sonnet] Fix the garden sensor job",
                                              "subagent_type": "worker",
                                              "prompt": "The garden sensor job in GARDEN stopped. Fix it."})
    with then("it runs"):
        assert again.ran
    with when("a new prompt, and LOBBY launches a chat named for the closed WATER PLAN"):
        chats.send("LOBBY", "UserPromptSubmit", prompt="the water plan")
        water_launch = chats.tool("LOBBY", "Bash", {"command": 'claude -n "WATER PLAN" "Check the water plan"'})
    with then("it is refused with WATER PLAN, and GARDEN is left out"):
        assert water_launch.refused and f"WATER PLAN (session {WATER_PLAN}," in water_launch.reason
        assert "GARDEN" not in water_launch.reason
    with when("LOBBY runs chats find for a word that names neither chat"):
        found = home.step("chats", "find", "seed")
    with then("find still lists both closed chats, the most recent first"):
        assert [line.split("\t")[0] for line in found.stdout.splitlines()] == ["GARDEN", "WATER PLAN"]


def test_two_resumes_of_one_chat_start_it_once_from_its_newest_transcript(home, chats):
    with given("ORDERS closed an hour ago, and an older copy of its transcript sits in another project folder"):
        lobby_coordinates(home, chats)
        seeded = closed_chats(home, chats)
        archive = folder_of(home, "archive")
        seed(home, archive, ORDERS, [user(ORDERS, archive, mode="plan"), title(ORDERS, "OLD ORDERS")], 5 * DAY)
        launches = home.env["HUB_FAKE_LISTING"] + ".launches"
        env = {name: value for name, value in home.env.items() if name not in ("TERM_PROGRAM", "TMUX")}
    with when("two chats resume ORDERS at once, and it shows in the listing a while after its launch"):
        resumes = [subprocess.Popen([sys.executable, step_path(home), "chats", "resume", ORDERS], cwd=home.work,
                                    env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                   for _ in range(2)]
        end = time.time() + 30
        while time.time() < end and not os.path.exists(launches):
            time.sleep(0.1)
        time.sleep(2)  # long enough for the other one to launch it too
        chats.set_listing([chats.row("SHOP", pid=os.getpid(), session=SHOP),
                           chats.row("ORDERS", pid=os.getpid(), session=ORDERS)])
        answers = [process.communicate(timeout=90) for process in resumes]
    with then("one launch brings it back with the newest transcript's name, folder and mode"):
        with open(launches) as handle:
            [launch] = [json.loads(line) for line in handle]
        assert launch == {"args": ["--bg", "--resume", ORDERS, "--permission-mode", "auto", "--model", MODEL],
                          "cwd": seeded["shop"]}
    with and_("one answer says it is back and the other that it already runs"):
        assert [process.returncode for process in resumes] == [0, 0], answers
        assert sorted(out.split(".")[0] for out, _ in answers) == ["ORDERS already runs", "ORDERS is back"]


TAB_UNSURE = ("The new tab or window for GARDEN did not answer, so nothing else was started. Look at it before "
              "you try again.")
TAB_HELD = ("Nothing was started this time, because the new tab or window for GARDEN did not answer a short while "
            "ago. Look at it, or try again in about 5 minutes.")


def unsure_marker(home):
    return os.path.join(home.state, "sessions", GARDEN + ".resume.unsure")


def resume_now(home, session, env):
    return subprocess.run([sys.executable, step_path(home), "chats", "resume", session], cwd=home.work, env=env,
                          capture_output=True, text=True, timeout=90)


def tab_scripts(home):
    return [" ".join(call["args"]) for call in os_calls(home)
            if call["tool"] == "osascript" and "create tab" in " ".join(call["args"])]


def test_a_slow_new_tab_brings_a_chat_back_once_and_a_refused_tab_still_falls_back(home, chats):
    garden = folder_of(home, "garden")
    tools = home.env["HUB_FAKE_TOOLS"]
    launches = home.env["HUB_FAKE_LISTING"] + ".launches"
    line = f"cd {shlex.quote(garden)} && claude --resume {GARDEN} -n GARDEN --permission-mode auto --model {MODEL}"
    with given("LOBBY coordinates from an iTerm tab, GARDEN closed an hour ago, and iTerm makes a new tab and types "
               "its line but answers only after hub's time limit"):
        lobby_coordinates(home, chats)
        seed(home, garden, GARDEN, [user(GARDEN, garden), assistant(GARDEN, garden), title(GARDEN, "GARDEN")], HOUR)
        chats.set_listing([])
        with open(os.path.join(tools, "iterm.json"), "w") as handle:
            json.dump([[ITERM_TAB, "ttys099"]], handle)
        open(os.path.join(tools, "slow-tab"), "w").close()
        env = dict(home.env, TERM_PROGRAM="iTerm.app", ITERM_SESSION_ID=f"w0t0p0:{ITERM_TAB}",
                   HUB_CHATS_RESUME_WAIT="2")
    with when("LOBBY resumes GARDEN, and GARDEN never shows in the chat listing"):
        first = resume_now(home, GARDEN, env)
    with then("the one new tab got GARDEN's line, and no background copy was started"):
        assert [f'write text ((character id 21) & " {line}")' in script for script in tab_scripts(home)] == [True]
        assert not os.path.exists(launches), open(launches).read()
    with and_("hub says the tab did not answer and exits 1, and the schedule reads that as its own reason"):
        assert first.returncode == 1, first.stdout + first.stderr
        assert TAB_UNSURE in first.stderr and "did not show" not in first.stderr
        assert schedule_module().worker_result(first.returncode, first.stderr)["reason"] == "tab_unsure"
    with when("LOBBY resumes GARDEN again at once"):
        again = resume_now(home, GARDEN, env)
    with then("nothing is started, not even a tab, and hub says so and when the hold ends"):
        assert (again.returncode, len(tab_scripts(home)), os.path.exists(launches)) == (1, 1, False)
        assert TAB_HELD in again.stderr, again.stderr
        assert schedule_module().worker_result(again.returncode, again.stderr)["reason"] == "tab_unsure"
    with when("five minutes later GARDEN has still not shown, LOBBY resumes it, and this time the chat in the slow "
              "new tab shows a while after"):
        later = dict(env, HUB_TEST_NOW=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW_EPOCH + 301)))
        code, out, err = resume_while_it_comes_back(home, chats, GARDEN, "GARDEN",
                                                     lambda: len(tab_scripts(home)) == 2, later)
    with then("a second tab is tried, GARDEN is back in it, and still nothing ran in the background"):
        assert code == 0, err
        assert "GARDEN is back. Send it the work with SendMessage to GARDEN." in out
        assert len(tab_scripts(home)) == 2 and not os.path.exists(launches)
        assert not os.path.exists(unsure_marker(home))
    with when("GARDEN closes, and iTerm now refuses the new tab at once"):
        chats.set_listing([])
        os.unlink(os.path.join(tools, "slow-tab"))
        with open(os.path.join(tools, "create-tab-error.txt"), "w") as handle:
            handle.write("execution error: iTerm got an error: Can't make a tab. (-10000)")
        code, out, err = resume_while_it_comes_back(home, chats, GARDEN, "GARDEN",
                                                     lambda: os.path.exists(launches), later)
    with then("GARDEN comes back in the background, as before this change"):
        assert code == 0, err
        with open(launches) as handle:
            assert [json.loads(each) for each in handle] == [
                {"args": ["--bg", "--resume", GARDEN, "--permission-mode", "auto", "--model", MODEL], "cwd": garden}]
        assert "GARDEN is back" in out
    with and_("the refused tab left no hold, so the next resume is not held back"):
        assert not os.path.exists(unsure_marker(home))


def test_a_resume_stopped_while_its_new_tab_has_not_answered_still_holds_the_next_one_back(home, chats):
    garden = folder_of(home, "garden")
    tools = home.env["HUB_FAKE_TOOLS"]
    launches = home.env["HUB_FAKE_LISTING"] + ".launches"
    with given("LOBBY coordinates from an iTerm tab, GARDEN closed an hour ago, and iTerm makes a new tab and types "
               "its line but answers only after hub's time limit"):
        lobby_coordinates(home, chats)
        seed(home, garden, GARDEN, [user(GARDEN, garden), assistant(GARDEN, garden), title(GARDEN, "GARDEN")], HOUR)
        chats.set_listing([])
        with open(os.path.join(tools, "iterm.json"), "w") as handle:
            json.dump([[ITERM_TAB, "ttys099"]], handle)
        open(os.path.join(tools, "slow-tab"), "w").close()
        env = dict(home.env, TERM_PROGRAM="iTerm.app", ITERM_SESSION_ID=f"w0t0p0:{ITERM_TAB}",
                   HUB_CHATS_RESUME_WAIT="2")
    with when("LOBBY's resume of GARDEN is killed while iTerm has not answered yet"):
        first = subprocess.Popen([sys.executable, step_path(home), "chats", "resume", GARDEN], cwd=home.work,
                                 env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 start_new_session=True)
        try:
            end = time.time() + 30
            while time.time() < end and not tab_scripts(home) and first.poll() is None:
                time.sleep(0.1)
            time.sleep(0.5)  # the tab is made, and osascript waits out its 60 s
        finally:
            os.killpg(first.pid, 9)  # the resume and the osascript it waits on
            first.communicate(timeout=30)
    with and_("LOBBY resumes GARDEN again at once"):
        again = resume_now(home, GARDEN, env)
    with then("nothing is started, not even a tab, and hub says so and when the hold ends"):
        assert len(tab_scripts(home)) == 1 and not os.path.exists(launches)
        assert again.returncode == 1 and TAB_HELD in again.stderr, again.stderr
    with when("the chat in that new tab shows, and LOBBY resumes GARDEN once more"):
        chats.set_listing([chats.row("SHOP", pid=os.getpid(), session=SHOP),
                           chats.row("GARDEN", pid=os.getpid(), session=GARDEN)])
        found = resume_now(home, GARDEN, env)
    with then("hub says GARDEN already runs, and the hold is gone"):
        assert found.returncode == 0 and "GARDEN already runs" in found.stdout, found.stdout + found.stderr
        assert not os.path.exists(unsure_marker(home))


def test_a_resume_that_can_not_write_its_hold_note_starts_nothing_and_says_why(home, chats):
    garden = folder_of(home, "garden")
    launches = home.env["HUB_FAKE_LISTING"] + ".launches"
    with given("LOBBY coordinates from an iTerm tab, GARDEN closed an hour ago, and its hold note can not be written"):
        lobby_coordinates(home, chats)
        seed(home, garden, GARDEN, [user(GARDEN, garden), assistant(GARDEN, garden), title(GARDEN, "GARDEN")], HOUR)
        chats.set_listing([])
        with open(os.path.join(home.env["HUB_FAKE_TOOLS"], "iterm.json"), "w") as handle:
            json.dump([[ITERM_TAB, "ttys099"]], handle)
        os.makedirs(unsure_marker(home))  # a folder in its place, as a full disk would refuse the file
        env = dict(home.env, TERM_PROGRAM="iTerm.app", ITERM_SESSION_ID=f"w0t0p0:{ITERM_TAB}",
                   HUB_CHATS_RESUME_WAIT="2")
    with when("LOBBY resumes GARDEN"):
        refused = resume_now(home, GARDEN, env)
    with then("no tab and no background copy is started"):
        assert tab_scripts(home) == [] and not os.path.exists(launches)
    with and_("hub exits 1 with one line that says why, and no traceback"):
        assert refused.returncode == 1, refused.stdout + refused.stderr
        assert "Traceback" not in refused.stderr, refused.stderr
        assert refused.stderr.strip() == ("hub could not write the note that holds back a second resume of GARDEN "
                                          "(IsADirectoryError), so nothing was started."), refused.stderr


def schedule_module():
    lib = os.path.join(PLUGIN, "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    return importlib.import_module("hub.schedule")


def test_a_chat_closed_inside_the_transcripts_folder_comes_back_in_home(home, chats):
    # A short project folder name, so the dashed name of the folder below stays within the file name limit
    transcripts = os.path.join(home.root, ".claude", "projects", "-w", ORDERS)
    os.makedirs(transcripts)
    with given("LOBBY coordinates, and AUDIT was started inside another chat's transcripts folder and closed"):
        lobby_coordinates(home, chats)
        seed(home, transcripts, AUDIT, [user(AUDIT, transcripts), assistant(AUDIT, transcripts),
                                        title(AUDIT, "AUDIT")], HOUR)
        chats.set_listing([chats.row("SHOP", pid=os.getpid(), session=SHOP)])
    with when("in a plain terminal, LOBBY brings AUDIT back"):
        launches = home.env["HUB_FAKE_LISTING"] + ".launches"
        env = {name: value for name, value in home.env.items() if name not in ("TERM_PROGRAM", "TMUX")}
        code, out, err = resume_while_it_comes_back(home, chats, AUDIT, "AUDIT",
                                                    lambda: os.path.exists(launches), env)
    with then("it resumes in home, since a chat in the transcripts folder can reach nothing else"):
        assert code == 0, err
        with open(launches) as handle:
            launch = json.loads(handle.readline())
        assert launch == {"args": ["--bg", "--resume", AUDIT, "--permission-mode", "auto", "--model", MODEL],
                          "cwd": home.root}
        assert "AUDIT is back" in out


def test_looking_first_means_no_stop(home, chats):
    with given("LOBBY coordinates and ORDERS closed an hour ago"):
        lobby_coordinates(home, chats)
        closed_chats(home, chats)
        step = f"python3 -I {shlex.quote(step_path(home))}"
    with when("LOBBY runs chats find for the topic, then starts a worker"):
        found = home.step("chats", "find", "order")
        looked = chats.tool("LOBBY", "Bash", {"command": f"{step} chats find order"})
        worker = chats.tool("LOBBY", "Agent", WORKER)
    with then("find lists ORDERS first, and the worker runs with no stop"):
        assert found.stdout.splitlines()[0].startswith(f"ORDERS\t{ORDERS}\t")
        assert looked.ran and worker.ran
    with when("the next user prompt starts a worker with no look first"):
        chats.send("LOBBY", "UserPromptSubmit", prompt="and the invoices")
        next_prompt = chats.tool("LOBBY", "Agent", WORKER)
    with then("the first fresh start is refused again"):
        assert next_prompt.refused
    launches = {
        "a claude launch with a name": 'claude -n ORDERS "Place the order"',
        "an osascript that types the launch into a new tab":
            "osascript -e 'tell application \"iTerm2\" to tell current window to create tab with default profile' "
            "-e 'tell current session of current window to write text \"cd x && claude -n ORDERS --model opus\"'",
        "a tmux window that runs it": 'tmux new-window "claude --name ORDERS"',
        "a full path to claude": "/opt/homebrew/bin/claude -n ORDERS",
        "a backtick substitution": "echo `claude -n ORDERS`",
        "a prompt that names other flags": 'claude -n ORDERS "Reorder, then print a summary with -p or -c"',
        "a quoted name value": 'claude --name="ORDERS"',
    }
    for shape, command in launches.items():
        with when(f"a new prompt, and LOBBY starts a chat with {shape}"):
            chats.send("LOBBY", "UserPromptSubmit", prompt="next one")
            result = chats.tool("LOBBY", "Bash", {"command": command})
        with then("it is refused with the closed chats"):
            assert result.refused and "ORDERS (session" in result.reason
    with when("a new prompt, and LOBBY resumes a chat, prints a summary, tails a file, greps and commits"):
        chats.send("LOBBY", "UserPromptSubmit", prompt="other things")
        plain = [chats.tool("LOBBY", "Bash", {"command": command}) for command in (
            f"claude --resume {ORDERS} -n ORDERS", 'claude -p "Summarize the log" --name NOTES',
            "tail -n 5 ~/.claude/x | grep -c ok", 'grep -rn "claude -n" .',
            "git commit -m 'Stop at claude -n'")]
        later = chats.tool("LOBBY", "Bash", {"command": "claude -n ORDERS"})
    with then("those run, and they do not count as a look, so the next launch is still refused"):
        assert all(result.ran for result in plain)
        assert later.refused
    with when("a new prompt, and LOBBY's own agent looks and then launches a chat"):
        chats.send("LOBBY", "UserPromptSubmit", prompt="more")
        agent_look = chats.tool("LOBBY", "Bash", {"command": f"{step} chats find order"}, agent_id="agent-1")
        agent_launch = chats.tool("LOBBY", "Bash", {"command": "claude -n ORDERS"}, agent_id="agent-1")
    with then("an agent's look does not count, and its launch is refused like the coordinator's"):
        assert agent_look.ran and agent_launch.refused


def test_a_look_through_a_shell_variable_or_any_path_counts(home, chats):
    with given("LOBBY coordinates and ORDERS closed an hour ago"):
        lobby_coordinates(home, chats)
        closed_chats(home, chats)
        script = step_path(home)
    looks = {
        "the step put in P and run as \"$P\"": f'P={script}\npython3 -I "$P" chats find order',
        "the step put in P and run as ${P}": f"export P='{script}'; python3 -I ${{P}} chats resume {ORDERS}",
        "the step's quoted full path": f'python3 -I "{script}" chats find order',
        "a relative path from the step's folder": f"cd {os.path.dirname(script)} && python3 -I hub_switch.py chats find order",
    }
    for shape, command in looks.items():
        with when(f"a new prompt, and LOBBY looks with {shape}, then starts a worker"):
            chats.send("LOBBY", "UserPromptSubmit", prompt="next one")
            looked = chats.tool("LOBBY", "Bash", {"command": command})
            worker = chats.tool("LOBBY", "Agent", WORKER)
        with then("both run, since LOBBY looked first"):
            assert looked.ran and worker.ran, shape
    not_looks = {
        "a variable that holds another script": f'P={script}; Q=/opt/tools/find.py; python3 -I "$Q" chats find order',
        "a variable set in no earlier part of the call": 'python3 -I "$P" chats find order',
        "a read of the step's own file": f"grep -n 'chats find' {script}",
        "a script whose name only ends in the step's name": "P=/opt/tools/old_hub_switch.py; "
                                                           'python3 -I "$P" chats find order',
    }
    for shape, command in not_looks.items():
        with when(f"a new prompt, and LOBBY runs {shape}, then starts a worker"):
            chats.send("LOBBY", "UserPromptSubmit", prompt="other things")
            ran = chats.tool("LOBBY", "Bash", {"command": command})
            worker = chats.tool("LOBBY", "Agent", WORKER)
        with then("the command runs but is no look, so the worker is refused"):
            assert ran.ran and worker.refused, shape
    with when("a new prompt, and LOBBY's own agent looks through P, then LOBBY starts a worker"):
        chats.send("LOBBY", "UserPromptSubmit", prompt="more")
        agent_look = chats.tool("LOBBY", "Bash", {"command": f'P={script}\npython3 -I "$P" chats find order'},
                                agent_id="agent-1")
        worker = chats.tool("LOBBY", "Agent", WORKER)
    with then("the agent's look does not count, so LOBBY's worker is refused"):
        assert agent_look.ran and worker.refused


def test_nothing_to_bring_back_changes_nothing(home, chats):
    with given("LOBBY coordinates, API is a topic chat, and ORDERS closed an hour ago"):
        lobby_coordinates(home, chats)
        closed_chats(home, chats)
        chats.start("API", title="API")
    with when("LOBBY starts each read-only agent, and API starts a worker of its own"):
        read_only = [chats.tool("LOBBY", "Agent", dict(WORKER, subagent_type=kind))
                     for kind in ("scout", "researcher", "reviewer", "critic", "planner")]
        topic = chats.tool("API", "Agent", WORKER)
    with then("every call runs"):
        assert all(result.ran for result in read_only) and topic.ran
    with when("resume_first is off and LOBBY starts a worker"):
        home.step("off", SWITCH)
        switched_off = chats.tool("LOBBY", "Agent", WORKER)
        home.step("on", SWITCH)
    with then("it runs"):
        assert switched_off.ran
    with when("LOBBY is renamed, so no coordinator runs, and it starts a worker"):
        chats.send("LOBBY", "UserPromptSubmit", prompt="hello", session_title="PLAIN")
        asleep = chats.tool("LOBBY", "Agent", WORKER)
        chats.send("LOBBY", "UserPromptSubmit", prompt="back", session_title="LOBBY")
    with then("it runs"):
        assert asleep.ran
    with when("the only transcripts are 40 days old, unnamed, a folder in place of a file, or broken lines"):
        projects = os.path.join(home.root, ".claude", "projects")
        os.rename(projects, projects + "-away")
        shop = folder_of(home, "shop")
        seed(home, shop, WEB, [user(WEB, shop), title(WEB, "WEB")], 40 * DAY)
        seed(home, shop, UNNAMED, [user(UNNAMED, shop)], HOUR)
        os.makedirs(transcript_path(home, shop, BROKEN))
        with open(transcript_path(home, shop, "00000000-0000-4000-8000-0000000000b8"), "wb") as handle:
            handle.write(b'\xff\xfe{"type": "custom-title", "customTitle": ["x"]}\n{"type":"custom-title",\n')
        nothing_named = chats.tool("LOBBY", "Agent", WORKER)
    with then("it runs, and nothing is logged as an error"):
        assert nothing_named.ran
    with when("the projects folder is missing"):
        os.rename(projects, projects + "-gone")
        no_folder = chats.tool("LOBBY", "Agent", WORKER)
    with then("it runs, and find prints that no closed chat was found"):
        assert no_folder.ran
        assert home.step("chats", "find").stdout.strip() == "No closed named chat was active in the last 30 days."


def test_matching_reads_transcripts_but_prints_none_of_them(home, chats, monkeypatch, capsys):
    with given("LOBBY coordinates, and every transcript holds sentinel words in its messages and titles"):
        lobby_coordinates(home, chats)
        closed_chats(home, chats)
    with when("LOBBY runs find, find --json, is refused once, and brings ORDERS back"):
        found = home.step("chats", "find", "order")
        as_json = home.step("chats", "find", "--json")
        refused = chats.tool("LOBBY", "Agent", WORKER)
        env = {name: value for name, value in home.env.items() if name not in ("TERM_PROGRAM", "TMUX")}
        launches = home.env["HUB_FAKE_LISTING"] + ".launches"
        code, out, err = resume_while_it_comes_back(home, chats, ORDERS, "ORDERS",
                                                    lambda: os.path.exists(launches), env)
    with then("each shows names, ids, times, folders and sizes, and no sentinel word"):
        assert refused.refused and code == 0
        rows = json.loads(as_json.stdout)
        assert [row["name"] for row in rows] == ["ORDERS", "BILLING"]
        assert set(rows[0]) == {"name", "session", "active", "folder", "size"}
        assert no_sentinel(found.stdout, found.stderr, as_json.stdout, as_json.stderr, refused.reason, out, err,
                           home.errors())
    with when("a transcript makes the guard fail"):
        for name, value in home.env.items():
            monkeypatch.setenv(name, value)
        spec = importlib.util.spec_from_file_location(
            "coordinator_handler_under_test", os.path.join(PLUGIN, "parts", "coordinator", "handler.py"))
        assert spec and spec.loader
        handler = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(handler)

        def broken(*args, **kwargs):
            raise ValueError(f"a transcript line held {SENTINELS[4]}")

        monkeypatch.setattr(handler.closed_chats, "closed_chats", broken)
        chats.send("LOBBY", "UserPromptSubmit", prompt="again")
        answer = handler_answer()
        handler.resume_first(chats.input("LOBBY", "PreToolUse", "Agent", WORKER), flags_for(handler), answer)
    with then("the call runs, and the error log holds one line with the error type and no sentinel"):
        assert answer.refusal is None
        printed = capsys.readouterr()
        lines = home.errors().splitlines()
        assert len(lines) == 1 and lines[0].endswith(f"{SWITCH} ValueError")
        assert no_sentinel(home.errors(), printed.out, printed.err)


GARDEN_JOB = {"description": "[sonnet] Fix the garden sensor job", "subagent_type": "worker",
              "prompt": "The garden sensor job in GARDEN stopped. Fix it."}


def garden_closed(home, chats):
    """LOBBY coordinates, and GARDEN closed an hour ago in a folder that is still there."""
    lobby_coordinates(home, chats)
    garden = folder_of(home, "garden")
    seed(home, garden, GARDEN, [user(GARDEN, garden), assistant(GARDEN, garden), title(GARDEN, "GARDEN")], HOUR)
    chats.set_listing([])
    return garden


def test_only_a_message_the_user_types_starts_the_check_again(home, chats):
    with given("LOBBY coordinates, and GARDEN closed an hour ago"):
        garden_closed(home, chats)
    with when("LOBBY starts a worker whose job names GARDEN, and sends it again"):
        first = chats.tool("LOBBY", "Agent", GARDEN_JOB)
        resent = chats.tool("LOBBY", "Agent", GARDEN_JOB)
    with then("the first is refused with GARDEN and the resend runs"):
        assert first.refused and f"GARDEN (session {GARDEN}," in first.reason
        assert resent.ran
    notices = {
        "a task notice": '<task-notification id="job-7">The sensor tests finished.</task-notification>',
        "a message from another chat": "Another Claude session sent a message:\nthe garden sensor is still down",
        "an agent's message": '<agent-message from="worker">GARDEN sensor notes are ready</agent-message>',
        "a scheduled round": "# Autonomous loop tick",
    }
    for kind, prompt in notices.items():
        with when(f"{kind} comes in as a prompt, and LOBBY starts the same worker"):
            chats.send("LOBBY", "UserPromptSubmit", prompt=prompt)
            after_notice = chats.tool("LOBBY", "Agent", GARDEN_JOB)
        with then("it runs, since the user typed nothing new"):
            assert after_notice.ran, after_notice.reason
    with when("the user types a new message, and LOBBY starts the same worker"):
        chats.send("LOBBY", "UserPromptSubmit", prompt="the garden sensor is down again")
        typed = chats.tool("LOBBY", "Agent", GARDEN_JOB)
    with then("it is refused once more with GARDEN"):
        assert typed.refused and f"GARDEN (session {GARDEN}," in typed.reason


def test_a_closed_chat_whose_folder_is_gone_is_not_named(home, chats):
    shed = os.path.join(home.root, "tmp", "pytest-of-sam", "shed")
    with given("LOBBY coordinates, GARDEN closed an hour ago, and SHED, a test chat, ran in a temp folder since removed"):
        garden = garden_closed(home, chats)
        seed(home, shed, SHED, [user(SHED, shed), assistant(SHED, shed), title(SHED, "SHED")], 2 * HOUR)
        assert not os.path.exists(shed)
    with when("LOBBY starts a worker whose job names only SHED"):
        shed_only = chats.tool("LOBBY", "Agent", {"description": "[sonnet] Tidy the shed", "subagent_type": "worker",
                                                  "prompt": "Tidy the SHED shelf list for acme."})
    with then("it runs, since SHED could not come back where it ran"):
        assert shed_only.ran, shed_only.reason
    with when("LOBBY starts a worker whose job names SHED and GARDEN"):
        both = chats.tool("LOBBY", "Agent", {"description": "[sonnet] Move the garden tools to the shed",
                                             "subagent_type": "worker",
                                             "prompt": "Move the GARDEN tools into the SHED."})
    with then("it is refused with GARDEN alone, and SHED is left out"):
        assert both.refused and f"GARDEN (session {GARDEN}, active 1 hour ago, folder {garden}," in both.reason
        assert "SHED" not in both.reason and SHED not in both.reason
    with and_("chats find still lists SHED, so it can be looked up by hand"):
        assert "SHED" in [line.split("\t")[0] for line in home.step("chats", "find", "shed").stdout.splitlines()]


def handler_answer():
    return importlib.import_module("hub.dispatch").Answer()


class flags_for:
    """The flags the guard reads, at their defaults, with the refusal text from the part's own folder."""

    def __init__(self, handler):
        self.handler = handler

    def runs(self, flag_id):
        return True

    def value(self, flag_id):
        return {"coordinator.name": "LOBBY", f"{SWITCH}.days": 30,
                f"{SWITCH}.owner_types": ["worker", "builder", "general-purpose", "claude"]}.get(flag_id)

    def text(self, flag_id):
        with open(os.path.join(PLUGIN, "parts", "coordinator", "text", "resume_first_refusal.md")) as handle:
            return handle.read().strip()


# timed steps: a step in the newest typed message that seems to run out of time adds a reminder to each start, and
# the model judges it. The check for closed chats that may own the work still runs, so a coding sentence that names
# a time costs one reminder line and never switches routing off.

TIMED = {
    "a checkout slot with minutes left": "the Moss Market checkout slot ends in 10 minutes, reorder the parts for acme",
    "a session that waits before it signs out": "my payment session waits for one step, do it before it signs me out",
    "a sign-in code": "the sign-in code expires in 2 minutes, then place the order",
    "a booking slot with time left": "the delivery slot has 5 minutes left, place the order",
    "a payment link that expires at an evening time": "the payment link expires at 9:30pm, pay the acme order",
    "a booking due by a clock time": "pay the Moss Market booking by 21:50",
    "a slot that ends at a clock time": "the delivery slot ends at 21:50, place the order",
    "a booking that ends at a morning hour": "the Moss Market booking ends at 10 a.m., pay it first",
    "a booking that closes at a morning time": "the booking closes at 10:15am, pay it first",
    "a slot that ends at a clock time with an h": "the delivery slot ends at 21:50h, place the order",
    "a booking to pay before a clock time": "pay the Moss Market booking before 21:50",
    "a checkout that stays open till a clock time": "keep the checkout open till 21:50 and place the order",
    "a code that is valid for minutes": "the sms code is valid for 5 minutes, enter it",
    "a booking that closes in words": "the booking window closes in ten minutes, pay it",
    "a cart that expires": "the cart expires in 10 minutes, pay it",
    "minutes left on the checkout": "I have 10 minutes left on the checkout, place the order",
    "an invoice due by a clock time": "pay the invoice by 17:00",
    "a slot that ends at a clock time with a dot": "the delivery slot ends at 21.50, place the order",
}
NEAR_MISSES = {
    "an expiry with no thing that expires": "the token count expires from the context, reorder the parts for acme",
    "a session that expires with no time": "fix the bug where the login session expires too early in the order page",
    "a timeout setting": "a session timeout of 10 minutes is too short for the order flow",
    "urgent dev work": "fix the sign-in bug in the order page urgently",
    "minutes with no ending": "the delivery tests for the order page run in 5 minutes",
    "urgent work that waits": "urgent: the review is still pending, fix the login bug",
    "a session that ends with no time": "save the notes before the session ends",
    "a count after at": "the checkout page breaks at 3 places, fix them",
    "a start index": "the session index should start at 0",
    "a version step": "bump the version by 1 for the session change",
    "a date that is off": "the booking page date is off by 1 day",
    "a place in a queue": "the ticket is at 1 of 4 in the queue",
    "a plan to close a ticket": "I am going to close the ticket",
    "a plan to end the session": "going to end the session now, save the ledger",
    "a plan to close several tickets": "I am going to close these tickets after the review",
    "a plan to close out a task": "going to close out the login task today",
    "a past failure at a clock time": "the payment webhook failed at 14:32, check the logs",
    "a past deploy at an hour": "the deploy at 10 pm broke the booking page",
    "a job that runs at a clock time": "the cron runs at 03:00 and the delivery report is empty",
    "a default expiry to change": "the session expires in 15 minutes by default, make it 60",
    "an expiry to set": "make the otp expire in 5 minutes instead of 10",
    "an ending with the thing after it": "the sprint ends soon, fix the checkout bug",
    "a sign-out with the thing after it": "save the notes before the user logs out of checkout",
    "an expiry inside quotes": "the payment banner says 'your session expires in 5 minutes', fix the typo",
    "an ending in a later sentence": "Fixed the checkout bug yesterday. The sprint ends soon",
}
# Coding sentences that the word lists still read as timed. The model judges the reminder, and routing stays on.
CODING = {
    "a test timeout": "the payment test times out in 30 seconds on CI",
    "a time in a report": "tickets created before 10:00 are missing from the report",
    "a time in a view": "show bookings until 18:00 in the calendar view",
    "a review due by a time": "review the booking spec by 10am tomorrow",
    "a cart to save before a sign-out": "save the cart before the user logs out of checkout",
}
RESEARCHER = {"description": "[sonnet] Look up the order slot", "subagent_type": "researcher",
              "prompt": "Find when the order slot for acme ends."}
REMINDER = "may name a step that runs out of time"


def test_a_timed_step_lets_the_coordinator_take_it_at_once_and_the_routing_check_still_runs(home, chats):
    with given("LOBBY coordinates and ORDERS, which owned the order work, closed an hour ago"):
        lobby_coordinates(home, chats)
        closed_chats(home, chats)
    for kind, prompt in TIMED.items():
        with when(f"the user types {kind}, and LOBBY runs its own step, then launches ORDERS twice"):
            chats.send("LOBBY", "UserPromptSubmit", prompt=prompt)
            own = chats.tool("LOBBY", "Bash", {"command": "open https://example.com/checkout"})
            launch = chats.tool("LOBBY", "Bash", {"command": 'claude -n ORDERS "Place the order"'})
            again = chats.tool("LOBBY", "Bash", {"command": 'claude -n ORDERS "Place the order"'})
            agent_launch = chats.tool("LOBBY", "Bash", {"command": "claude -n ORDERS"}, agent_id="agent-1")
        with then("its own step runs at once with no reminder, since the routing check never holds one back"):
            assert own.ran and REMINDER not in own.context, prompt
        with and_("the first launch is held back once with ORDERS, and the resend runs with the reminder"):
            assert launch.refused and "ORDERS (session" in launch.reason, prompt
            assert again.ran and REMINDER in again.context, prompt
            assert agent_launch.ran and REMINDER not in agent_launch.context


def test_an_agent_start_during_a_timed_step_gets_a_reminder_the_coordinator_judges(home, chats):
    with given("LOBBY coordinates and ORDERS closed an hour ago"):
        lobby_coordinates(home, chats)
        closed_chats(home, chats)
    with when("the user types that the checkout slot ends in 10 minutes, and LOBBY starts a worker twice, a "
              "researcher and a launch"):
        chats.send("LOBBY", "UserPromptSubmit", prompt=TIMED["a checkout slot with minutes left"])
        worker = chats.tool("LOBBY", "Agent", WORKER)
        again = chats.tool("LOBBY", "Agent", WORKER)
        researcher = chats.tool("LOBBY", "Agent", RESEARCHER)
        launch = chats.tool("LOBBY", "Bash", {"command": "claude -n ORDERS"})
    with then("the routing check holds the first worker back once with ORDERS, as for any message"):
        assert worker.refused and "ORDERS (session" in worker.reason
    with and_("each start that runs carries the reminder, which quotes the words and leaves the judgement to LOBBY"):
        for start in (again, researcher, launch):
            assert start.ran, start.reason
            assert REMINDER in start.context and '("ends in 10 minutes")' in start.context
            assert "If it does, take that step yourself first" in start.context
            assert "If it does not" in start.context
    with and_("an agent's own call gets no reminder"):
        inner = chats.tool("LOBBY", "Agent", RESEARCHER, agent_id="agent-1")
        assert inner.ran and REMINDER not in inner.context
    with when("a task notice comes in as a prompt, and LOBBY starts the worker again"):
        chats.send("LOBBY", "UserPromptSubmit",
                   prompt='<task-notification id="job-7">The order notes are ready.</task-notification>')
        after_notice = chats.tool("LOBBY", "Agent", WORKER)
    with then("the step is still open, since the user typed nothing new"):
        assert after_notice.ran and REMINDER in after_notice.context
    with when("the user types a normal message, and LOBBY starts the worker twice"):
        chats.send("LOBBY", "UserPromptSubmit", prompt="and the invoices for acme")
        normal = chats.tool("LOBBY", "Agent", WORKER)
        normal_again = chats.tool("LOBBY", "Agent", WORKER)
    with then("the routing check holds it back once again, and no start carries the reminder"):
        assert normal.refused and "ORDERS (session" in normal.reason
        assert normal_again.ran and REMINDER not in normal.context + normal_again.context
    with when("the reminder text is missing, the user types a timed step again, and LOBBY starts the worker twice"):
        os.unlink(os.path.join(home.plugin, "parts", "coordinator", "text", "timed_step_first.md"))
        chats.send("LOBBY", "UserPromptSubmit", prompt=TIMED["a sign-in code"])
        broken = home.send("claude_code", "PreToolUse", chats.input("LOBBY", "PreToolUse", "Agent", WORKER),
                           errors_expected=True)
        broken_errors = home.errors().splitlines()
        broken_again = home.send("claude_code", "PreToolUse", chats.input("LOBBY", "PreToolUse", "Agent", WORKER),
                                 errors_expected=True)
    with then("the failed reminder never skips the routing check, which still holds the first back once with ORDERS"):
        assert broken.refused and "ORDERS (session" in broken.reason
        assert len(broken_errors) == 1 and broken_errors[0].endswith(f"{SWITCH} FileNotFoundError")
    with and_("the resend runs with no reminder"):
        assert broken_again.ran and REMINDER not in broken_again.context, broken_again.reason


def test_a_normal_message_or_a_near_miss_keeps_the_routing_check(home, chats):
    with given("LOBBY coordinates and ORDERS closed an hour ago"):
        lobby_coordinates(home, chats)
        closed_chats(home, chats)
    for kind, prompt in {"a normal message": "reorder the parts for acme", **NEAR_MISSES}.items():
        with when(f"the user types {kind}, and LOBBY starts a worker and sends it again"):
            chats.send("LOBBY", "UserPromptSubmit", prompt=prompt)
            first = chats.tool("LOBBY", "Agent", WORKER)
            again = chats.tool("LOBBY", "Agent", WORKER)
        with then("the first is held back once with ORDERS, as before, and neither carries the reminder"):
            assert first.refused and "ORDERS (session" in first.reason, prompt
            assert again.ran and REMINDER not in first.context + again.context, prompt


def test_a_coding_sentence_that_names_a_time_keeps_the_routing_check_and_only_adds_the_reminder(home, chats):
    with given("LOBBY coordinates and ORDERS closed an hour ago"):
        lobby_coordinates(home, chats)
        closed_chats(home, chats)
    for kind, prompt in CODING.items():
        with when(f"the user types {kind}, and LOBBY starts a worker and sends it again"):
            chats.send("LOBBY", "UserPromptSubmit", prompt=prompt)
            first = chats.tool("LOBBY", "Agent", WORKER)
            again = chats.tool("LOBBY", "Agent", WORKER)
        with then("the routing check still holds the first back once with ORDERS"):
            assert first.refused and "ORDERS (session" in first.reason, prompt
        with and_("the resend carries the reminder, which tells LOBBY to go on as usual when the step is not timed"):
            assert again.ran and REMINDER in again.context, prompt
            assert "such as a test timeout or a time in a report, go on as usual" in again.context


def test_a_timed_step_ends_half_an_hour_after_the_user_typed_it(home, chats):
    with given("LOBBY coordinates and ORDERS closed an hour ago"):
        lobby_coordinates(home, chats)
        closed_chats(home, chats)
    with when("the user types that the booking ends at 9:30 pm, and LOBBY starts a worker twice 29 minutes later"):
        chats.send("LOBBY", "UserPromptSubmit", prompt="the Moss Market booking ends at 9:30 pm, pay it first")
        home.env["HUB_TEST_NOW"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW_EPOCH + 29 * 60))
        held = chats.tool("LOBBY", "Agent", WORKER)
        early = chats.tool("LOBBY", "Agent", WORKER)
    with then("the routing check holds the first back once, and the resend runs with the reminder, pm kept"):
        assert held.refused and "ORDERS (session" in held.reason
        assert early.ran and '("ends at 9:30 pm")' in early.context, early.reason
    with when("31 minutes have passed with no new typed message, and LOBBY starts the worker again"):
        home.env["HUB_TEST_NOW"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW_EPOCH + 31 * 60))
        late = chats.tool("LOBBY", "Agent", WORKER)
    with then("the step counts as gone, so the start runs with no reminder"):
        assert late.ran and REMINDER not in late.context, late.reason

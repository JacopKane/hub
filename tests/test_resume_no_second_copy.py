"""chats resume never starts a second copy of a chat that runs.

HUB, API and WEB run in panes of a private tmux server, and DOCS runs only in
the background. Each `claude` is the stand-in from tests/fakes/claude_restart.py,
which also serves the chat listing and can make it fail. No real chat,
terminal or tmux session is touched.
"""
import os
import subprocess
import sys

from chats import SESSIONS
from conftest import load_fixture
from steps import and_, given, then, when
from test_no_idle import seed_transcript
from test_restart import World, wait_for

WORKER = {"description": "[sonnet] Write the API docs", "subagent_type": "worker",
          "prompt": "Write the docs for the API and report."}


def resume_from_hub(home, world, session):
    """Run chats resume as HUB would, from HUB's own tmux pane, so a resumed chat opens in a window beside it."""
    env = dict(home.env, TMUX="hub-test", TMUX_PANE=world.panes["HUB"][1], HUB_CHATS_RESUME_WAIT="10")
    return subprocess.run([sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"), "chats", "resume",
                           session], cwd=home.work, env=env, capture_output=True, text=True, timeout=60)


def starts(world):
    """The chats the stand-in `claude` started or resumed, as (event, name, session)."""
    return [(line["event"], line["name"], line["session"]) for line in world.events()
            if line["event"] in ("start", "resume")]


def hub_input(home, event, **values):
    data = load_fixture("claude_code", "PreToolUse.Bash.json")
    for key in ("tool_name", "tool_input", "tool_use_id"):
        data.pop(key, None)
    data.update(session_id=SESSIONS["HUB"], cwd=home.work, hook_event_name=event, session_title="HUB", **values)
    return data


def listing_fails(home, world, failing):
    marker = os.path.join(world.chats, "listing-fails")
    if failing:
        open(marker, "w").close()
    elif os.path.exists(marker):
        os.unlink(marker)
    cache = os.path.join(home.state, "sessions", "listing.json")
    if os.path.exists(cache):
        os.unlink(cache)


def test_resume_refuses_when_the_listing_fails_and_finds_a_running_chat_by_session_even_renamed_or_only_in_the_background(
        home, tmp_path):
    world = World(home, tmp_path)
    try:
        with given("HUB and API run in tmux panes, DOCS runs only in the background, and WEB is closed"):
            world.start("API", "tmux")
            world.start("HUB", "tmux")
            world.start("DOCS", "background")
            for name in ("API", "DOCS", "WEB"):
                seed_transcript(home, SESSIONS[name], name)
            world.status("WEB", "", suffix=".drops-name")  # WEB comes back under its short id, not its name
            before = starts(world)
        with when("the chat listing fails, and HUB asks to resume API"):
            listing_fails(home, world, True)
            blind = resume_from_hub(home, world, SESSIONS["API"])
        with then("resume starts nothing and says it could not read the listing"):
            assert blind.returncode == 1, blind.stdout + blind.stderr
            assert "could not read the chat listing" in blind.stderr and "Nothing was started" in blind.stderr
            assert starts(world) == before
        with and_("chats find says the listing failed instead of listing API and DOCS as closed"):
            found = home.step("chats", "find", check=False)
            assert found.returncode == 1 and "listing" in found.stderr
            assert "API" not in found.stdout and "DOCS" not in found.stdout
        with and_("HUB's worker call is not refused with a list of closed chats that in fact run"):
            home.send("claude_code", "UserPromptSubmit", hub_input(home, "UserPromptSubmit", prompt="next"))
            worker = home.send("claude_code", "PreToolUse",
                               hub_input(home, "PreToolUse", tool_name="Agent", tool_input=WORKER,
                                         tool_use_id="toolu_resume1"))
            assert not worker.refused, worker.reason
        with when("the listing works again, API was renamed in its tab, and HUB asks to resume API and DOCS"):
            listing_fails(home, world, False)
            world.type("API", "/rename API-RENAMED")
            wait_for(lambda: world.row("API")["name"] == "API-RENAMED", "API's row to show its new name")
            renamed = resume_from_hub(home, world, SESSIONS["API"])
            background = resume_from_hub(home, world, SESSIONS["DOCS"])
        with then("both are found by their session and reported as running, and nothing is started"):
            assert renamed.returncode == 0, renamed.stderr
            assert "API already runs" in renamed.stdout and "SendMessage to API-RENAMED" in renamed.stdout
            assert background.returncode == 0, background.stderr
            assert "DOCS already runs" in background.stdout
            assert starts(world) == before
        with when("a restart runs, holding its lock with a live pid, and HUB asks to resume WEB"):
            lock = os.path.join(home.state, "restart", "lock")
            os.makedirs(os.path.dirname(lock), exist_ok=True)
            with open(lock, "w") as handle:
                handle.write(str(os.getpid()))
            during_restart = resume_from_hub(home, world, SESSIONS["WEB"])
            os.unlink(lock)
        with then("resume starts nothing and says a restart runs"):
            assert during_restart.returncode == 1
            assert "A restart or shutdown runs now" in during_restart.stderr
            assert starts(world) == before
        with when("the restart has ended and HUB resumes WEB, which comes back under its short id"):
            back = resume_from_hub(home, world, SESSIONS["WEB"])
        with then("WEB is found by its session and reported back, in one new window beside HUB"):
            assert back.returncode == 0, back.stderr
            assert "WEB is back" in back.stdout and f"SendMessage to {SESSIONS['WEB'][-8:]}" in back.stdout
            assert starts(world) == [*before, ("resume", SESSIONS["WEB"][-8:], SESSIONS["WEB"])]
            assert home.errors() == ""
    finally:
        world.close()

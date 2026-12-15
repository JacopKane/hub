"""The view stays on, or comes back to, the coordinator chat (HUB) when hub opens or closes a tab.

chats resume opens the new tab or window in the background, so the tab and
the window the user had in front stay there. When a shutdown, or a restart
whose resume failed, closes the tab that was in front, the view goes back to
HUB, but only while exactly one HUB runs, the closed tab did not belong to a
HUB, and coordinator.return_focus is on. A chat that shuts itself down sends the
view to HUB too. A tab closed in the background leaves the view alone.

tmux is real, on the private servers of tests/test_restart.py, with a
control-mode client attached, so its session counts as one the user looks
at. iTerm is the osascript fake in tests/fakes/os_tools.py, whose
front.json holds iTerm's windows and the tab in front of each. Shutdowns
take no --no-upgrade, since a shutdown never upgrades and refuses it.
"""
import json
import os
import subprocess
import sys

from chats import SESSIONS
from steps import and_, given, then, when
from test_no_idle import seed_transcript
from test_restart import REAL_TMUX, wait_for, world  # noqa: F401  (the fixture)


def attach(world):
    """A control-mode client on session main of the restart's tmux server, as a user's terminal would be."""
    return subprocess.Popen([REAL_TMUX, "-L", world.servers["r"], "-f", os.devnull, "-C", "attach", "-t", "main"],
                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=world.home.env)


def detach(client):
    client.stdin.close()
    client.terminate()
    client.wait(timeout=10)


def window_of_pane(world, name):
    server, pane, _tty = world.panes[name]
    return world.tmux(server, "display-message", "-p", "-t", pane, "#{window_id}")


def device(tty):
    """The major:minor of a tty, so a session record and a pane can be compared on macOS and Linux alike.

    On Linux the record holds the major:minor that /proc gives, such as 136:4,
    and on macOS the name ps gives, such as ttys004. tmux and iTerm give a path.
    """
    if ":" in tty and tty.replace(":", "").isdigit():
        return tty
    path = tty if tty.startswith("/dev/") else "/dev/" + tty
    try:
        number = os.stat(path).st_rdev
    except OSError:
        return path
    return f"{os.major(number)}:{os.minor(number)}"


def window_of_chat(world, name):
    """The tmux window that holds the chat's tty now, found from its session record."""
    tty = device(world.record(name)["tty"])
    for line in world.tmux("r", "list-panes", "-a", "-F", "#{pane_tty} #{window_id}").splitlines():
        pane_tty, window = line.split()
        if device(pane_tty) == tty:
            return window
    return None


def in_view(world):
    """The window the user sees in session main."""
    return world.tmux("r", "display-message", "-p", "-t", "main", "#{window_id}")


def look_at(world, *windows):
    """The user goes to each window in turn, so the one before the last is where tmux falls back on a close."""
    for window in windows:
        world.tmux("r", "select-window", "-t", window)


def shut_down(world, name, caller="HUB"):
    world.answer(name, "ready", "--for", "shutdown")
    words = ("--only", name, "--wait", "0.1", *(("--caller", SESSIONS[caller]) if caller else ()))
    _started, _report, results = world.run_to_end(*words, verb="shutdown")
    return results


def resume(world, session, env):
    return subprocess.run([sys.executable, os.path.join(world.home.plugin, "lib", "hub_switch.py"), "chats",
                           "resume", session], cwd=world.home.work, env=env, capture_output=True, text=True,
                          timeout=60)


def tmux_env(world):
    return dict(world.home.env, TMUX="hub-test", TMUX_PANE=world.panes["HUB"][1], HUB_CHATS_RESUME_WAIT="10")


def test_in_tmux_a_resume_keeps_the_view_and_closing_the_window_in_front_brings_it_back_to_hub(world):
    with given("API and HUB run in tmux windows, HUB is in view, and WEB is closed"):
        world.start("API", "tmux")
        world.start("HUB", "tmux")
        client = attach(world)
    try:
        seed_transcript(world.home, SESSIONS["WEB"], "WEB")
        assert world.record("HUB").get("coordinator") is True
        hub, api = window_of_pane(world, "HUB"), window_of_pane(world, "API")
        assert in_view(world) == hub
        with when("HUB resumes WEB"):
            back = resume(world, SESSIONS["WEB"], tmux_env(world))
        with then("WEB comes back in a new window, and the view stays on HUB"):
            assert back.returncode == 0, back.stderr
            assert "WEB is back" in back.stdout
            web = wait_for(lambda: world.record("WEB") and window_of_chat(world, "WEB"), "WEB's window")
            assert web not in (hub, api)
            assert in_view(world) == hub
        with when("the user goes to API and then to WEB, and a shutdown closes WEB's window while it is in view"):
            look_at(world, api, web)
            results = shut_down(world, "WEB")
        with then("WEB's window is closed and the view is back on HUB, not on API where tmux would fall back"):
            assert results["WEB"] == "stopped, not resumed; its tab was closed"
            assert web not in world.tmux("r", "list-windows", "-t", "main", "-F", "#{window_id}").split()
            assert in_view(world) == hub
        with when("the user goes to API, and a shutdown closes HUB's other chat in the background"):
            world.start("DOCS", "tmux")
            docs = window_of_pane(world, "DOCS")
            look_at(world, api)
            results = shut_down(world, "DOCS")
        with then("DOCS's window is closed and the view stays on API"):
            assert results["DOCS"] == "stopped, not resumed; its tab was closed"
            assert not world.tab_open("DOCS")
            assert in_view(world) == api
            assert docs != api
    finally:
        detach(client)


def test_in_tmux_the_view_stays_put_with_the_switch_off_two_coordinators_or_none(world):
    with given("API, WEB, LOBBY and HUB run in tmux windows, a spare shell window is open, and the user looks on"):
        for name in ("API", "WEB", "LOBBY", "HUB"):
            world.start(name, "tmux")
        world.open_pane("SPARE", "tmux")
        client = attach(world)
    try:
        spare = window_of_pane(world, "SPARE")
        with when("coordinator.return_focus is off, and a shutdown closes WEB while it is in view"):
            world.home.step("off", "coordinator.return_focus")
            look_at(world, spare, window_of_pane(world, "WEB"))
            results = shut_down(world, "WEB")
        with then("WEB's window is closed and the view stays where tmux put it"):
            assert results["WEB"] == "stopped, not resumed; its tab was closed"
            assert in_view(world) == spare
        with when("the switch is on again, DOCS also runs under the name HUB, and a shutdown closes API in view"):
            world.home.step("on", "coordinator.return_focus")
            world.open_pane("DOCS", "tmux")
            world.type("DOCS", f"cd {world.home.work} && claude --session-id {SESSIONS['DOCS']} -n HUB")
            wait_for(lambda: (world.record("DOCS") or {}).get("coordinator"), "DOCS to count as a coordinator")
            look_at(world, spare, window_of_pane(world, "API"))
            results = shut_down(world, "API")
        with then("API's window is closed and the view stays where tmux put it, since hub can not tell which HUB"):
            assert results["API"] == "stopped, not resumed; its tab was closed"
            assert in_view(world) == spare
        with when("both chats named HUB are shut down, and then LOBBY's window is closed while it is in view"):
            for name in ("HUB", "DOCS"):
                world.answer(name, "ready", "--for", "shutdown")
            world.run_to_end("--only", "HUB", "--wait", "0.1", verb="shutdown")
            wait_for(lambda: not world.record("HUB") and not world.record("DOCS"), "both HUB chats to end")
            look_at(world, spare, window_of_pane(world, "LOBBY"))
            results = shut_down(world, "LOBBY", caller=None)
        with then("LOBBY's window is closed and the view stays where tmux put it"):
            assert results["LOBBY"] == "stopped, not resumed; its tab was closed"
            assert in_view(world) == spare
    finally:
        detach(client)


def test_in_tmux_a_failed_resume_closes_the_window_in_view_and_brings_the_view_back_to_hub(world):
    with given("API, WEB and HUB run in tmux windows, WEB's resume will fail, and the user went to API, then WEB"):
        world.home.env.update(HUB_RESTART_RESUME_WAIT="2", HUB_RESTART_RESUME_IDLE_WAIT="3",
                              HUB_RESTART_CLOSE_SETTLE="0.5")
        for name in ("API", "WEB", "HUB"):
            world.start(name, "tmux")
        world.status("WEB", "", ".resume-fails")
        client = attach(world)
    try:
        hub, api, web = (window_of_pane(world, name) for name in ("HUB", "API", "WEB"))
        look_at(world, api, web)
        with when("HUB restarts WEB alone, without an upgrade"):
            world.answer("WEB", "ready")
            _started, _report, results = world.run_to_end("--only", "WEB", "--caller", SESSIONS["HUB"],
                                                          "--no-upgrade", "--wait", "0.1")
        with then("WEB is not back, its window is closed, and the view is on HUB, not on API"):
            assert results["WEB"].startswith("NOT BACK")
            assert "its tab was closed after the resume did not bring it back" in results["WEB"]
            assert web not in world.tmux("r", "list-windows", "-t", "main", "-F", "#{window_id}").split()
            assert in_view(world) == hub
    finally:
        detach(client)


def test_in_tmux_hub_shutting_itself_down_leaves_the_view_alone_while_a_second_hub_runs(world):
    with given("API and HUB run in tmux windows, DOCS also runs under the name HUB, the user went to API, then HUB, "
               "and every chat is asked before a stop"):
        world.home.step("set", "restart.idle_without_answer", "never")
        world.start("API", "tmux")
        world.start("HUB", "tmux")
        world.open_pane("DOCS", "tmux")
        world.type("DOCS", f"cd {world.home.work} && claude --session-id {SESSIONS['DOCS']} -n HUB")
        wait_for(lambda: (world.record("DOCS") or {}).get("coordinator"), "DOCS to count as a coordinator")
        client = attach(world)
    try:
        hub, api, docs = (window_of_pane(world, name) for name in ("HUB", "API", "DOCS"))
        look_at(world, api, hub)
        with when("HUB answers ready, DOCS does not, and HUB shuts down the chats named HUB"):
            world.answer("HUB", "ready", "--for", "shutdown")
            _started, _report, results = world.run_to_end("--only", "HUB", "--caller", SESSIONS["HUB"],
                                                          "--wait", "0.1", verb="shutdown")
        with then("HUB stops last and its window is closed, while DOCS still runs as the one coordinator"):
            assert results["HUB-" + SESSIONS["HUB"][:8]] == "stopped last (the calling chat), not resumed; its tab was closed"
            assert hub not in world.tmux("r", "list-windows", "-t", "main", "-F", "#{window_id}").split()
            assert world.record("DOCS").get("coordinator") and world.tab_open("DOCS")
        with and_("the view stays where tmux put it, on API, and does not jump to DOCS"):
            assert in_view(world) == api != docs
    finally:
        detach(client)


def test_in_tmux_a_second_hub_that_did_not_answer_is_asked_and_kept_even_when_idle_chats_close_without_a_question(
        world):
    with given("HUB runs in a tmux window, DOCS also runs under the name HUB and is idle, and idle chats close "
               "without a question, the default"):
        world.start("HUB", "tmux")
        world.open_pane("DOCS", "tmux")
        world.type("DOCS", f"cd {world.home.work} && claude --session-id {SESSIONS['DOCS']} -n HUB")
        wait_for(lambda: (world.record("DOCS") or {}).get("coordinator"), "DOCS to count as a coordinator")
        seed_transcript(world.home, SESSIONS["DOCS"], "HUB")
        docs_pid = world.record("DOCS")["pid"]
    with when("HUB answers ready, DOCS does not, and HUB plans a shutdown of the chats named HUB"):
        world.answer("HUB", "ready", "--for", "shutdown")
        words = ("--only", "HUB", "--caller", SESSIONS["HUB"])
        rows = json.loads(world.restart("plan", "--json", "--shutdown", *words).stdout)
    with then("the plan keeps DOCS and asks it, because it is a coordinator chat too"):
        # Both chats show as HUB, so DOCS is found by its session.
        docs = next(row for row in rows if row["session"] == SESSIONS["DOCS"])
        assert docs["action"] == "leave" and docs["why"] == \
            "it did not answer ready, and it is asked because it is a coordinator chat, where the user may be at work"
    with when("HUB shuts down the chats named HUB"):
        _started, _report, results = world.run_to_end(*words, "--wait", "0.1", verb="shutdown")
    with then("HUB stops last, and DOCS still runs in its tab"):
        assert results["HUB-" + SESSIONS["HUB"][:8]] == "stopped last (the calling chat), not resumed; its tab was closed"
        assert world.record("DOCS")["pid"] == docs_pid and world.tab_open("DOCS")


def test_in_tmux_a_chat_that_shuts_itself_down_in_view_sends_the_view_to_hub(world):
    with given("API and HUB run in tmux windows, a spare shell window is open, and the user went to it, then API"):
        world.start("API", "tmux")
        world.start("HUB", "tmux")
        world.open_pane("SPARE", "tmux")
        client = attach(world)
    try:
        hub, api, spare = (window_of_pane(world, name) for name in ("HUB", "API", "SPARE"))
        look_at(world, spare, api)
        with when("API answers ready and shuts itself down"):
            world.answer("API", "ready", "--for", "shutdown")
            _started, _report, results = world.run_to_end("--only", "API", "--caller", SESSIONS["API"],
                                                          "--wait", "0.1", verb="shutdown")
        with then("API stops last and its window is closed"):
            assert results["API"] == "stopped last (the calling chat), not resumed; its tab was closed"
            assert api not in world.tmux("r", "list-windows", "-t", "main", "-F", "#{window_id}").split()
        with and_("the view is on HUB, not on the spare window where tmux would fall back"):
            assert in_view(world) == hub
    finally:
        detach(client)


def front(world):
    with open(os.path.join(world.tools, "front.json")) as handle:
        return json.load(handle)


def set_front(world, windows):
    with open(os.path.join(world.tools, "front.json"), "w") as handle:
        json.dump(windows, handle)


def test_in_iterm_a_resume_keeps_the_users_window_and_closing_the_tab_in_front_selects_hub_behind_it(world):
    with given("the user looks at DOCS's tab in the front iTerm window, which has a spare tab too, HUB's window "
               "is behind it, and WEB is closed"):
        world.start("HUB", "iterm")
        world.start("DOCS", "iterm")
        seed_transcript(world.home, SESSIONS["WEB"], "WEB")
        set_front(world, [{"sessions": ["ITERM-DOCS", "ITERM-SPARE"], "current": "ITERM-DOCS"},
                          {"sessions": ["ITERM-HUB"], "current": "ITERM-HUB"}])
    with when("HUB resumes WEB, and iTerm brings the window of the new tab to the front"):
        env = {name: value for name, value in world.home.env.items() if name not in ("TMUX", "TMUX_PANE")}
        env.update(TERM_PROGRAM="iTerm.app", ITERM_SESSION_ID="w0t0p0:ITERM-HUB", HUB_CHATS_RESUME_WAIT="10")
        back = resume(world, SESSIONS["WEB"], env)
    with then("WEB comes back in a new tab of HUB's window, behind HUB's tab, and DOCS's window stays in front"):
        assert back.returncode == 0, back.stderr
        assert "WEB is back" in back.stdout
        [docs_window, hub_window] = front(world)
        assert docs_window == {"sessions": ["ITERM-DOCS", "ITERM-SPARE"], "current": "ITERM-DOCS"}
        assert hub_window["current"] == "ITERM-HUB" and len(hub_window["sessions"]) == 2
        web = hub_window["sessions"][1]
    with when("the user picks WEB's tab in HUB's window, stays in DOCS's window, and a shutdown closes DOCS's tab"):
        set_front(world, [docs_window, dict(hub_window, current=web)])
        results = shut_down(world, "DOCS")
    with then("DOCS's tab is closed, and HUB's window is in front again with HUB's tab selected"):
        assert results["DOCS"] == "stopped, not resumed; its tab was closed"
        assert front(world) == [{"sessions": ["ITERM-HUB", web], "current": "ITERM-HUB"},
                                {"sessions": ["ITERM-SPARE"], "current": "ITERM-SPARE"}]
        selected = [call for call in world.osascript_calls() if "select each_session" in call]
        assert len(selected) == 1 and 'if id of each_session is "ITERM-HUB"' in selected[0]
    with and_("hub sends iTerm no activate"):
        assert not [call for call in world.osascript_calls() if "activate" in call]
    with when("the user stays on HUB's tab, and a shutdown closes WEB's tab behind it"):
        results = shut_down(world, "WEB")
    with then("WEB's tab is closed, and nothing is selected again"):
        assert results["WEB"] == "stopped, not resumed; its tab was closed"
        assert front(world) == [{"sessions": ["ITERM-HUB"], "current": "ITERM-HUB"},
                                {"sessions": ["ITERM-SPARE"], "current": "ITERM-SPARE"}]
        assert len([call for call in world.osascript_calls() if "select each_session" in call]) == 1


def test_in_iterm_with_no_current_window_a_resume_still_types_in_its_new_tab(world):
    with given("HUB runs in an iTerm window, WEB is closed, and iTerm has no current window, as after its front "
               "window closed while it sat behind another app"):
        world.start("HUB", "iterm")
        seed_transcript(world.home, SESSIONS["WEB"], "WEB")
        set_front(world, [{"sessions": ["ITERM-HUB"], "current": "ITERM-HUB"}])
        open(os.path.join(world.tools, "no-current-window"), "w").close()
    with when("HUB resumes WEB"):
        env = {name: value for name, value in world.home.env.items() if name not in ("TMUX", "TMUX_PANE")}
        env.update(TERM_PROGRAM="iTerm.app", ITERM_SESSION_ID="w0t0p0:ITERM-HUB", HUB_CHATS_RESUME_WAIT="10")
        back = resume(world, SESSIONS["WEB"], env)
    with then("WEB comes back in the new tab of HUB's window, behind HUB's tab, not in the background"):
        assert back.returncode == 0, back.stderr
        assert "WEB is back" in back.stdout
        [hub_window] = front(world)
        assert hub_window["current"] == "ITERM-HUB" and len(hub_window["sessions"]) == 2
        with open(os.path.join(world.tools, "iterm.json")) as handle:
            new_tab = next(row for row in json.load(handle) if row[0] == hub_window["sessions"][1])
        record = wait_for(lambda: world.record("WEB"), "WEB's session record")
        assert device(record["tty"]) == device(new_tab[1])

"""The coordinator leaves none of its chats idle with no next step.

HUB coordinates. Its chats are the chats it started with a `claude -n`
launch, brought back with chats resume, or sent work with the idle notice
(notify_when_idle), and HUB itself is left out. The chat listing is the fake
`claude agents --json`, so no real chat is touched. Each user prompt names
HUB's idle chats that have no open wait, a turn end is held once while one is
idle and HUB has not acted on it in that prompt, a send to one without the
idle notice is refused once, and chats dispose closes one safely through
restart's shutdown after it said it is ready. There is no timer: a wait ends
with the chat's message or idle notice, when the chat is seen working, or
five minutes after the send at the next check.
"""
import calendar
import calendar
import json
import os
import re
import time

import pytest

from chats import SESSIONS, Chats
from conftest import load_fixture
from steps import and_, given, then, when

NOW = "2026-03-02T14:00:00Z"
NOW_EPOCH = calendar.timegm(time.strptime(NOW, "%Y-%m-%dT%H:%M:%SZ"))
SWITCH = "coordinator.idle_sweep"
OWN = "00000000-0000-4000-8000-0000000000c1"
POPUP = "00000000-0000-4000-8000-0000000000c2"
JOB = "00000000-0000-4000-8000-0000000000c3"
UNNAMED = "00000000-0000-4000-8000-0000000000c4"
BACKGROUND = "00000000-0000-4000-8000-0000000000c5"
SECOND_API = "00000000-0000-4000-8000-0000000000c6"
SENTINELS = ["zebracorn", "quokkafern", "marmotlilac"]


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def at(minutes):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW_EPOCH + minutes * 60))


def hub_coordinates(home, chats, restart=True, demo_refusal=False):
    home.install(demo_refusal=demo_refusal)
    if restart:
        home.step("on", "restart")
    home.env.update(HUB_TEST_NOW=NOW, TZ="UTC")
    chats.start("HUB", title="HUB")


def listing(chats, *rows):
    """HUB's own row is always there, idle, and is never named."""
    chats.set_listing([chats.row("HUB", pid=os.getpid()), *rows])


def idle(chats, name, session=None, status="idle", kind="interactive"):
    return chats.row(name, pid=os.getpid(), status=status, kind=kind, session=session)


def prompt(chats, text="what is next?"):
    return chats.send("HUB", "UserPromptSubmit", prompt=text)


def send(chats, to, flagged=True, message="Take the next step and report."):
    tool_input = {"to": to, "message": message, "summary": "next step"}
    if flagged:
        tool_input["notify_when_idle"] = True
    return chats.tool("HUB", "SendMessage", tool_input)


def turn_end(chats, again=False):
    return chats.send("HUB", "Stop", last_assistant_message="Done for now.", stop_hook_active=again)


def held(result):
    return result.output.get("decision") == "block"


def state(home):
    path = os.path.join(home.state, "coordinator_idle.json")
    if not os.path.exists(path):
        return {}
    with open(path) as handle:
        return json.load(handle)


def text(home, file_name, **values):
    path = os.path.join(home.plugin, "parts", "coordinator", "text", file_name)
    with open(path) as handle:
        line = handle.read().strip()
    return line.replace("{{step}}", step(home)).format(**values)


def step(home):
    return "python3 -I " + os.path.join(home.plugin, "lib", "hub_switch.py")


def close(home):
    return " " + text(home, "idle_close.md")


def named(*names):
    own_sessions = {"PAIR": TWIN, "RES": RESUMED}
    return "; ".join(f"{name} (session {own_sessions.get(name) or SESSIONS[name]})" for name in sorted(names))


def sweep_line(home, *names, restart=True):
    return text(home, "idle_sweep.md", name="HUB", chats=named(*names), close=close(home) if restart else "")


def stop_line(home, *names):
    return text(home, "idle_stop.md", chats=named(*names), close=close(home), switch=SWITCH)


def dispose(home, session):
    return home.step("chats", "dispose", session, check=False)


def test_an_idle_chat_of_the_coordinator_is_named_at_a_prompt_and_holds_the_turn_end_once(home, chats):
    with given("HUB coordinates, and WEB, API and OWN are idle chats HUB has not touched yet"):
        hub_coordinates(home, chats)
        listing(chats, idle(chats, "WEB"), idle(chats, "API"), idle(chats, "OWN", session=OWN))
        first = prompt(chats)
    with then("no chat is HUB's yet, so the prompt names none and the turn ends"):
        assert "idle with no next step" not in first.context
        assert not held(turn_end(chats))
    with when("HUB gives WEB and API work with the idle notice"):
        sent = [send(chats, name) for name in ("WEB", "API")]
    with then("both sends run and the turn ends, since HUB acted on both in this prompt"):
        assert not any(result.refused for result in sent)
        assert not held(turn_end(chats))
    with when("the next prompt carries a message from WEB, and both chats are idle"):
        result = prompt(chats, '<cross-session-message from="uds:/s/web.sock" from-name="WEB">done</cross-session-message>')
    with then("WEB's wait is over and the prompt names WEB, while API's wait is still open"):
        assert sweep_line(home, "WEB") in result.context
        assert "API (session" not in result.context
    with when("HUB tries to end its turn without acting on either"):
        stop = turn_end(chats)
    with then("the turn end is held once, only about WEB, since WEB's own message started this prompt"):
        assert held(stop)
        assert stop.output["reason"] == stop_line(home, "WEB")
    with and_("the held end passes, and so does a later one in the same prompt"):
        assert not held(turn_end(chats, again=True))
        assert not held(turn_end(chats))
    with when("the next prompt carries API's idle notice, and HUB gives WEB its next step"):
        result = prompt(chats, "API is idle " + chr(0x2014) + " finished a turn at 14:00")  # the notice's own dash
        send(chats, "WEB")
    with then("the prompt named both, and the turn end holds only API"):
        assert sweep_line(home, "API", "WEB") in result.context
        stop = turn_end(chats)
        assert held(stop) and stop.output["reason"] == stop_line(home, "API")
    with when("HUB gives API work at 14:00, and prompts come at 14:01 and 14:06 while API stays idle"):
        send(chats, "API")
        home.env["HUB_TEST_NOW"] = at(1)
        early = prompt(chats)
        home.env["HUB_TEST_NOW"] = at(6)
        late = prompt(chats)
    with then("API is not named while its wait is fresh, and is named once the wait is five minutes old"):
        assert "API (session" not in early.context
        assert sweep_line(home, "API", "WEB") in late.context
    with when("HUB gives WEB work, WEB is seen working at a prompt, and is idle again at the next"):
        send(chats, "WEB")
        listing(chats, idle(chats, "WEB", status="busy"), idle(chats, "API"), idle(chats, "OWN", session=OWN))
        busy = prompt(chats)
        listing(chats, idle(chats, "WEB"), idle(chats, "API"), idle(chats, "OWN", session=OWN))
        again = prompt(chats)
    with then("WEB is left out while it works, and named again once it is idle, with no notice needed"):
        assert "WEB (session" not in busy.context
        assert sweep_line(home, "API", "WEB") in again.context
    with and_("OWN and HUB are never named, and nothing went to the error log"):
        assert "OWN" not in again.context and "HUB (session" not in again.context
        assert home.errors() == ""


def message_from(name, words="done"):
    return f'<cross-session-message from="uds:/s/{name.lower()}.sock" from-name="{name}">{words}</cross-session-message>'


def idle_notice(name):
    return (f'[Cross-session idle notice] "{name}", which you asked to be notified about, is idle now - it finished '
            "a turn at 14:00. Its harness reports: «done». This is an automated notice from that session's harness.")


def resume_line(home):
    with open(os.path.join(home.plugin, "parts", "restart", "text", "resume.md"), encoding="utf-8") as handle:
        return handle.read().split(":", 1)[0] + ": this chat was restarted at 14:00."


def quiet(chats, words):
    """A prompt and its turn end that name no chat and hold nothing."""
    result = prompt(chats, words)
    return "idle with no next step" not in result.context and not held(turn_end(chats))


def test_a_chats_own_message_raises_only_that_chat_once_per_step_other_prompts_raise_nothing_and_a_typed_prompt_raises_all(
        home, chats):
    ask = {"questions": [{"question": "API is done with the tests. Should API start on the docs?", "header": "API",
                          "multiSelect": False, "options": [{"label": "Yes", "description": "Start them"},
                                                            {"label": "No", "description": "Stop here"}]}]}
    with given("HUB coordinates with restart on, and gave WEB, API and DOCS work with the idle notice"):
        hub_coordinates(home, chats)
        listing(chats, idle(chats, "WEB"), idle(chats, "API"), idle(chats, "DOCS"))
        prompt(chats)
        for name in ("WEB", "API", "DOCS"):
            send(chats, name)
    with when("the user types six minutes later, while all three are idle"):
        home.env["HUB_TEST_NOW"] = at(6)
        typed = prompt(chats)
    with then("the typed prompt names all three"):
        assert sweep_line(home, "API", "DOCS", "WEB") in typed.context
    with when("HUB asks the user about API in a dialog, sends WEB a step, and sends DOCS the dispose ask"):
        chats.tool("HUB", "AskUserQuestion", ask)
        send(chats, "WEB")
        send(chats, "DOCS", message="May I close this chat? You are idle and have no next step.")
    with then("the turn ends, since HUB acted on all three"):
        assert not held(turn_end(chats))
    with when("WEB's idle notice comes in"):
        notice = prompt(chats, idle_notice("WEB"))
        stop = turn_end(chats)
    with then("it names WEB alone, and the turn end is held once, about WEB alone"):
        assert sweep_line(home, "WEB") in notice.context
        assert "API (session" not in notice.context and "DOCS (session" not in notice.context
        assert held(stop) and stop.output["reason"] == stop_line(home, "WEB")
        assert not held(turn_end(chats, again=True))
    with when("WEB writes again before HUB sent it anything new, and API writes after HUB asked the user about it"):
        web_again = quiet(chats, message_from("WEB", "still green"))
        api_after_dialog = quiet(chats, message_from("API", "anything else?"))
    with then("neither names a chat or holds the turn end"):
        assert web_again and api_after_dialog
    with when("a task notice, a system reminder, a relay from another session and restart's resume line come in"):
        others = [quiet(chats, words) for words in (
            "<task-notification>\n<task-id>a1</task-id>\n<status>completed</status>\n</task-notification>",
            "<system-reminder>The date changed.</system-reminder>",
            "Another Claude session sent this: the build is green",
            resume_line(home))]
    with then("none of them names a chat or holds the turn end"):
        assert others == [True, True, True, True]
    with when("DOCS answers the dispose ask"):
        reply = prompt(chats, message_from("DOCS", "Ready, my notes are written."))
        reply_stop = turn_end(chats)
    with then("it names DOCS alone, and holds the turn end once about DOCS"):
        assert sweep_line(home, "DOCS") in reply.context and "WEB (session" not in reply.context
        assert held(reply_stop) and reply_stop.output["reason"] == stop_line(home, "DOCS")
    with when("DOCS's idle notice comes in after that reply"):
        docs_notice = quiet(chats, idle_notice("DOCS"))
    with then("it names nothing and holds nothing, so one ask brought DOCS up once"):
        assert docs_notice
    with when("one prompt carries API's message and WEB's idle notice"):
        batch = message_from("API", "tests pass") + "\n" + idle_notice("WEB")
        both_marked = quiet(chats, batch)
    with then("it names neither, since HUB sent neither a step since they were last named"):
        assert both_marked
    with when("HUB sends API and WEB a step, and the same pair of messages comes in"):
        send(chats, "API")
        send(chats, "WEB")
        after_steps = prompt(chats, batch)
    with then("it names both"):
        assert sweep_line(home, "API", "WEB") in after_steps.context
    with when("the user types again"):
        again = prompt(chats, "how is it going?")
    with then("every idle chat is named again"):
        assert sweep_line(home, "API", "DOCS", "WEB") in again.context
    with when("WEB is open in two terminals, so the listing shows two rows of its session, and the user types"):
        listing(chats, idle(chats, "WEB"), idle(chats, "WEB"), idle(chats, "API"), idle(chats, "DOCS"))
        twice = prompt(chats)
        two_tabs = dispose(home, SESSIONS["WEB"])
    with then("WEB is named once, and dispose says WEB is open in two tabs that the user closes first"):
        assert sweep_line(home, "API", "DOCS", "WEB") in twice.context
        assert two_tabs.returncode == 1 and "WEB is open in 2 tabs" in two_tabs.stderr
        assert "More than one live chat" not in two_tabs.stderr
        assert home.errors() == ""


def test_a_send_to_an_idle_chat_without_the_idle_notice_is_refused_once_per_chat(home, chats):
    with given("HUB coordinates, and gave WEB and API work with the idle notice in an earlier prompt"):
        hub_coordinates(home, chats, demo_refusal=True)
        listing(chats, idle(chats, "WEB"), idle(chats, "API"), idle(chats, "OWN", session=OWN))
        prompt(chats)
        send(chats, "WEB")
        send(chats, "API")
        prompt(chats)
    with when("HUB sends WEB a message without the idle notice"):
        refused = send(chats, "WEB", flagged=False)
    with then("it is refused with the routing line that names WEB"):
        assert refused.refused
        assert refused.reason == text(home, "idle_send_refusal.md", chat="WEB", switch=SWITCH)
    with when("HUB sends the same message again, and then sends API one without the notice"):
        again = send(chats, "WEB", flagged=False)
        api = send(chats, "API", flagged=False)
    with then("the resend runs and counts as acting on WEB, and API gets its own refusal once"):
        assert not again.refused
        assert state(home)["chats"][SESSIONS["WEB"]]["acted"] == state(home)["prompt"]
        assert state(home)["chats"][SESSIONS["WEB"]]["wait"] is None
        assert api.refused and "gave work to API" in api.reason
        assert not send(chats, "API", flagged=False).refused
    with when("HUB sends OWN, which is not HUB's chat, a message without the notice"):
        own = send(chats, "OWN", flagged=False)
    with then("it runs, and OWN does not become HUB's chat"):
        assert not own.refused
        assert OWN not in state(home)["chats"]
    with when("HUB sends a message to itself with the notice, and to a background chat by its session"):
        listing(chats, idle(chats, "WEB"), idle(chats, "API"), idle(chats, "OWN", session=OWN),
                idle(chats, "BG", session=BACKGROUND, kind="background"))
        send(chats, "HUB")
        send(chats, BACKGROUND)
    with then("neither becomes HUB's chat"):
        assert set(state(home)["chats"]) == {SESSIONS["WEB"], SESSIONS["API"]}
    with when("HUB launches DOCS with claude -n, once in a call another part refuses and once for real"):
        refused_launch = chats.tool("HUB", "Bash", {"command": f"cd {home.work} && claude -n DOCS # REFUSE_ME"})
        names_after_refusal = dict(state(home).get("names") or {})
        launch_command = {"command": f"cd {home.work} && claude -n DOCS"}
        launch = chats.tool("HUB", "Bash", launch_command)
        names_before_it_ran = dict(state(home).get("names") or {})
        chats.send("HUB", "PostToolUse", "Bash", launch_command, tool_response={"stdout": "", "stderr": ""})
    with then("the refused call leaves no mark, and DOCS is marked by its name only once the launch ran"):
        assert refused_launch.refused and "docs" not in names_after_refusal
        assert not launch.refused and "docs" not in names_before_it_ran
        assert "docs" in state(home)["names"]
    with when("DOCS shows in the listing, idle, at the next prompt"):
        listing(chats, idle(chats, "WEB"), idle(chats, "API"), idle(chats, "DOCS"))
        result = prompt(chats)
    with then("the name mark became DOCS's session and the prompt names DOCS with the others"):
        assert SESSIONS["DOCS"] in state(home)["chats"] and "docs" not in state(home)["names"]
        assert sweep_line(home, "API", "DOCS", "WEB") in result.context
        assert home.errors() == ""


def test_dispose_closes_only_a_ready_idle_chat_of_the_coordinator_and_a_dialog_counts_as_acting(home, chats):
    with given("HUB coordinates with restart on, and gave WEB, API and DOCS work; OWN is not HUB's"):
        hub_coordinates(home, chats)
        listing(chats, idle(chats, "WEB"), idle(chats, "API"), idle(chats, "DOCS"),
                idle(chats, "OWN", session=OWN))
        prompt(chats)
        for name in ("WEB", "API", "DOCS"):
            send(chats, name)
        prompt(chats)
        answers = os.path.join(home.state, "restart", "answers")
        os.makedirs(answers, exist_ok=True)
    with when("dispose is asked for a bad id, HUB itself, OWN and a session nobody has"):
        results = [dispose(home, session) for session in ("../x", SESSIONS["HUB"], OWN, UNUSED)]
    with then("each is refused with one line and exit 1"):
        assert [result.returncode for result in results] == [1, 1, 1, 1]
        assert all(len(result.stderr.strip().splitlines()) == 1 for result in results)
        assert "coordinator" in results[1].stderr
        assert "started, brought back or gave work to" in results[2].stderr
    with when("a second live chat is also named API"):
        listing(chats, idle(chats, "WEB"), idle(chats, "API"), idle(chats, "API", session=SECOND_API))
        two = dispose(home, SESSIONS["API"])
        listing(chats, idle(chats, "WEB"), idle(chats, "API"), idle(chats, "DOCS"))
    with then("dispose is refused, since a stop by name could reach the other one"):
        assert two.returncode == 1 and "More than one" in two.stderr
    with when("a background chat is also named API, which restart's stop by name would also pick"):
        listing(chats, idle(chats, "WEB"), idle(chats, "API"),
                idle(chats, "API", session=BACKGROUND, kind="background"))
        background_twin = dispose(home, SESSIONS["API"])
        listing(chats, idle(chats, "WEB"), idle(chats, "API"), idle(chats, "DOCS"))
    with then("dispose is refused for the same reason"):
        assert background_twin.returncode == 1 and "More than one" in background_twin.stderr
    with when("the idle sweep is off"):
        home.step("off", SWITCH)
        switched_off = dispose(home, SESSIONS["API"])
        home.step("on", SWITCH)
    with then("dispose still works and prints the ask for API, since off stops only the reminders"):
        restart_py = "python3 -I " + os.path.join(home.plugin, "parts", "restart", "restart.py")
        assert (switched_off.returncode, switched_off.stderr) == (0, "")
        assert switched_off.stdout.strip() == text(home, "idle_dispose_ask.md", chat="API", restart=restart_py,
                                                   session=SESSIONS["API"])
    with when("HUB gave work to a chat whose name has a comma, which restart's stop by name would split"):
        listing(chats, idle(chats, "WEB"), idle(chats, "API"), idle(chats, "A,B", session=COMMA))
        send(chats, "A,B")
        comma = dispose(home, COMMA)
        listing(chats, idle(chats, "WEB"), idle(chats, "API"), idle(chats, "DOCS"))
    with then("dispose is refused for that chat"):
        assert comma.returncode == 1 and "comma" in comma.stderr
    with when("restart is off"):
        home.step("off", "restart")
        off = dispose(home, SESSIONS["API"])
        home.step("on", "restart")
    with then("dispose is refused and says how to turn restart on"):
        assert off.returncode == 1 and "restart" in off.stderr
    with when("another restart runs, holding the lock with a live pid"):
        lock = os.path.join(home.state, "restart", "lock")
        with open(lock, "w") as handle:
            handle.write(str(os.getpid()))
        locked = dispose(home, SESSIONS["API"])
        os.unlink(lock)
    with then("dispose is refused"):
        assert locked.returncode == 1 and "restart" in locked.stderr
    with when("WEB gave a fresh answer for a restart, and API has not said it is ready"):
        with open(os.path.join(answers, SESSIONS["WEB"] + ".json"), "w") as handle:
            json.dump({"answer": "ready", "time": time.time()}, handle)
        ask = dispose(home, SESSIONS["API"])
    with then("WEB's answer blocks nothing, and dispose prints the ask for API, stops nothing and keeps the answer"):
        restart_py = "python3 -I " + os.path.join(home.plugin, "parts", "restart", "restart.py")
        assert (ask.returncode, ask.stderr) == (0, "")
        assert ask.stdout.strip() == text(home, "idle_dispose_ask.md", chat="API", restart=restart_py,
                                          session=SESSIONS["API"])
        assert not [name for name in os.listdir(os.path.join(home.state, "restart")) if name[:1].isdigit()]
        assert os.path.exists(os.path.join(answers, SESSIONS["WEB"] + ".json"))
    with when("HUB asks the user in a dialog what DOCS should do next, and the turn ends"):
        question = {"questions": [{"question": "DOCS finished the guide. Should DOCS start the next page?",
                                   "header": "DOCS", "multiSelect": False,
                                   "options": [{"label": "Yes", "description": "Start it"},
                                               {"label": "No", "description": "Close it"}]}]}
        asked = chats.tool("HUB", "AskUserQuestion", question)
        stop = turn_end(chats)
    with then("the dialog counts as acting on DOCS, so only API and WEB hold the turn end"):
        assert not asked.refused
        assert held(stop) and stop.output["reason"] == stop_line(home, "API", "WEB")
        assert home.errors() == ""


UNUSED = "00000000-0000-4000-8000-0000000000c9"
COMMA = "00000000-0000-4000-8000-0000000000c8"


def test_dispose_reaches_a_background_chat_resumed_in_a_terminal_that_the_listing_shows_twice(home, chats):
    def background_row():
        return chats.row("API", kind="background")

    def not_live():
        return (f"Session {SESSIONS['API']} is not a live named chat in its own terminal, "
                "so there is nothing to close.")

    with given("HUB coordinates with restart on, and gave API work with the idle notice six minutes ago"):
        hub_coordinates(home, chats)
        listing(chats, idle(chats, "API"))
        prompt(chats)
        send(chats, "API")
    with and_("API began in the background and was resumed in a terminal, so the listing shows its session "
              "twice: a background row with no pid first, then its terminal row"):
        listing(chats, background_row(), idle(chats, "API"))
        home.env["HUB_TEST_NOW"] = at(6)
        swept = prompt(chats)
    with then("the idle sweep names API by its terminal row"):
        assert sweep_line(home, "API") in swept.context
    with when("HUB asks to dispose API, as the sweep says"):
        ask = dispose(home, SESSIONS["API"])
    with then("dispose takes the same terminal row, counts the background row as API itself, and prints the ask"):
        restart_py = "python3 -I " + os.path.join(home.plugin, "parts", "restart", "restart.py")
        assert (ask.returncode, ask.stderr) == (0, "")
        assert ask.stdout.strip() == text(home, "idle_dispose_ask.md", chat="API", restart=restart_py,
                                          session=SESSIONS["API"])
    with when("another live chat with its own session is also named API, next to the twin rows"):
        listing(chats, background_row(), idle(chats, "API"), idle(chats, "API", session=SECOND_API))
        shared = dispose(home, SESSIONS["API"])
    with then("dispose is still refused, since a stop by that name could reach the other chat"):
        assert shared.returncode == 1 and "More than one" in shared.stderr
    with when("API's own session is open in two terminals, so the listing shows two terminal rows of it"):
        listing(chats, idle(chats, "API"), idle(chats, "API"))
        two_terminals = dispose(home, SESSIONS["API"])
    with then("dispose is refused, says API is open in two tabs, and that the user closes the extra one first"):
        assert two_terminals.returncode == 1 and "API is open in 2 tabs" in two_terminals.stderr
        assert "More than one live chat" not in two_terminals.stderr
    with when("the terminal is closed and only the background row is left"):
        listing(chats, background_row())
        alone = dispose(home, SESSIONS["API"])
    with then("dispose is refused with the same line as before, since no chat runs in a terminal"):
        assert (alone.returncode, alone.stderr.strip()) == (1, not_live())
        assert home.errors() == ""


def test_chats_with_something_to_lose_or_no_coordinator_are_never_named(home, chats):
    with given("HUB coordinates with task_list on; POPUP has a dialog open, JOB has an open task, one chat is "
               "unnamed, and OWN is not HUB's"):
        hub_coordinates(home, chats)
        home.step("on", "task_list")
        rows = [idle(chats, "POPUP", session=POPUP, status="waiting"), idle(chats, "JOB", session=JOB),
                chats.row(None, pid=os.getpid(), session=UNNAMED), idle(chats, "OWN", session=OWN)]
        listing(chats, *rows)
        prompt(chats)
        for session in (POPUP, JOB):
            send(chats, session)
        chats.tool("HUB", "Bash", {"command": f"python3 -I hub_switch.py chats resume {UNNAMED}"})
        tasks = os.path.join(home.state, "task_list", "tasks")
        os.makedirs(tasks, exist_ok=True)
        with open(os.path.join(tasks, "t1.json"), "w") as handle:
            json.dump({"id": "t1", "kind": "agent", "state": "running", "owner": {"session": JOB}}, handle)
    with when("a prompt comes with sentinel words, and the turn ends"):
        result = prompt(chats, f"please {SENTINELS[0]} the {SENTINELS[1]}")
        stop = turn_end(chats)
    with then("no chat is named and the turn ends, since each has something to lose or is not HUB's"):
        assert "idle with no next step" not in result.context
        assert not held(stop)
    with given("WEB is HUB's and idle, to show each case below is what keeps it quiet"):
        listing(chats, idle(chats, "WEB"), *rows)
        send(chats, "WEB")
        home.env["HUB_TEST_NOW"] = at(6)
        assert sweep_line(home, "WEB") in prompt(chats).context
    with when("the switch is off"):
        home.step("off", SWITCH)
        off_prompt, off_stop = prompt(chats), turn_end(chats)
        off_send = send(chats, "WEB", flagged=False)
        home.step("on", SWITCH)
    with then("no line, no hold and no refusal"):
        assert "idle with no next step" not in off_prompt.context
        assert not held(off_stop) and not off_send.refused
    with when("the chat listing fails"):
        chats.set_listing([], exit_code=3)
        failed_prompt, failed_stop = prompt(chats), turn_end(chats)
        failed_send = send(chats, "WEB", flagged=False)
        listing(chats, idle(chats, "WEB"), *rows)
    with then("no line, no hold and no refusal"):
        assert "idle with no next step" not in failed_prompt.context
        assert not held(failed_stop) and not failed_send.refused
    with when("HUB is renamed, so no chat is the coordinator"):
        renamed = chats.send("HUB", "UserPromptSubmit", prompt=SENTINELS[2], session_title="OLDHUB")
        renamed_stop = turn_end(chats)
    with then("no line and no hold"):
        assert "idle with no next step" not in renamed.context
        assert not held(renamed_stop)
    with and_("no sentinel word reached a line, the state file or a log"):
        logs = [os.path.join(home.state, name) for name in ("errors.log", "doctor.log", "coordinator_idle.json")]
        written = "".join(open(path).read() for path in logs if os.path.exists(path))
        seen = written + result.context + json.dumps(stop.output) + renamed.context
        assert not any(word in seen for word in SENTINELS)
        assert home.errors() == ""


def test_dispose_stops_a_ready_idle_chat_through_restart_and_chats_find_can_bring_it_back(home, tmp_path):
    from test_restart import World, steps_of, wait_for

    world = World(home, tmp_path)
    try:
        with given("HUB and API run in tmux panes, API's footer counts another chat that waits on the user "
                   "(← 1 agent), and HUB gave API work with the idle notice"):
            world.status("API", "← 1 agent", ".footer")
            world.start("API", "tmux")
            world.start("HUB", "tmux")
            world.status("API", "idle")
            wait_for(lambda: world.row("API").get("status") == "idle", "API's row to show idle")
            hub_input = load_fixture("claude_code", "PreToolUse.Bash.json")
            hub_input.update(session_id=SESSIONS["HUB"], cwd=home.work, hook_event_name="UserPromptSubmit",
                             prompt="next", session_title="HUB")
            for key in ("tool_name", "tool_input", "tool_use_id"):
                hub_input.pop(key, None)
            home.send("claude_code", "UserPromptSubmit", hub_input)
            sent = dict(hub_input, hook_event_name="PreToolUse", tool_name="SendMessage", tool_use_id="toolu_x1",
                        tool_input={"to": "API", "message": "Finish up.", "notify_when_idle": True})
            sent.pop("prompt")
            assert not home.send("claude_code", "PreToolUse", sent).refused
            seed_transcript(home, SESSIONS["API"], "API")
        with when("API is not ready yet and dispose is asked for"):
            ask = dispose(home, SESSIONS["API"])
        with then("dispose only prints the ask, and API keeps running"):
            assert ask.returncode == 0 and ask.stdout.startswith("Nothing was stopped")
            assert world.row("API")
        with when("API answers ready for a shutdown and dispose runs again"):
            world.answer("API", "ready", "--for", "shutdown")
            started = time.time()
            done = dispose(home, SESSIONS["API"])
        with then("restart's shutdown stops API alone and leaves HUB running"):
            assert done.returncode == 0 and "Report:" in done.stdout
            wait_for(lambda: not world.row("API"), "API to stop", seconds=60)
            assert steps_of(world.events(started), {"API", "HUB"}) == [("stop", "API")]
            assert world.row("HUB")
            assert state(home)["chats"][SESSIONS["API"]]["kind"] == "dispose"
        with and_("chats find lists API, so chats resume can bring it back (resume itself has its own scenarios)"):
            found = home.step("chats", "find", "--json")
            assert SESSIONS["API"] in [row["session"] for row in json.loads(found.stdout)]
    finally:
        world.close()


def hub_hook(home, event, **fields):
    """A hook call from HUB, the coordinator, in the World of test_restart."""
    hub_input = load_fixture("claude_code", "PreToolUse.Bash.json")
    for key in ("tool_name", "tool_input", "tool_use_id"):
        hub_input.pop(key, None)
    hub_input.update(session_id=SESSIONS["HUB"], cwd=home.work, hook_event_name=event, session_title="HUB", **fields)
    return home.send("claude_code", event, hub_input)


def hub_sends(home, *names):
    hub_hook(home, "UserPromptSubmit", prompt="next")
    return [hub_hook(home, "PreToolUse", tool_name="SendMessage", tool_use_id=f"toolu_send_{name}",
                     tool_input={"to": name, "message": "Finish up.", "notify_when_idle": True}) for name in names]


def start_idle(world, *names):
    from test_restart import wait_for
    for name in names:
        world.start(name, "tmux")
        world.status(name, "idle")
    for name in names:
        wait_for(lambda name=name: world.row(name).get("status") == "idle", f"{name}'s row to show idle")


def test_dispose_works_with_the_idle_sweep_off_and_still_refuses_the_users_own_chat_and_the_coordinator(home, tmp_path):
    from test_restart import World, steps_of, wait_for

    world = World(home, tmp_path)
    try:
        with given("the idle sweep is off, API, the user's own LOBBY and HUB run in tmux panes, and HUB gave API "
                   "work with the idle notice"):
            home.step("off", SWITCH)
            start_idle(world, "API", "LOBBY", "HUB")
            sent = hub_sends(home, "API")
            seed_transcript(home, SESSIONS["API"], "API")
        with then("the send ran with no refusal, and HUB still keeps API as its chat"):
            assert not any(result.refused for result in sent)
            assert SESSIONS["API"] in state(home)["chats"]
        with and_("a prompt names no chat and the turn end is not held, since the reminders are off"):
            assert "idle with no next step" not in hub_hook(home, "UserPromptSubmit", prompt="what now?").context
            stop = hub_hook(home, "Stop", last_assistant_message="Done.", stop_hook_active=False)
            assert stop.output.get("decision") != "block"
        with when("HUB asks to dispose its own session and the user's LOBBY"):
            own, lobby = dispose(home, SESSIONS["HUB"]), dispose(home, SESSIONS["LOBBY"])
        with then("both are refused, and both chats keep running"):
            assert own.returncode == 1 and "is the coordinator" in own.stderr
            assert lobby.returncode == 1 and "started, brought back or gave work to" in lobby.stderr
        with when("HUB asks to dispose API, which has not said it is ready"):
            ask = dispose(home, SESSIONS["API"])
        with then("dispose prints the ask, and API keeps running"):
            assert (ask.returncode, ask.stderr) == (0, "") and ask.stdout.startswith("Nothing was stopped for API")
            assert world.row("API")
        with when("API answers ready for a shutdown and dispose runs again"):
            world.answer("API", "ready", "--for", "shutdown")
            started = time.time()
            done = dispose(home, SESSIONS["API"])
        with then("restart's shutdown stops API alone, and LOBBY and HUB keep running"):
            assert done.returncode == 0 and "Report:" in done.stdout
            wait_for(lambda: not world.row("API"), "API to stop", seconds=60)
            assert steps_of(world.events(started), {"API", "LOBBY", "HUB"}) == [("stop", "API")]
            assert world.row("LOBBY") and world.row("HUB")
            assert state(home)["chats"][SESSIONS["API"]]["kind"] == "dispose"
            assert home.errors() == ""
    finally:
        world.close()


def test_ready_chats_close_together_and_a_not_ready_one_gets_the_ask(home, tmp_path):
    from test_restart import World, steps_of, wait_for

    world = World(home, tmp_path)
    try:
        with given("API, WEB, DOCS and HUB run in tmux panes, HUB gave the first three work, and API and WEB "
                   "answered ready for a shutdown"):
            start_idle(world, "API", "WEB", "DOCS", "HUB")
            hub_sends(home, "API", "WEB", "DOCS")
            for name in ("API", "WEB", "DOCS"):
                seed_transcript(home, SESSIONS[name], name)
            world.answer("API", "ready", "--for", "shutdown")
            world.answer("WEB", "ready", "--for", "shutdown")
        with when("HUB names API and a bad id in one call"):
            bad = home.step("chats", "dispose", SESSIONS["API"], "../x", check=False)
        with then("the whole call is refused with one line, and API keeps running"):
            assert (bad.returncode, bad.stdout, len(bad.stderr.strip().splitlines())) == (1, "", 1)
            assert world.row("API")
        with when("HUB disposes API, WEB, DOCS and its own session in one call"):
            started = time.time()
            done = home.step("chats", "dispose", SESSIONS["API"], SESSIONS["WEB"], SESSIONS["DOCS"], SESSIONS["HUB"],
                             check=False)
        with then("HUB is refused, DOCS gets the ask, and one shutdown stops API and WEB"):
            restart_py = "python3 -I " + os.path.join(home.plugin, "parts", "restart", "restart.py")
            assert done.returncode == 0
            assert "is the coordinator" in done.stderr
            assert text(home, "idle_dispose_ask.md", chat="DOCS", restart=restart_py,
                        session=SESSIONS["DOCS"]) in done.stdout
            assert done.stdout.count("Report:") == 1
            wait_for(lambda: not world.row("API") and not world.row("WEB"), "API and WEB to stop", seconds=60)
            report = done.stdout.split("Report: ", 1)[1].split()[0]
            wait_for(lambda: os.path.exists(os.path.join(os.path.dirname(report), "result.json")),
                     "the shutdown to finish", seconds=60)
            assert sorted(steps_of(world.events(started), {"API", "WEB", "DOCS", "HUB"})) == [
                ("stop", "API"), ("stop", "WEB")]
            assert world.row("DOCS") and world.row("HUB")
            assert {state(home)["chats"][SESSIONS[name]]["kind"] for name in ("API", "WEB")} == {"dispose"}
            assert home.errors() == ""
    finally:
        world.close()


def answer_file(home, name):
    return os.path.join(home.state, "restart", "answers", SESSIONS[name] + ".json")


def test_dispose_closes_a_ready_chat_while_other_chats_hold_or_wait_on_a_restart_and_keeps_their_answers(
        home, tmp_path):
    from test_restart import World, steps_of, wait_for

    world = World(home, tmp_path)
    try:
        with given("API, WEB, the user's own LOBBY and HUB run in tmux panes, and HUB gave API and WEB work"):
            start_idle(world, "API", "WEB", "LOBBY", "HUB")
            hub_sends(home, "API", "WEB")
            for name in ("API", "WEB"):
                seed_transcript(home, SESSIONS[name], name)
        with and_("WEB answered hold, LOBBY answered ready for a restart of its own, and API answered ready for a "
                  "shutdown"):
            world.answer("WEB", "hold", "the guide is half written")
            world.answer("LOBBY", "ready")
            world.answer("API", "ready", "--for", "shutdown")
        with when("HUB disposes API"):
            started = time.time()
            done = dispose(home, SESSIONS["API"])
        with then("the other chats' answers do not block it, and one shutdown stops API alone"):
            assert (done.returncode, done.stderr) == (0, "") and done.stdout.count("Report:") == 1
            report = done.stdout.split("Report: ", 1)[1].split()[0]
            wait_for(lambda: os.path.exists(os.path.join(os.path.dirname(report), "result.json")),
                     "the shutdown to finish, with its cleanup at the end", seconds=60)
            assert steps_of(world.events(started), {"API", "WEB", "LOBBY", "HUB"}) == [("stop", "API")]
            assert not world.row("API") and world.row("WEB") and world.row("LOBBY") and world.row("HUB")
            assert state(home)["chats"][SESSIONS["API"]]["kind"] == "dispose"
        with and_("the shutdown used up API's answer, and WEB's hold and LOBBY's ready are still there"):
            assert not os.path.exists(answer_file(home, "API"))
            assert os.path.exists(answer_file(home, "WEB")) and os.path.exists(answer_file(home, "LOBBY"))
        with and_("a later restart still sees WEB's hold and LOBBY's ready"):
            later = {row["name"]: row for row in json.loads(world.restart("plan", "--json").stdout)}
            assert (later["WEB"]["action"], later["WEB"]["why"]) == ("leave",
                                                                     "it answered hold: the guide is half written")
            assert (later["LOBBY"]["action"], later["LOBBY"]["why"]) == ("restart", "")
        with when("a shutdown runs with no --only, so it covers every chat"):
            started = time.time()
            _, _report, results = world.run_to_end("--wait", "0.1", verb="shutdown")
        with then("it stops no chat, since none answered ready for a shutdown, and still uses up every answer"):
            assert steps_of(world.events(started), {"WEB", "LOBBY", "HUB"}) == []
            assert results["WEB"] == "it answered hold: the guide is half written"
            assert os.listdir(os.path.join(home.state, "restart", "answers")) == []
        with and_("the next restart plan sees no answer from WEB or LOBBY, so it would ask both first"):
            after = {row["name"]: row for row in json.loads(world.restart("plan", "--json").stdout)}
            assert after["WEB"]["why"] == after["LOBBY"]["why"] == "it is asked first"
            assert home.errors() == ""
    finally:
        world.close()


def test_a_ready_chat_refused_in_the_same_dispose_call_does_not_block_the_others_in_it(home, chats):
    def ready_for_shutdown(*names):
        answers = os.path.join(home.state, "restart", "answers")
        os.makedirs(answers, exist_ok=True)
        for name in names:
            with open(os.path.join(answers, SESSIONS[name] + ".json"), "w") as handle:
                json.dump({"answer": "ready", "for": "shutdown", "time": time.time()}, handle)

    with given("HUB coordinates with restart on and gave API, WEB and DOCS work; API has not said it is ready"):
        hub_coordinates(home, chats)
        listing(chats, idle(chats, "API"), idle(chats, "WEB"), idle(chats, "DOCS"))
        prompt(chats)
        for name in ("API", "WEB", "DOCS"):
            send(chats, name)
    with and_("WEB and DOCS answered ready for a shutdown, but WEB is open in two tabs and DOCS left its terminal "
              "and runs only in the background"):
        ready_for_shutdown("WEB", "DOCS")
        listing(chats, idle(chats, "API"), idle(chats, "WEB"), idle(chats, "WEB"),
                chats.row("DOCS", kind="background"))
    with when("HUB names API, WEB and DOCS in one dispose call"):
        together = home.step("chats", "dispose", SESSIONS["API"], SESSIONS["WEB"], SESSIONS["DOCS"], check=False)
    with then("WEB and DOCS are refused each with their own reason, and no line asks HUB to name them again"):
        assert "WEB is open in 2 tabs" in together.stderr
        assert f"Session {SESSIONS['DOCS']} is not a live named chat in its own terminal" in together.stderr
        assert "Name them in the same dispose call" not in together.stderr
        assert len(together.stderr.strip().splitlines()) == 2
    with and_("API is not blocked by their answers and gets the ask, and the call ends with exit 1"):
        restart_py = "python3 -I " + os.path.join(home.plugin, "parts", "restart", "restart.py")
        assert together.stdout.strip() == text(home, "idle_dispose_ask.md", chat="API", restart=restart_py,
                                               session=SESSIONS["API"])
        assert together.returncode == 1
    with when("the user's own OWN also answered ready for a restart of its own, and HUB names API alone"):
        with open(os.path.join(home.state, "restart", "answers", OWN + ".json"), "w") as handle:
            json.dump({"answer": "ready", "time": time.time()}, handle)
        listing(chats, idle(chats, "API"), idle(chats, "OWN", session=OWN))
        alone = dispose(home, SESSIONS["API"])
    with then("the answers of WEB, DOCS and OWN lie outside the call and block nothing, so API gets the ask"):
        assert (alone.returncode, alone.stderr) == (0, "")
        assert alone.stdout.strip() == text(home, "idle_dispose_ask.md", chat="API", restart=restart_py,
                                            session=SESSIONS["API"])
        assert home.errors() == ""


def seed_transcript(home, session, name):
    folder = os.path.join(home.root, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", home.work))
    os.makedirs(folder, exist_ok=True)
    lines = [{"type": "user", "sessionId": session, "cwd": home.work, "permissionMode": "auto",
              "message": {"role": "user", "content": "hello"}},
             {"type": "custom-title", "sessionId": session, "customTitle": name}]
    with open(os.path.join(folder, session + ".jsonl"), "w") as handle:
        handle.write("".join(json.dumps(line) + "\n" for line in lines))


MINE = "00000000-0000-4000-8000-0000000000d1"
TWIN = "00000000-0000-4000-8000-0000000000d2"
RESUMED = "00000000-0000-4000-8000-0000000000d3"


def started_before_now(row):
    """The row of a chat that was already running before HUB's launch."""
    return dict(row, startedAt=(calendar.timegm(time.strptime(NOW, "%Y-%m-%dT%H:%M:%SZ")) - 3600) * 1000)


def test_a_launch_makes_a_chat_the_coordinators_only_when_it_ran_and_only_for_the_chat_it_started(home, chats):
    with given("HUB coordinates, and the user runs his own MINE, started an hour before"):
        hub_coordinates(home, chats)
        own_mine = started_before_now(idle(chats, "MINE", session=MINE))
        listing(chats, own_mine)
        prompt(chats)
    with when("HUB's claude -n MINE never ran, since the call failed or was denied, and the next prompt comes"):
        launch_mine = {"command": f"cd {home.work} && claude -n MINE"}
        chats.tool("HUB", "Bash", launch_mine)
        failed = prompt(chats)
    with then("the user's MINE is not HUB's chat and is not named"):
        assert MINE not in state(home)["chats"] and "mine" not in state(home)["names"]
        assert "MINE" not in failed.context
    with when("the launch runs, but the only MINE in the listing is the user's, started before it"):
        chats.tool("HUB", "Bash", launch_mine)
        chats.send("HUB", "PostToolUse", "Bash", launch_mine, tool_response={"stdout": "", "stderr": ""})
        older = prompt(chats)
    with then("the user's MINE is still not HUB's chat"):
        assert MINE not in state(home)["chats"] and "MINE" not in older.context
        assert not held(turn_end(chats))
    with when("HUB launches PAIR, and two new live chats share that name"):
        launch_pair = {"command": f"cd {home.work} && claude -n PAIR"}
        chats.tool("HUB", "Bash", launch_pair)
        chats.send("HUB", "PostToolUse", "Bash", launch_pair, tool_response={"stdout": "", "stderr": ""})
        listing(chats, own_mine, idle(chats, "PAIR", session=TWIN), idle(chats, "PAIR", session=UNUSED))
        twins = prompt(chats)
    with then("neither becomes HUB's chat, since HUB cannot tell which one it started"):
        assert TWIN not in state(home)["chats"] and UNUSED not in state(home)["chats"]
        assert "PAIR" not in twins.context
    with when("only one PAIR is left, started after the launch"):
        listing(chats, own_mine, idle(chats, "PAIR", session=TWIN))
        single = prompt(chats)
    with then("that PAIR is HUB's chat and the prompt names it"):
        assert TWIN in state(home)["chats"]
        assert sweep_line(home, "PAIR") in single.context
    with when("HUB brings back the closed chat RES with chats resume"):
        seed_transcript(home, RESUMED, "RES")
        chats.tool("HUB", "Bash", {"command": f"python3 -I hub_switch.py chats resume {RESUMED}"})
    with then("RES is HUB's chat under its own name"):
        assert state(home)["chats"][RESUMED]["name"] == "RES"
    with when("RES is live and idle, and HUB asks the user about RES in a dialog before its turn ends"):
        listing(chats, own_mine, idle(chats, "PAIR", session=TWIN), idle(chats, "RES", session=RESUMED))
        prompt(chats)
        chats.tool("HUB", "AskUserQuestion", {"questions": [{"question": "Should RES go on?", "header": "RES",
                                                             "multiSelect": False,
                                                             "options": [{"label": "Yes", "description": "Go on"},
                                                                         {"label": "No", "description": "Stop"}]}]})
        stop = turn_end(chats)
    with then("the dialog counts for RES, so only PAIR holds the turn end"):
        assert held(stop) and stop.output["reason"] == stop_line(home, "PAIR")
        assert home.errors() == ""


ONE = "00000000-0000-4000-8000-0000000000e1"
TWO = "00000000-0000-4000-8000-0000000000e2"
FULL = "00000000-0000-4000-8000-0000000000e3"
HELD = "00000000-0000-4000-8000-0000000000e4"


def test_a_chat_hub_brought_back_through_a_shell_variable_can_be_disposed(home, chats):
    with given("HUB coordinates with restart on, and ONE, TWO, FULL and HELD are closed chats HUB never touched"):
        hub_coordinates(home, chats)
        for session, name in ((ONE, "ONE"), (TWO, "TWO"), (FULL, "FULL"), (HELD, "HELD")):
            seed_transcript(home, session, name)
        listing(chats)
        prompt(chats)
        script = os.path.join(home.plugin, "lib", "hub_switch.py")
    with when("one of HUB's own agents puts hub's step in P and brings back HELD with python3 -I \"$P\""):
        by_agent = chats.tool("HUB", "Bash", {"command": f'P={script}\npython3 -I "$P" chats resume {HELD}'},
                              agent_id="agent-1")
    with then("the call runs, and HELD is not HUB's chat, since only HUB's own calls count"):
        assert by_agent.ran and HELD not in state(home).get("chats", {})
    with when("HUB itself puts the step in P and brings back ONE and TWO in one call, with \"$P\" and \"${P}\""):
        both = chats.tool("HUB", "Bash", {"command": f'P={script}\npython3 -I "$P" chats resume {ONE} && '
                                                     f'python3 -I "${{P}}" chats resume {TWO}'})
    with then("both are HUB's chats under their own names"):
        assert both.ran
        assert {session: state(home)["chats"][session]["name"] for session in (ONE, TWO)} == {ONE: "ONE", TWO: "TWO"}
    with when("HUB brings back FULL by the step's quoted full path"):
        chats.tool("HUB", "Bash", {"command": f'python3 -I "{script}" chats resume {FULL}'})
    with and_("HUB runs a variable no step was put in, and a command that names no hub step at all"):
        chats.tool("HUB", "Bash", {"command": f'Q=/opt/tools/other.py; P={script}; python3 -I "$Q" chats resume {HELD}'})
        chats.tool("HUB", "Bash", {"command": f'python3 -I "$P" chats resume {HELD}'})
    with then("FULL is HUB's chat, and neither of the other two claims HELD"):
        assert state(home)["chats"][FULL]["name"] == "FULL"
        assert HELD not in state(home)["chats"]
    with when("all four are live and idle, and HUB asks to dispose each of them"):
        listing(chats, *(idle(chats, name, session=session)
                         for session, name in ((ONE, "ONE"), (TWO, "TWO"), (FULL, "FULL"), (HELD, "HELD"))))
        prompt(chats)
        asks = {name: dispose(home, session) for session, name in ((ONE, "ONE"), (TWO, "TWO"), (FULL, "FULL"))}
        refused = dispose(home, HELD)
    with then("ONE, TWO and FULL go on to the ready question and nothing is stopped"):
        restart_py = "python3 -I " + os.path.join(home.plugin, "parts", "restart", "restart.py")
        sessions_by_name = {"ONE": ONE, "TWO": TWO, "FULL": FULL}
        assert {name: (result.returncode, result.stdout.strip()) for name, result in asks.items()} == {
            name: (0, text(home, "idle_dispose_ask.md", chat=name, restart=restart_py, session=session))
            for name, session in sessions_by_name.items()}
    with and_("HELD, which only an agent and a wrong variable named, is refused"):
        assert refused.returncode == 1 and "started, brought back or gave work to" in refused.stderr
        assert home.errors() == ""


WALLET = "00000000-0000-4000-8000-0000000000f1"
WALLET_TWIN = "00000000-0000-4000-8000-0000000000f2"


def test_a_chat_started_outside_hub_that_hub_gave_work_to_is_disposed_by_its_name_and_find_says_it_runs(
        home, chats):
    with given("HUB coordinates with restart on, the user started WALLET and OWN outside hub, and HUB gave WALLET "
               "work with the idle notice but never touched OWN"):
        hub_coordinates(home, chats)
        listing(chats, started_before_now(idle(chats, "WALLET", session=WALLET)), idle(chats, "OWN", session=OWN))
        prompt(chats)
        send(chats, "WALLET")
        prompt(chats)
        restart_py = "python3 -I " + os.path.join(home.plugin, "parts", "restart", "restart.py")
    with when("HUB asks to dispose WALLET by its name, in another letter case"):
        by_name = dispose(home, "wallet")
    with then("dispose finds WALLET's session and prints the ask for it, as it does for the session id"):
        assert (by_name.returncode, by_name.stderr) == (0, "")
        assert by_name.stdout.strip() == text(home, "idle_dispose_ask.md", chat="WALLET", restart=restart_py,
                                              session=WALLET)
    with when("HUB looks for wallet with chats find"):
        found = home.step("chats", "find", "wallet", check=False)
    with then("find says WALLET runs now and gives its session, so HUB is not left with nothing"):
        assert found.returncode == 0
        assert f"WALLET runs now (session {WALLET}), so it is not in this list of closed chats." in found.stdout
        assert "OWN" not in found.stdout and "HUB" not in found.stdout
    with when("HUB asks to dispose OWN by its name, and a name no live chat has"):
        own, nobody = dispose(home, "OWN"), dispose(home, "NOBODY")
    with then("OWN is still left alone, and the unknown name says there is nothing to close"):
        assert own.returncode == 1 and "started, brought back or gave work to" in own.stderr
        assert nobody.returncode == 1 and len(nobody.stderr.strip().splitlines()) == 1
        assert nobody.stderr.strip() == "No live chat has the session id or name NOBODY, so there is nothing to close."
    with when("a second live chat is also named WALLET, and HUB asks for WALLET by name"):
        listing(chats, idle(chats, "WALLET", session=WALLET), idle(chats, "WALLET", session=WALLET_TWIN))
        twins = dispose(home, "WALLET")
    with then("dispose is refused, since it can not tell which chat the name means"):
        assert twins.returncode == 1 and twins.stdout == ""
        assert twins.stderr.strip() == ("More than one live chat is named WALLET, so dispose can not tell which one "
                                        "is meant. Name it by its session id.")
        assert home.errors() == ""


def test_a_ready_chat_closes_by_its_name_and_chats_find_then_lists_it_to_bring_back(home, tmp_path):
    from test_restart import World, steps_of, wait_for

    world = World(home, tmp_path)
    try:
        with given("API, LOBBY and HUB run in tmux panes, all started outside hub, and HUB gave API work with the "
                   "idle notice"):
            start_idle(world, "API", "LOBBY", "HUB")
            hub_sends(home, "API")
            seed_transcript(home, SESSIONS["API"], "API")
        with when("HUB asks chats find for api while API runs"):
            running = home.step("chats", "find", "api", check=False)
        with then("find says API runs now, with its session"):
            assert f"API runs now (session {SESSIONS['API']})" in running.stdout
        with when("API answers ready for a shutdown and HUB disposes it by its name"):
            world.answer("API", "ready", "--for", "shutdown")
            started = time.time()
            done = dispose(home, "API")
        with then("restart's shutdown stops API alone, and LOBBY and HUB keep running"):
            assert done.returncode == 0 and "Report:" in done.stdout
            wait_for(lambda: not world.row("API"), "API to stop", seconds=60)
            assert steps_of(world.events(started), {"API", "LOBBY", "HUB"}) == [("stop", "API")]
            assert world.row("LOBBY") and world.row("HUB")
            assert state(home)["chats"][SESSIONS["API"]]["kind"] == "dispose"
        with and_("chats find now lists API as a closed chat, so chats resume can bring it back for the answer"):
            closed = home.step("chats", "find", "api", "--json")
            assert SESSIONS["API"] in [row["session"] for row in json.loads(closed.stdout)]
            assert home.errors() == ""
    finally:
        world.close()

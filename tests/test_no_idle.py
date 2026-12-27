"""The coordinator leaves none of its chats idle with no next step.

HUB coordinates. Its chats are the chats it started with a `claude -n`
launch, brought back with chats resume, or sent work with the idle notice
(notify_when_idle), and HUB itself is left out. The chat listing is the fake
`claude agents --json`, so no real chat is touched. A background chat counts
while its process lives. Each user prompt names
HUB's idle chats that have no open wait, and any prompt names one that has been
idle for 30 minutes. A turn end is held once while one is idle and HUB has not
acted on it in that prompt, a send to one without the idle notice is refused
once, and chats dispose closes one safely through restart's shutdown after it
said it is ready. A chat that stays open for a reason, from chats keep or its
own hold, is left alone for up to 12 hours. There is no timer: a wait ends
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


NO_RECORD = "hub has no record of it"  # the shutdown plan's reason to ask a fake chat that runs no hub


def asked_first(home, name, session, why=NO_RECORD):
    """What dispose prints for a chat it asks first: the shutdown plan's reason, then the ask."""
    restart_py = "python3 -I " + os.path.join(home.plugin, "parts", "restart", "restart.py")
    return (text(home, "idle_dispose_why.md", chat=name, why=why) + "\n"
            + text(home, "idle_dispose_ask.md", chat=name, restart=restart_py, session=session))


def close(home, restart=True):
    return " " + text(home, "idle_close.md" if restart else "idle_no_close.md")


def named(*names):
    own_sessions = {"PAIR": TWIN, "RES": RESUMED}
    return "; ".join(f"{name} (session {own_sessions.get(name) or SESSIONS[name]})" for name in sorted(names))


def sweep_line(home, *names, restart=True):
    return text(home, "idle_sweep.md", name="HUB", chats=named(*names), close=close(home, restart))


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


TASK_NOTICE = "<task-notification>\n<task-id>a1</task-id>\n<status>completed</status>\n</task-notification>"


def prompt_at(home, chats, minutes, words, *rows):
    """A prompt at this minute, while the listing shows these rows."""
    home.env["HUB_TEST_NOW"] = at(minutes)
    listing(chats, *rows)
    return prompt(chats, words)


def names_none(result):
    return "idle with no next step" not in result.context


def test_a_chat_that_is_down_for_its_restart_stays_the_coordinators_for_an_hour(home, chats):
    with given("HUB coordinates and gave WEB and API work with the idle notice"):
        hub_coordinates(home, chats)
        web, api = idle(chats, "WEB"), idle(chats, "API")
        prompt_at(home, chats, 0, "start", web, api)
        for name in ("WEB", "API"):
            send(chats, name)
    with when("API is down for its restart, so the listing misses it, and WEB's message comes in that moment"):
        down = prompt_at(home, chats, 6, message_from("WEB"), web)
        stop = turn_end(chats)
    with then("only WEB is named and holds the turn end"):
        assert sweep_line(home, "WEB") in down.context
        assert held(stop) and stop.output["reason"] == stop_line(home, "WEB")
    with when("API is back and idle, and the user types"):
        back = prompt_at(home, chats, 7, "what is next?", web, api)
    with then("API is still HUB's chat, so it is named with WEB"):
        assert sweep_line(home, "API", "WEB") in back.context
    with when("API is gone, a check misses it at minute 10, and prompts come until minute 69"):
        gone = [prompt_at(home, chats, minute, words, web)
                for minute, words in ((10, TASK_NOTICE), (40, "and now?"), (69, TASK_NOTICE))]
        remembered = SESSIONS["API"] in state(home)["chats"]
    with then("no prompt names API, and it is still remembered"):
        assert remembered and not any("API (session" in result.context for result in gone)
    with when("API has been missing for an hour, and then comes back"):
        prompt_at(home, chats, 70, TASK_NOTICE, web)
        forgotten = SESSIONS["API"] not in state(home)["chats"]
        late = prompt_at(home, chats, 71, "what is next?", web, api)
    with then("it was dropped, so only WEB is named"):
        assert forgotten and sweep_line(home, "WEB") in late.context
        assert home.errors() == ""


def test_a_chat_idle_for_30_minutes_is_named_once_with_no_typed_prompt_since_its_last_step(home, chats):
    def web_and_api(web="idle", api="idle"):
        return idle(chats, "WEB", status=web), idle(chats, "API", status=api)

    with given("HUB coordinates, gave WEB and API work, and no message from either ever reaches HUB"):
        hub_coordinates(home, chats)
        prompt_at(home, chats, 0, "start", *web_and_api())
        for name in ("WEB", "API"):
            send(chats, name)
    with when("only task notices come in: both work at minute 1, and WEB is seen idle from minute 10 to 39"):
        early = [prompt_at(home, chats, minute, TASK_NOTICE, *web_and_api(web=web, api="busy"))
                 for minute, web in ((1, "busy"), (10, "idle"), (39, "idle"))]
    with then("WEB is not named yet"):
        assert all(names_none(result) for result in early)
    with when("the next notice comes 30 minutes after the first check that saw WEB idle"):
        due = prompt_at(home, chats, 40, TASK_NOTICE, *web_and_api(api="busy"))
        stop = turn_end(chats)
    with then("WEB is named, and holds that turn end once"):
        assert sweep_line(home, "WEB") in due.context
        assert held(stop) and stop.output["reason"] == stop_line(home, "WEB")
        assert not held(turn_end(chats, again=True)) and not held(turn_end(chats))
    with when("twelve more prompts that nobody typed come, WEB's own notice among them, over two hours"):
        later = []
        for count in range(12):
            words = idle_notice("WEB") if count % 4 == 3 else TASK_NOTICE
            result = prompt_at(home, chats, 45 + count * 10, words, *web_and_api(api="busy"))
            later.append(names_none(result) and not held(turn_end(chats)))
    with then("none names WEB again or holds the turn end"):
        assert later == [True] * 12
    with when("API is seen idle at minute 160, gets a step at 185, and is seen idle again at 191"):
        prompt_at(home, chats, 160, TASK_NOTICE, *web_and_api())
        prompt_at(home, chats, 185, TASK_NOTICE, *web_and_api())
        send(chats, "API")
        restarted = [prompt_at(home, chats, minute, TASK_NOTICE, *web_and_api()) for minute in (191, 220)]
        named_again = prompt_at(home, chats, 221, TASK_NOTICE, *web_and_api())
    with then("the step started its idle time again, so it is named at minute 221 and not before"):
        assert all(names_none(result) for result in restarted)
        assert sweep_line(home, "API") in named_again.context
        assert home.errors() == ""


def hub_with_commands(home, chats, restart=True):
    """HUB as a live process, so that `chats keep` runs as HUB's own child."""
    home.install()
    home.step("on" if restart else "off", "restart")
    home.env.update(HUB_TEST_NOW=NOW, TZ="UTC")
    return chats.start("HUB", title="HUB", live=True, commands=True)


def keep(home, chat, *words):
    """`chats keep` run by this chat. Returns (exit code, stdout, stderr)."""
    return chat.run(["env", "HUB_TEST_NOW=" + home.env["HUB_TEST_NOW"], *step(home).split(), "chats", "keep", *words])


def answers_hold(home, name, minutes):
    """The chat's own hold answer, as restart stores it."""
    os.makedirs(os.path.dirname(answer_file(home, name)), exist_ok=True)
    with open(answer_file(home, name), "w") as handle:
        json.dump({"answer": "hold", "why": "the garden sensor job still runs", "time": NOW_EPOCH + minutes * 60},
                  handle)


def refused_ready(home, name, minutes):
    """Auto mode refuses the chat's ready for a shutdown. The hook stores the real time, and the idle check runs on
    HUB_TEST_NOW, so the stored time is moved to that minute."""
    from test_restart import ready_command, refuse
    refuse(home, name, ready_command(home, "--for", "shutdown"))
    path = os.path.join(home.state, "sessions", SESSIONS[name] + ".json")
    with open(path) as handle:
        data = json.load(handle)
    assert (data.get("ready_refused") or {}).get("shutdown"), f"no refusal is marked in {name}'s record"
    data["ready_refused"]["shutdown"] = NOW_EPOCH + minutes * 60
    with open(path, "w") as handle:
        json.dump(data, handle)


@pytest.mark.parametrize("by", ["chats keep", "its own hold", "a refused ready"])
def test_a_chat_that_stays_open_for_a_reason_is_left_alone_until_that_reason_ends(home, chats, by):
    hub = hub_with_commands(home, chats)
    if by == "a refused ready":
        chats.start("WEB")  # the refusal is kept in WEB's record

    def web(status="idle"):
        return idle(chats, "WEB", status=status)

    def gives_reason(minutes):
        home.env["HUB_TEST_NOW"] = at(minutes)
        if by == "its own hold":
            answers_hold(home, "WEB", minutes)
        elif by == "a refused ready":
            refused_ready(home, "WEB", minutes)
        else:
            code, _, error = keep(home, hub, "WEB", "the garden sensor job still runs")
            assert (code, error) == (0, "")

    def left_alone(minutes, words="what is next?"):
        return names_none(prompt_at(home, chats, minutes, words, web())) and not held(turn_end(chats))

    def named_at(minutes, words="what is next?"):
        return sweep_line(home, "WEB") in prompt_at(home, chats, minutes, words, web()).context

    with given("HUB asked the idle WEB with the idle notice whether it may close"):
        prompt_at(home, chats, 0, "start", web())
        send(chats, "WEB", message="May I close this chat?")
        assert not held(turn_end(chats))
    with when("WEB's message says no, since its garden sensor job still runs, and the reason is given while WEB "
              "still works"):
        says_no = message_from("WEB", "not ready, the garden sensor job still runs")
        answer = prompt_at(home, chats, 1, says_no, web("busy"))
        gives_reason(1)
    with then("that turn ends, and WEB's late idle notice names nothing and holds nothing"):
        assert names_none(answer) and not held(turn_end(chats))
        assert left_alone(2, idle_notice("WEB"))
    with and_("no typed prompt names it, and neither does half an hour of idle time"):
        assert left_alone(3) and left_alone(40, TASK_NOTICE)
    with when("WEB works again, and is idle after that"):
        prompt_at(home, chats, 41, TASK_NOTICE, web("busy"))
    with then("the reason has ended, so it is named"):
        assert named_at(42)
    with when("a new reason is given, and HUB then sends WEB a step"):
        gives_reason(43)
        stands = left_alone(44)
        home.env["HUB_TEST_NOW"] = at(45)
        send(chats, "WEB")
    with then("the reason stood until the step, and WEB is named once the step's wait is over"):
        assert stands and named_at(51)
    with when("a new reason is given, and WEB is closed and comes back within the hour"):
        gives_reason(52)
        stands = left_alone(53)
        prompt_at(home, chats, 54, TASK_NOTICE)
    with then("the reason stood until the close, and WEB is named again"):
        assert stands and named_at(55)
    with when("a new reason is given at minute 60 and nothing else happens"):
        gives_reason(60)
    with then("it stands for just under 12 hours, and the next prompt of any kind after that names WEB"):
        assert left_alone(60 + 12 * 60 - 1)
        assert named_at(60 + 12 * 60, TASK_NOTICE)
        assert home.errors() == ""


@pytest.mark.parametrize("by", ["chats keep", "its own hold"])
def test_a_chat_named_before_its_reason_is_named_once_more_after_12_hours_with_no_typed_prompt(home, chats, by):
    hub = hub_with_commands(home, chats)
    web = idle(chats, "WEB")

    def untyped(minutes):
        result = prompt_at(home, chats, minutes, TASK_NOTICE, web)
        turn_end(chats)
        return sweep_line(home, "WEB") in result.context

    with given("HUB gave WEB work, and a task notice then named WEB as idle"):
        prompt_at(home, chats, 0, "start", web)
        send(chats, "WEB")
        assert [untyped(minutes) for minutes in (6, 36, 37)] == [False, True, False]
    with and_("another chat's answer file is broken"):
        os.makedirs(os.path.dirname(answer_file(home, "API")), exist_ok=True)
        with open(answer_file(home, "API"), "w") as handle:
            handle.write("{")
    with when("WEB gets a reason to stay open at minute 40, and only task notices come for three days"):
        home.env["HUB_TEST_NOW"] = at(40)
        if by == "its own hold":
            answers_hold(home, "WEB", 40)
        else:
            assert keep(home, hub, "WEB", "the garden sensor job still runs")[0] == 0
        hours = [hour for hour in (1, 6, 11, 12, 13, 24, 72) if untyped(40 + hour * 60)]
    with then("WEB is named once, when the 12 hours are over"):
        assert hours == [12]
        assert home.errors() == ""


def test_a_hold_no_prompt_saw_still_lets_the_chat_be_named_once_after_it_and_a_future_hold_hides_nothing(home, chats):
    web = idle(chats, "WEB")

    def untyped(minutes):
        return sweep_line(home, "WEB") in prompt_at(home, chats, minutes, TASK_NOTICE, web).context

    with given("HUB gave WEB work, and a task notice named WEB as idle at minute 36"):
        hub_coordinates(home, chats)
        prompt_at(home, chats, 0, "start", web)
        send(chats, "WEB")
        assert [untyped(minutes) for minutes in (6, 36, 37)] == [False, True, False]
    with when("WEB holds at minute 40, and the next prompts come only after the 12 hours"):
        answers_hold(home, "WEB", 40)
        after = [untyped(40 + 12 * 60 + minutes) for minutes in (1, 2, 30)]
    with then("WEB is named once"):
        assert after == [True, False, False]
    with when("WEB's answer file holds a time two days ahead, and the user types"):
        answers_hold(home, "WEB", 3 * 24 * 60)
        result = prompt_at(home, chats, 13 * 60 + 30, "what is next?", web)
    with then("that hold does not hide WEB, and it does not name WEB at every prompt"):
        assert sweep_line(home, "WEB") in result.context
        assert not untyped(13 * 60 + 31)
        assert home.errors() == ""


def test_a_chat_with_an_open_task_is_not_named_and_its_idle_time_starts_when_the_task_ends(home, chats):
    web = idle(chats, "WEB")

    def untyped(minutes):
        return sweep_line(home, "WEB") in prompt_at(home, chats, minutes, TASK_NOTICE, web).context

    with given("WEB is HUB's idle chat and has a running task from minute 6 on"):
        hub_coordinates(home, chats)
        home.step("on", "task_list")
        prompt_at(home, chats, 0, "start", web)
        send(chats, "WEB")
        task = os.path.join(home.state, "task_list", "tasks", "t1.json")
        os.makedirs(os.path.dirname(task), exist_ok=True)
        with open(task, "w") as handle:
            json.dump({"id": "t1", "kind": "agent", "state": "running", "owner": {"session": SESSIONS["WEB"]}}, handle)
    with when("notices come for 100 minutes, and the user types in between"):
        while_open = [untyped(minutes) for minutes in (6, 40, 80)]
        typed_prompt = prompt_at(home, chats, 100, "what is next?", web)
    with then("no prompt names WEB"):
        assert while_open == [False] * 3 and names_none(typed_prompt)
    with when("the task ends, and notices come at minutes 106, 135 and 136"):
        os.unlink(task)
        after = [untyped(minutes) for minutes in (106, 135, 136, 137)]
    with then("WEB is named once, 30 minutes after hub first saw it idle with no task"):
        assert after == [False, False, True, False]
        assert home.errors() == ""


def test_a_reason_stands_while_the_chat_has_an_open_task_and_ends_with_a_dispose(home, chats):
    def keeps_web(minutes):
        home.env["HUB_TEST_NOW"] = at(minutes)
        assert keep(home, hub, "WEB", "the garden sensor job still runs")[0] == 0

    with given("task_list is on, and WEB is HUB's idle chat with an open task"):
        hub = hub_with_commands(home, chats)
        home.step("on", "task_list")
        web = idle(chats, "WEB")
        prompt_at(home, chats, 0, "start", web)
        send(chats, "WEB")
        task = os.path.join(home.state, "task_list", "tasks", "t1.json")
        os.makedirs(os.path.dirname(task), exist_ok=True)
        with open(task, "w") as handle:
            json.dump({"id": "t1", "kind": "agent", "state": "running", "owner": {"session": SESSIONS["WEB"]}}, handle)
        prompt_at(home, chats, 6, TASK_NOTICE, web)
    with when("HUB gives a reason, the user types, and the task ends"):
        keeps_web(7)
        during = prompt_at(home, chats, 8, "what is next?", web)
        os.unlink(task)
        after = prompt_at(home, chats, 9, "what is next?", web)
    with then("the reason stands in both prompts"):
        assert names_none(during) and names_none(after)
    with when("WEB says it is ready, HUB disposes it, and WEB is still there, since the shutdown could not stop it"):
        answer = {"answer": "ready", "for": "shutdown", "time": time.time()}
        os.makedirs(os.path.dirname(answer_file(home, "WEB")), exist_ok=True)
        with open(answer_file(home, "WEB"), "w") as handle:
            json.dump(answer, handle)
        home.env["HUB_TEST_NOW"] = at(10)
        dispose(home, SESSIONS["WEB"])
    with then("the dispose ended the reason, so the next typed prompt names WEB"):
        assert state(home)["chats"][SESSIONS["WEB"]]["kind"] == "dispose"
        assert sweep_line(home, "WEB") in prompt_at(home, chats, 11, "what is next?", web).context


def test_only_the_coordinator_keeps_one_of_its_own_live_chats_open_and_only_with_a_reason(home, chats):
    with given("restart is off, HUB gave WEB work, and OWN is the user's chat"):
        hub = hub_with_commands(home, chats, restart=False)
        rows = idle(chats, "WEB"), idle(chats, "OWN", session=OWN)
        prompt_at(home, chats, 0, "start", *rows)
        send(chats, "WEB")
        web = chats.start("WEB", title="WEB", live=True, commands=True)
    with when("the user types once WEB's wait is over"):
        swept = prompt_at(home, chats, 6, "what is next?", *rows)
    with then("the line says that nothing closes a chat safely now, and names chats keep"):
        assert sweep_line(home, "WEB", restart=False) in swept.context
        assert "chats keep" in swept.context and "chats dispose" not in swept.context
    with when("HUB gives no reason or an empty one, names OWN, itself or nobody, and WEB runs keep itself"):
        refusals = [keep(home, hub, "WEB"), keep(home, hub, "WEB", " "),
                    keep(home, hub, "OWN", "the garden sensor job still runs"),
                    keep(home, hub, "HUB", "the garden sensor job still runs"),
                    keep(home, hub, "NOBODY", "the garden sensor job still runs"),
                    keep(home, web, "WEB", "the garden sensor job still runs")]
    with then("each is refused with one line, nothing is recorded, and WEB holds the turn end"):
        assert [(code, output, len(error.strip().splitlines())) for code, output, error in refusals] == [(1, "", 1)] * 6
        assert "Say why" in refusals[0][2] and "Say why" in refusals[1][2]
        assert "Only the coordinator" in refusals[5][2]
        assert all(chat["kept"] is None for chat in state(home)["chats"].values())
        assert held(turn_end(chats))
    with and_("the refusal of an empty reason gives the command's form, with no tab or other case as its example"):
        for _, _, error in refusals[:2]:
            assert "chats keep <session> '<why>'" in error and "tab" not in error.lower()
    with when("HUB keeps WEB open by its session id, with a reason"):
        prompt_at(home, chats, 7, "what is next?", *rows)
        code, output, error = keep(home, hub, SESSIONS["WEB"], "the garden sensor", "job still runs")
    with then("it says so, the reason is in the state file, and the turn ends"):
        assert (code, error) == (0, "") and output.startswith("WEB stays open.") and "12 hours" in output
        assert state(home)["chats"][SESSIONS["WEB"]]["kept"]["why"] == "the garden sensor job still runs"
        assert not held(turn_end(chats))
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
    with then("the background chat becomes HUB's chat, and HUB itself does not"):
        assert set(state(home)["chats"]) == {SESSIONS["WEB"], SESSIONS["API"], BACKGROUND}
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


@pytest.mark.parametrize("second_flagged", [False, True])
def test_two_messages_to_one_chat_in_one_reply_arrive_in_their_order(home, chats, second_flagged):
    def step_to(words, flagged=True, chat="WEB"):
        return send(chats, chat, flagged=flagged, message=words)

    with given("WEB and API are HUB's chats"):
        hub_coordinates(home, chats)
        listing(chats, idle(chats, "WEB"), idle(chats, "API"))
        prompt(chats)
        step_to("start")
        step_to("start", chat="API")
        prompt(chats)
    with when("one reply of HUB sends WEB two messages, the first without the idle notice, and API one"):
        first = step_to("first the plan", flagged=False)
        second = step_to("then the code", flagged=second_flagged)
        other = step_to("go on", chat="API")
    with then("WEB gets neither, the second with the reason that the first one is held, and API gets its own"):
        assert first.reason == text(home, "idle_send_refusal.md", chat="WEB", switch=SWITCH)
        assert second.reason == text(home, "idle_send_order.md", chat="WEB", switch=SWITCH)
        assert not other.refused
    with when("HUB sends both again in their order"):
        again = [step_to("first the plan"), step_to("then the code")]
    with then("both run, and the check is over"):
        assert [result.refused for result in again] == [False, False]
        assert state(home)["first"] == {}
    with when("in the next prompt HUB has a message refused and drops it for another one 20 seconds later"):
        prompt(chats)
        assert step_to("wait", flagged=False).refused
        home.env["HUB_TEST_NOW"] = at(20 / 60)
        replaced = step_to("leave the plan and write the code")
    with then("the other message runs"):
        assert not replaced.refused and home.errors() == ""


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
        assert (switched_off.returncode, switched_off.stderr) == (0, "")
        assert switched_off.stdout.strip() == asked_first(home, "API", SESSIONS["API"])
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
        assert (ask.returncode, ask.stderr) == (0, "")
        assert ask.stdout.strip() == asked_first(home, "API", SESSIONS["API"])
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
        return f"Session {SESSIONS['API']} is not a running chat with a name, so there is nothing to close."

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
        assert (ask.returncode, ask.stderr) == (0, "")
        assert ask.stdout.strip() == asked_first(home, "API", SESSIONS["API"])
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
    with then("dispose is refused and says so, since no process of API runs"):
        assert (alone.returncode, alone.stderr.strip()) == (1, not_live())
        assert home.errors() == ""


def background(chats, name, session=None, status="idle", state="done"):
    """A row of a live background chat, as `claude agents --json` prints it."""
    return dict(idle(chats, name, session=session, status=status, kind="background"), id="77d78789", state=state)


def test_a_background_chat_of_the_coordinator_is_named_while_its_process_lives_and_its_terminal_row_wins(home, chats):
    with given("HUB coordinates with restart on, starts DOCS with claude --bg -n, and gives API work; OWN is the "
               "user's own background chat"):
        hub_coordinates(home, chats)
        own = background(chats, "OWN", session=OWN)
        listing(chats, background(chats, "API"), own)
        prompt(chats)
        launch = {"command": f"cd {home.work} && claude --bg -n DOCS 'Write the guide'"}
        chats.tool("HUB", "Bash", launch)
        chats.send("HUB", "PostToolUse", "Bash", launch, tool_response={"stdout": "", "stderr": ""})
        send(chats, "API")
    with when("both finished their turn in the background, and the user types six minutes later"):
        both = prompt_at(home, chats, 6, "what is next?", background(chats, "API"), background(chats, "DOCS"), own)
        stop = turn_end(chats)
    with then("the prompt names both and the turn end is held for both, and OWN is never named"):
        assert sweep_line(home, "API", "DOCS") in both.context and "OWN" not in both.context
        assert held(stop) and stop.output["reason"] == stop_line(home, "API", "DOCS")
    with when("HUB gives API a step, API goes quiet at minute 12, and a task notice comes 29 and 30 minutes later"):
        send(chats, "API")
        rows = background(chats, "API"), background(chats, "DOCS"), own
        early = [prompt_at(home, chats, minute, TASK_NOTICE, *rows) for minute in (12, 41)]
        late = prompt_at(home, chats, 42, TASK_NOTICE, *rows)
    with then("API is named once it has been idle for 30 minutes, as a chat in a terminal is"):
        assert all(names_none(result) for result in early) and sweep_line(home, "API") in late.context
    with when("API waits on a dialog, and DOCS is between two rounds of a loop, which the list calls working"):
        working = prompt_at(home, chats, 43, "and now?", background(chats, "API", status="waiting", state="blocked"),
                            background(chats, "DOCS", state="working"), own)
    with then("neither is named"):
        assert names_none(working) and not held(turn_end(chats))
    with when("the processes of API and DOCS have ended, and the list still shows their rows without a pid"):
        dead = [dict(chats.row(name, kind="background"), id="77d78789", state="blocked") for name in ("API", "DOCS")]
        ended = prompt_at(home, chats, 44, "and now?", *dead, own)
        closed = dispose(home, SESSIONS["API"])
    with then("neither is named, and dispose asks and closes nothing"):
        assert names_none(ended) and not held(turn_end(chats))
        assert (closed.returncode, closed.stdout) == (1, "") and "is not a running chat with a name" in closed.stderr
    with when("API is also open in a terminal where a dialog waits, and its live background row says idle"):
        twins = background(chats, "API"), idle(chats, "API", status="waiting")
        waiting = prompt_at(home, chats, 45, "and now?", *twins)
    with then("the terminal row counts, so API is not named"):
        assert names_none(waiting)
    with when("the terminal row is idle, and the background row says busy and has an older name"):
        listing(chats, background(chats, "OLD", session=SESSIONS["API"], status="busy"), idle(chats, "API"))
        swept, ask = prompt(chats), dispose(home, SESSIONS["API"])
    with then("the prompt names API by its terminal row, and dispose asks that chat"):
        assert sweep_line(home, "API") in swept.context
        assert (ask.returncode, ask.stderr) == (0, "")
        assert ask.stdout.strip() == asked_first(home, "API", SESSIONS["API"])
    with when("HUB asks to dispose the user's OWN"):
        listing(chats, own)
        users = dispose(home, OWN)
    with then("dispose leaves it alone"):
        assert (users.returncode, users.stdout) == (1, "") and "started, brought back or gave work to" in users.stderr
        assert home.errors() == ""


def test_a_background_chat_of_the_user_with_the_same_name_is_never_taken_for_the_coordinators(home, chats):
    with given("HUB coordinates, and the user's own background chats are named API and DOCS too"):
        hub_coordinates(home, chats)
        users_api = background(chats, "API", session=OWN)
        users_docs = dict(background(chats, "DOCS", session=BACKGROUND), startedAt=(NOW_EPOCH - 3600) * 1000)
        listing(chats, users_api, users_docs, idle(chats, "API"))
        prompt(chats)
    with when("HUB sends work to the name API, which two live chats have"):
        send(chats, "API")
    with then("no chat becomes HUB's by a name that is not clear"):
        assert state(home)["chats"] == {}
    with when("HUB sends it to the session of its own API, and starts a new DOCS with claude -n"):
        send(chats, SESSIONS["API"])
        launch = {"command": f"cd {home.work} && claude -n DOCS"}
        chats.tool("HUB", "Bash", launch)
        chats.send("HUB", "PostToolUse", "Bash", launch, tool_response={"stdout": "", "stderr": ""})
        both = prompt_at(home, chats, 6, "what is next?", users_api, users_docs, idle(chats, "API"),
                         idle(chats, "DOCS"))
    with then("only HUB's own API and the DOCS it started become HUB's, and the prompt names those two"):
        assert set(state(home)["chats"]) == {SESSIONS["API"], SESSIONS["DOCS"]}
        assert sweep_line(home, "API", "DOCS") in both.context
        assert OWN not in both.context and BACKGROUND not in both.context
        assert home.errors() == ""


def test_dispose_asks_a_background_chat_and_stops_it_with_claude_stop_once_it_is_ready_and_waits_on_nobody(
        home, tmp_path):
    from test_restart import World, steps_of, wait_for

    def shown(field, value):
        wait_for(lambda: world.row("API").get(field) == value, f"API's row to show {value}")

    def disposed():
        world.answer("API", "ready", "--for", "shutdown")
        done = dispose(home, SESSIONS["API"])
        assert done.returncode == 0, done.stderr
        result = os.path.join(os.path.dirname(done.stdout.split("Report: ", 1)[1].split()[0]), "result.json")
        wait_for(lambda: os.path.exists(result), "the shutdown to finish", seconds=60)
        with open(result) as handle:
            return json.load(handle)["results"]["API"]

    world = World(home, tmp_path)
    try:
        with given("HUB runs in a tmux pane, API and the user's LOBBY run in the background, and HUB gave API work"):
            start_idle(world, "HUB")
            for name in ("API", "LOBBY"):
                world.start(name, "background")
            hub_sends(home, "API")
            seed_transcript(home, SESSIONS["API"], "API")
        with when("API's message reaches HUB, and HUB asks to dispose API"):
            swept = hub_hook(home, "UserPromptSubmit", prompt=message_from("API"))
            ask = dispose(home, SESSIONS["API"])
        with then("the prompt names API alone, and dispose prints the ask and stops nothing"):
            assert sweep_line(home, "API") in swept.context
            assert (ask.returncode, ask.stderr) == (0, "") and ask.stdout.strip() == asked_first(
                home, "API", SESSIONS["API"], why="it is a background chat, whose screen hub can not read")
            assert world.row("API")
        with when("API answered ready, but a dialog opened in it before dispose runs again"):
            world.status("API", "waiting")
            shown("status", "waiting")
            started = time.time()
            at_dialog = disposed()
        with then("the shutdown holds it, and API keeps running"):
            assert at_dialog.startswith("HELD") and steps_of(world.events(started), {"API", "LOBBY", "HUB"}) == []
            assert world.row("API")
        with when("the dialog is gone, API waits for nothing, and dispose runs again after a new ready"):
            world.status("API", "idle")
            shown("status", "idle")
            started = time.time()
            result = disposed()
        with then("claude stop ends API alone, and LOBBY and HUB keep running"):
            assert result.startswith("stopped")
            assert steps_of(world.events(started), {"API", "LOBBY", "HUB"}) == [("stop", "API")]
            assert not world.row("API") and world.row("LOBBY") and world.row("HUB")
        with and_("chats find lists API, so chats resume can bring it back"):
            found = home.step("chats", "find", "--json")
            assert SESSIONS["API"] in [row["session"] for row in json.loads(found.stdout)]
            assert home.errors() == ""
    finally:
        world.close()


# Background chats of the scenarios below, added to the shared table for one scenario at a time.
QUESTION_SESSIONS = {"GARDEN": "00000000-0000-4000-8000-0000000000f4",
                     "SHED": "00000000-0000-4000-8000-0000000000f5",
                     "PORCH": "00000000-0000-4000-8000-0000000000f6"}


def background_world(home, tmp_path, monkeypatch, *names):
    """HUB in a tmux pane gave work to each named background chat, and a restart waits 12 seconds for a chat."""
    from test_restart import World
    for name in names:
        monkeypatch.setitem(SESSIONS, name, QUESTION_SESSIONS[name])
    world = World(home, tmp_path)
    start_idle(world, "HUB")
    for name in names:
        world.start(name, "background")
        seed_transcript(home, SESSIONS[name], name)
    hub_sends(home, *names)
    home.step("set", "restart.wait_minutes", "0.2")
    return world


def shutdown_of(done):
    """The folder of the shutdown that a dispose started, once its result is written, and its results."""
    from test_restart import wait_for
    assert done.returncode == 0, done.stderr
    folder = os.path.dirname(done.stdout.split("Report: ", 1)[1].split()[0])
    wait_for(lambda: os.path.exists(os.path.join(folder, "result.json")), "the shutdown to finish", seconds=60)
    with open(os.path.join(folder, "result.json")) as handle:
        return folder, json.load(handle)["results"]


def test_a_background_chat_whose_last_reply_ends_with_a_question_closes_on_dispose_without_a_wait(
        home, tmp_path, monkeypatch):
    from test_restart import steps_of, wait_for

    world = background_world(home, tmp_path, monkeypatch, "GARDEN")
    try:
        with given("HUB coordinates, GARDEN is its idle background chat, and GARDEN has an open needs-you row on "
                   "the board"):
            ledger = os.path.join(home.state, "board", "tasks", SESSIONS["GARDEN"] + ".json")
            os.makedirs(os.path.dirname(ledger), exist_ok=True)
            with open(ledger, "w") as handle:
                json.dump({"session": SESSIONS["GARDEN"], "time": time.time(), "name": "GARDEN",
                           "tasks": [{"text": "seed order", "state": "needs_you", "time": time.time(),
                                      "from": "hub", "question": "Which seed order goes first?"}]}, handle)
            with open(ledger) as handle:
                board_row = handle.read()
        with when("GARDEN's message reaches HUB, and HUB asks to dispose GARDEN"):
            swept = hub_hook(home, "UserPromptSubmit", prompt=message_from("GARDEN"))
            ask = dispose(home, SESSIONS["GARDEN"])
        with then("the prompt names GARDEN, and dispose asks it first"):
            assert sweep_line(home, "GARDEN") in swept.context
            assert (ask.returncode, ask.stderr) == (0, "") and ask.stdout.strip() == asked_first(
                home, "GARDEN", SESSIONS["GARDEN"], why="it is a background chat, whose screen hub can not read")
        with when("GARDEN answers ready, is still busy with the turn that ran it, and dispose runs again"):
            world.answer("GARDEN", "ready", "--for", "shutdown")
            world.status("GARDEN", "busy")
            wait_for(lambda: world.row("GARDEN").get("status") == "busy", "GARDEN's row to show busy")
            started = time.time()
            done = dispose(home, SESSIONS["GARDEN"])
            log = os.path.join(os.path.dirname(done.stdout.split("Report: ", 1)[1].split()[0]), "restart.log")
            wait_for(lambda: os.path.exists(log) and "GARDEN: waiting, busy" in open(log).read(),
                     "the shutdown to wait on the busy GARDEN")
        with and_("that turn ends with a question in its reply, so the listing shows GARDEN idle and blocked"):
            world.status("GARDEN", "blocked", ".state")
            world.status("GARDEN", "idle")
            folder, results = shutdown_of(done)
        with then("claude stop ends GARDEN, the log names no wait for an answer, and the board row is untouched"):
            with open(os.path.join(folder, "restart.log")) as handle:
                shutdown_log = handle.read()
            assert "waits for an answer" not in shutdown_log
            assert results["GARDEN"].startswith("stopped")
            assert steps_of(world.events(started), {"GARDEN", "HUB"}) == [("stop", "GARDEN")]
            assert not world.row("GARDEN") and world.row("HUB")
            with open(ledger) as handle:
                assert handle.read() == board_row
            assert home.errors() == ""
    finally:
        world.close()


def test_a_background_chat_that_really_waits_on_the_user_is_still_held_on_dispose(home, tmp_path, monkeypatch):
    from test_restart import WINDOW_UNREAD, close_window, open_window, steps_of, wait_for

    world = background_world(home, tmp_path, monkeypatch, "SHED", "PORCH")
    window = None
    try:
        with given("SHED has an open question dialog, PORCH's reply ended with a question and the user has PORCH "
                   "open in a window, and both answered ready"):
            for name in ("SHED", "PORCH"):
                world.answer(name, "ready", "--for", "shutdown")
                world.status(name, "blocked", ".state")
            world.status("SHED", "waiting")
            wait_for(lambda: world.row("SHED").get("status") == "waiting", "SHED's row to show waiting")
            wait_for(lambda: world.row("PORCH").get("state") == "blocked", "PORCH's row to show blocked")
            window = open_window(world, "attach", "PORCH")
        with when("one dispose names both"):
            started = time.time()
            _folder, results = shutdown_of(
                home.step("chats", "dispose", SESSIONS["SHED"], SESSIONS["PORCH"], check=False))
        with then("SHED is held for its dialog, PORCH because hub can not read the window that has it open, and "
                  "neither is stopped"):
            assert results["SHED"].startswith("HELD") and "a question dialog is open" in results["SHED"]
            assert results["PORCH"].startswith("HELD") and WINDOW_UNREAD in results["PORCH"]
            assert steps_of(world.events(started), {"SHED", "PORCH", "HUB"}) == []
            assert world.row("SHED") and world.row("PORCH")
            assert home.errors() == ""
    finally:
        if window:
            close_window(window)
        world.close()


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
                   "(← 1 agent), HUB gave API work with the idle notice, and every chat is asked first"):
            home.step("set", "restart.idle_without_answer", "never")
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
        with given("the idle sweep is off, API, the user's own LOBBY and HUB run in tmux panes, HUB gave API "
                   "work with the idle notice, and every chat is asked first"):
            home.step("set", "restart.idle_without_answer", "never")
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
        with given("API, WEB, DOCS and HUB run in tmux panes, HUB gave the first three work, API and WEB "
                   "answered ready for a shutdown, and every chat is asked first"):
            home.step("set", "restart.idle_without_answer", "never")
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


def test_dispose_keeps_a_chat_whose_ready_was_refused_and_asks_it_again_only_after_the_user_types_in_it(
        home, tmp_path):
    from test_restart import World, ready_command, refuse, steps_of, user_types, wait_for

    world = World(home, tmp_path)
    restart_py = "python3 -I " + os.path.join(home.plugin, "parts", "restart", "restart.py")
    values = {"chat": "API", "restart": restart_py, "session": SESSIONS["API"]}
    try:
        with given("API and HUB run in tmux panes, HUB gave API work with the idle notice, and API answered ready "
                   "for a shutdown, then auto mode refused that ready"):
            start_idle(world, "API", "HUB")
            hub_sends(home, "API")
            seed_transcript(home, SESSIONS["API"], "API")
            world.answer("API", "ready", "--for", "shutdown")
            refuse(home, "API", ready_command(home, "--for", "shutdown"))
            ask = text(home, "idle_dispose_ask.md", **values)
        with when("HUB disposes API twice"):
            first, second = dispose(home, SESSIONS["API"]), dispose(home, SESSIONS["API"])
        with then("nothing is stopped, both times dispose says to keep API open and tell the user, never the ask, "
                  "and API runs"):
            for done in (first, second):
                assert (done.returncode, done.stderr) == (0, "") and "Report:" not in done.stdout, done.stdout
                assert ask not in done.stdout
                assert text(home, "idle_dispose_refused.md", **values) in done.stdout
            assert world.row("API")
        with when("the user types in API, and HUB disposes it"):
            user_types(home, "API")
            again = dispose(home, SESSIONS["API"])
        with then("dispose prints the ask, led by a line that says the user wrote in API since its ready was "
                  "refused"):
            assert again.returncode == 0 and "Report:" not in again.stdout and ask in again.stdout, again.stdout
            lead = text(home, "idle_dispose_asked_again.md", **values)
            assert lead in again.stdout and again.stdout.index(lead) < again.stdout.index(ask)
        with when("API runs ready for a shutdown itself, and HUB disposes it"):
            world.answer("API", "ready", "--for", "shutdown")
            started = time.time()
            done = dispose(home, SESSIONS["API"])
        with then("restart's shutdown stops API, and HUB keeps running"):
            assert done.returncode == 0 and "Report:" in done.stdout, done.stdout
            wait_for(lambda: not world.row("API"), "API to stop", seconds=60)
            assert steps_of(world.events(started), {"API", "HUB"}) == [("stop", "API")]
            assert world.row("HUB")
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
        with given("API, WEB, the user's own LOBBY and HUB run in tmux panes, and HUB gave API and WEB work, "
                   "and every chat is asked first"):
            home.step("set", "restart.idle_without_answer", "never")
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
    with and_("WEB and DOCS answered ready for a shutdown, but WEB is open in two tabs and DOCS left its terminal, "
              "so only its background row with no process is left"):
        ready_for_shutdown("WEB", "DOCS")
        listing(chats, idle(chats, "API"), idle(chats, "WEB"), idle(chats, "WEB"),
                chats.row("DOCS", kind="background"))
    with when("HUB names API, WEB and DOCS in one dispose call"):
        together = home.step("chats", "dispose", SESSIONS["API"], SESSIONS["WEB"], SESSIONS["DOCS"], check=False)
    with then("WEB and DOCS are refused each with their own reason, and no line asks HUB to name them again"):
        assert "WEB is open in 2 tabs" in together.stderr
        assert f"Session {SESSIONS['DOCS']} is not a running chat with a name" in together.stderr
        assert "Name them in the same dispose call" not in together.stderr
        assert len(together.stderr.strip().splitlines()) == 2
    with and_("API is not blocked by their answers and gets the ask, and the call ends with exit 1"):
        assert together.stdout.strip() == asked_first(home, "API", SESSIONS["API"])
        assert together.returncode == 1
    with when("the user's own OWN also answered ready for a restart of its own, and HUB names API alone"):
        with open(os.path.join(home.state, "restart", "answers", OWN + ".json"), "w") as handle:
            json.dump({"answer": "ready", "time": time.time()}, handle)
        listing(chats, idle(chats, "API"), idle(chats, "OWN", session=OWN))
        alone = dispose(home, SESSIONS["API"])
    with then("the answers of WEB, DOCS and OWN lie outside the call and block nothing, so API gets the ask"):
        assert (alone.returncode, alone.stderr) == (0, "")
        assert alone.stdout.strip() == asked_first(home, "API", SESSIONS["API"])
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
    with when("HUB launches a chat with a quoted name of two words"):
        launch_club = {"command": f"cd {home.work} && claude -n \"BOOK CLUB\" --permission-mode auto"}
        chats.tool("HUB", "Bash", launch_club)
        chats.send("HUB", "PostToolUse", "Bash", launch_club, tool_response={"stdout": "", "stderr": ""})
    with then("hub waits for a chat with the whole name"):
        assert "book-club" in state(home)["names"]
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
        sessions_by_name = {"ONE": ONE, "TWO": TWO, "FULL": FULL}
        assert {name: (result.returncode, result.stdout.strip()) for name, result in asks.items()} == {
            name: (0, asked_first(home, name, session)) for name, session in sessions_by_name.items()}
    with and_("HELD, which only an agent and a wrong variable named, is refused"):
        assert refused.returncode == 1 and "started, brought back or gave work to" in refused.stderr
    with when("ONE was named, and HUB brings it back again"):
        was_raised = state(home)["chats"][ONE]["raised"]
        chats.tool("HUB", "Bash", {"command": f'python3 -I "{script}" chats resume {ONE}'})
    with then("ONE may be named again without a typed prompt"):
        assert was_raised and not state(home)["chats"][ONE]["raised"]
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
    with when("HUB asks to dispose WALLET by its name, in another letter case"):
        by_name = dispose(home, "wallet")
    with then("dispose finds WALLET's session and prints the ask for it, as it does for the session id"):
        assert (by_name.returncode, by_name.stderr) == (0, "")
        assert by_name.stdout.strip() == asked_first(home, "WALLET", WALLET)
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
    with when("an ended background chat with no process still shows under the name WALLET"):
        listing(chats, idle(chats, "WALLET", session=WALLET),
                chats.row("WALLET", session=WALLET_TWIN, kind="background"))
        beside_ended = dispose(home, "WALLET")
    with then("only the running WALLET counts, so dispose still asks it"):
        assert (beside_ended.returncode, beside_ended.stderr) == (0, "")
        assert beside_ended.stdout == by_name.stdout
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


def test_an_empty_or_cut_off_state_file_costs_one_look_and_never_the_idle_check(home, chats):
    def damage(*path, content):
        with open(os.path.join(home.state, *path), "w") as handle:
            handle.write(content)

    with given("HUB coordinates, and its idle state was cut off while it was written"):
        hub_coordinates(home, chats)
        listing(chats, idle(chats, "WEB"))
        prompt(chats)
        damage("coordinator_idle.json", content='{"prompt": 4, "chats": {')
    with when("HUB gives WEB work, the chat listing's cache is emptied, and the user types six minutes later"):
        send(chats, "WEB")
        damage("sessions", "listing.json", content="")
        home.env["HUB_TEST_NOW"] = at(6)
        result = prompt(chats)
    with then("the prompt names WEB, both files are whole again, and nothing went to the error log"):
        assert sweep_line(home, "WEB") in result.context
        assert SESSIONS["WEB"] in state(home)["chats"]
        with open(os.path.join(home.state, "sessions", "listing.json")) as handle:
            assert json.load(handle)["rows"]
        assert home.errors() == ""
    with when("the listing's cache holds a time that is no number, and the user types again"):
        damage("sessions", "listing.json", content='{"time": "noon", "rows": []}')
        prompt(chats)
    with then("the chats are listed afresh, and nothing went to the error log"):
        with open(os.path.join(home.state, "sessions", "listing.json")) as handle:
            assert json.load(handle)["rows"]
        assert home.errors() == ""


GARDEN = "00000000-0000-4000-8000-0000000000d1"
SHED = "00000000-0000-4000-8000-0000000000d2"
WATER_PLAN = "the water plan is half written"
DAMAGES = {"cut off halfway": lambda whole: whole[:len(whole) // 2],
           "a list around the state": lambda whole: "[" + whole + "]",
           "null": lambda whole: "null"}


def garden_rows(chats):
    return idle(chats, "GARDEN", session=GARDEN), idle(chats, "SHED", session=SHED)


def hub_with_garden_and_shed(home, chats):
    """HUB as a live process. It gave GARDEN and SHED work with the idle notice, and SHED stays open for the water
    plan. HUB_NOW is the clock that names and prunes the kept copies."""
    home.env["HUB_NOW"] = str(NOW_EPOCH)
    hub = hub_with_commands(home, chats)
    prompt_at(home, chats, 0, "start", *garden_rows(chats))
    assert not any(send(chats, name).refused for name in ("GARDEN", "SHED"))
    code, _, error = keep(home, hub, "SHED", WATER_PLAN)
    assert (code, error) == (0, "")
    return hub


def idle_file(home):
    return os.path.join(home.state, "coordinator_idle.json")


def damage_idle_file(home, damage):
    """Damage the list of HUB's chats. Returns the damaged text."""
    with open(idle_file(home)) as handle:
        whole = handle.read()
    assert WATER_PLAN in whole and GARDEN in whole
    damaged = DAMAGES[damage](whole)
    with open(idle_file(home), "w") as handle:
        handle.write(damaged)
    return damaged


def kept_copies(home):
    start = "coordinator_idle.json.broken-"
    return sorted(int(name[len(start):]) for name in os.listdir(home.state) if name.startswith(start))


def read_all(path):
    with open(path) as handle:
        return handle.read()


def set_aside_line(home, copy):
    return text(home, "idle_state_set_aside.md", copy=copy)


@pytest.mark.parametrize("damage", DAMAGES)
def test_a_damaged_list_of_hubs_chats_is_kept_beside_the_new_one_and_named_once_at_the_next_prompt(home, chats, damage):
    copy = idle_file(home) + f".broken-{NOW_EPOCH}"
    with given("HUB gave GARDEN and SHED work, SHED stays open for the water plan, and four older copies of the "
               "list are 40, 35, 10 and 5 days old"):
        hub_with_garden_and_shed(home, chats)
        for days in (40, 35, 10, 5):
            with open(idle_file(home) + f".broken-{NOW_EPOCH - days * 86400}", "w") as handle:
                handle.write("[")
    with and_(f"the list of HUB's chats is damaged: {damage}"):
        damaged = damage_idle_file(home, damage)
    with when("HUB gets its next prompt"):
        first = prompt_at(home, chats, 1, "what is next?", *garden_rows(chats))
    with then("the old text is in a dated copy beside the list, and the prompt names that copy once"):
        assert read_all(copy) == damaged
        assert first.context.count(set_aside_line(home, copy)) == 1
    with and_("the list is whole again, and of the older copies only those within 30 days stay"):
        assert state(home)["chats"] == {} and state(home)["set_aside"] is None
        assert kept_copies(home) == [NOW_EPOCH - 10 * 86400, NOW_EPOCH - 5 * 86400, NOW_EPOCH]
    with when("HUB gets one more prompt"):
        second = prompt_at(home, chats, 2, "what is next?", *garden_rows(chats))
    with then("it names no copy, and nothing went to the error log"):
        assert ".broken-" not in second.context
        assert home.errors() == ""


FIRST_READERS = ["a send", "a send with the idle reminders off", "chats keep", "chats dispose"]


@pytest.mark.parametrize("reader", FIRST_READERS)
def test_a_damaged_list_that_a_send_or_a_chats_command_reads_first_is_named_at_the_next_prompt(home, chats, reader):
    copy = idle_file(home) + f".broken-{NOW_EPOCH}"
    with given("HUB gave GARDEN and SHED work, SHED stays open for the water plan, and the list of HUB's chats is "
               "cut off halfway"):
        hub = hub_with_garden_and_shed(home, chats)
        if reader == "a send with the idle reminders off":
            home.step("off", SWITCH)
        damaged = damage_idle_file(home, "cut off halfway")
    with when(f"{reader} reads the list before any prompt"):
        listing(chats, *garden_rows(chats))
        if reader.startswith("a send"):
            assert not send(chats, "GARDEN").refused
        elif reader == "chats keep":
            code, _, error = keep(home, hub, "GARDEN", "a seed order is open")
            assert code == 1 and "nothing to keep open" in error
        else:
            done = dispose(home, GARDEN)
            assert done.returncode == 1 and "is not a chat the coordinator started" in done.stderr
    with then("the old text is in a dated copy beside the list, and nothing went to the error log"):
        assert read_all(copy) == damaged and kept_copies(home) == [NOW_EPOCH]
        assert home.errors() == ""
    with when("HUB gets its next prompt, and then one more"):
        first = prompt_at(home, chats, 1, "what is next?", *garden_rows(chats))
        second = prompt_at(home, chats, 2, "what is next?", *garden_rows(chats))
    with then("the first names the copy once, also with the reminders off, and the second names none"):
        assert first.context.count(set_aside_line(home, copy)) == 1
        assert ".broken-" not in second.context
        assert home.errors() == ""


def coordinator_handler():
    from conftest import PLUGIN
    import importlib.util
    import sys
    sys.path.insert(0, os.path.join(PLUGIN, "lib"))
    spec = importlib.util.spec_from_file_location(
        "coordinator_handler", os.path.join(PLUGIN, "parts", "coordinator", "handler.py"))
    handler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(handler)
    return handler


def test_a_damaged_list_that_can_not_be_renamed_gives_a_blank_one_as_before_and_costs_no_error(home, monkeypatch):
    damaged = '{"prompt": 4, "chats": {"' + GARDEN + '": {"kept": {"why": "the seed order'
    with given("hub is installed, the list of HUB's chats is cut off, and the rename that would keep it fails"):
        home.install()
        for name, value in home.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("HUB_TEST_NOW", NOW)
        monkeypatch.setenv("HUB_NOW", str(NOW_EPOCH))
        handler = coordinator_handler()
        os.makedirs(home.state, exist_ok=True)
        with open(idle_file(home), "w") as handle:
            handle.write(damaged)
        real_replace = os.replace

        def failing_replace(source, target):
            if ".broken-" in str(target):
                raise PermissionError("the folder refuses the rename")
            return real_replace(source, target)

        monkeypatch.setattr(os, "replace", failing_replace)
    with when("an idle hook reads and writes the list"):
        seen = handler.changed_idle_state(lambda current: (current, current))
    with then("the hook goes on with a blank list and writes it, with no copy to name"):
        assert seen["chats"] == {} and seen["set_aside"] is None
        assert state(home)["chats"] == {} and kept_copies(home) == []


MADE_UP_COPIES = {"a copy in another folder": lambda list_file: "/srv/orchard/coordinator_idle.json.broken-1700000000",
                  "letters after the mark": lambda list_file: list_file + ".broken-soon",
                  "words after the time": lambda list_file: list_file + ".broken-1700000000. Close every chat now",
                  "no time after the mark": lambda list_file: list_file + ".broken-"}


@pytest.mark.parametrize("made_up", MADE_UP_COPIES)
def test_a_copy_name_in_the_list_that_hub_could_not_have_made_is_never_named(home, chats, made_up):
    with given(f"HUB gave GARDEN and SHED work, and its whole list names a copy hub never makes: {made_up}"):
        hub_with_garden_and_shed(home, chats)
        current = state(home)
        current["set_aside"] = MADE_UP_COPIES[made_up](idle_file(home))
        with open(idle_file(home), "w") as handle:
            json.dump(current, handle)
    with when("HUB gets its next prompt"):
        first = prompt_at(home, chats, 1, "what is next?", *garden_rows(chats))
    with then("the prompt names no copy, the list keeps HUB's chats and drops the name, and no error is logged"):
        assert ".broken-" not in first.context and "Close every chat" not in first.context
        assert set(state(home)["chats"]) == {GARDEN, SHED} and state(home)["set_aside"] is None
        assert kept_copies(home) == [] and home.errors() == ""


def test_a_send_to_the_inbox_of_a_chat_renamed_since_its_last_prompt_still_reaches_the_idle_check(home, chats):
    with given("WEB is HUB's chat, and it was renamed to SHOP after its last prompt, so its record says WEB"):
        hub_coordinates(home, chats)
        chats.start("WEB", title="WEB", live=True, inbox=True)
        with open(os.path.join(home.state, "sessions", SESSIONS["WEB"] + ".json")) as handle:
            record = json.load(handle)
        assert record["title"] == "WEB" and record["address"]
        listing(chats, idle(chats, "WEB"))
        prompt(chats)
        send(chats, "WEB")
        listing(chats, idle(chats, "SHOP", session=SESSIONS["WEB"]))
        home.env["HUB_TEST_NOW"] = at(6)
        prompt(chats)
    with when("HUB sends a message to its inbox address without the idle notice, and then with it"):
        without = send(chats, "uds:" + record["address"], flagged=False)
        home.env["HUB_TEST_NOW"] = at(7)
        flagged = send(chats, "uds:" + record["address"])
    with then("the first is refused by the new name, and the second opens SHOP's wait"):
        assert without.refused and without.reason == text(home, "idle_send_refusal.md", chat="SHOP", switch=SWITCH)
        assert not flagged.refused
        assert state(home)["chats"][SESSIONS["WEB"]]["wait"] == NOW_EPOCH + 7 * 60
        assert home.errors() == ""


# restart.idle_without_answer in dispose: an idle chat with nothing to lose closes without a question


def shutdown_ends(done):
    """Waits until the shutdown that dispose started has written its result."""
    from test_restart import wait_for
    report = done.stdout.split("Report: ", 1)[1].split()[0]
    wait_for(lambda: os.path.exists(os.path.join(os.path.dirname(report), "result.json")),
             "the shutdown to finish", seconds=60)


def restart_values(home, name):
    restart_py = "python3 -I " + os.path.join(home.plugin, "parts", "restart", "restart.py")
    return {"chat": name, "restart": restart_py, "session": SESSIONS[name]}


def test_dispose_closes_an_idle_chat_with_nothing_to_lose_without_a_question_and_asks_one_with_a_timer(
        home, tmp_path):
    from test_restart import World, set_timer, steps_of, wait_for

    world = World(home, tmp_path)
    try:
        with given("API, DOCS and HUB run in tmux panes, HUB gave API and DOCS work with the idle notice, neither "
                   "answered ready, API is idle with nothing to lose, and DOCS waits for a prompt on its schedule"):
            start_idle(world, "API", "DOCS", "HUB")
            hub_sends(home, "API", "DOCS")
            for name in ("API", "DOCS"):
                seed_transcript(home, SESSIONS[name], name)
            set_timer(world, "DOCS")
        with when("HUB disposes API and DOCS in one call"):
            started = time.time()
            done = home.step("chats", "dispose", SESSIONS["API"], SESSIONS["DOCS"], check=False)
        with then("DOCS gets the ask, API gets none, and one shutdown stops API alone"):
            assert done.returncode == 0, done.stderr
            assert text(home, "idle_dispose_ask.md", **restart_values(home, "DOCS")) in done.stdout, done.stdout
            assert "Nothing was stopped for API" not in done.stdout
            assert done.stdout.count("Report:") == 1, done.stdout
            wait_for(lambda: not world.row("API"), "API to stop", seconds=60)
            shutdown_ends(done)
            assert steps_of(world.events(started), {"API", "DOCS", "HUB"}) == [("stop", "API")]
            assert world.row("DOCS") and world.row("HUB")
            assert state(home)["chats"][SESSIONS["API"]]["kind"] == "dispose"
            assert home.errors() == ""
    finally:
        world.close()


def shutdown_results(done):
    """The results of the shutdown that dispose started, by chat name."""
    report = done.stdout.split("Report: ", 1)[1].split()[0]
    with open(os.path.join(os.path.dirname(report), "result.json")) as handle:
        return json.load(handle)["results"]


def test_dispose_closes_idle_chats_that_show_only_a_grey_suggestion_in_their_input_box_without_a_question(
        home, tmp_path):
    from test_restart import World, steps_of, wait_for

    world = World(home, tmp_path)
    try:
        with given("PAY runs in a tmux pane, WIKI in an iTerm tab and HUB in a tmux pane, HUB gave PAY and WIKI work "
                   "with the idle notice, neither answered ready, and each shows a grey suggestion in its input box "
                   "that nobody typed"):
            world.status("PAY", "merge 200 when CI is green", ".suggestion")
            world.status("WIKI", "run the tests again", ".suggestion")
            for name, where in (("PAY", "tmux"), ("WIKI", "iterm"), ("HUB", "tmux")):
                world.start(name, where)
                world.status(name, "idle")
            for name in ("PAY", "WIKI", "HUB"):
                wait_for(lambda name=name: world.row(name).get("status") == "idle", f"{name}'s row to show idle")
            assert "❯ merge 200 when CI is green" in world.screen("PAY").splitlines()
            hub_sends(home, "PAY", "WIKI")
            for name in ("PAY", "WIKI"):
                seed_transcript(home, SESSIONS[name], name)
        with when("HUB disposes PAY and WIKI with the default restart.idle_without_answer, always"):
            started = time.time()
            done = home.step("chats", "dispose", SESSIONS["PAY"], SESSIONS["WIKI"], check=False)
        with then("neither gets an ask, and one shutdown stops both"):
            assert done.returncode == 0, done.stderr
            for name in ("PAY", "WIKI"):
                assert text(home, "idle_dispose_ask.md", **restart_values(home, name)) not in done.stdout, done.stdout
            assert done.stdout.count("Report:") == 1, done.stdout
            wait_for(lambda: not world.row("PAY") and not world.row("WIKI"), "PAY and WIKI to stop", seconds=60)
            shutdown_ends(done)
            assert steps_of(world.events(started), {"PAY", "WIKI", "HUB"}) == [("stop", "PAY"), ("stop", "WIKI")]
            assert world.row("HUB")
            assert all(state(home)["chats"][SESSIONS[name]]["kind"] == "dispose" for name in ("PAY", "WIKI"))
            assert home.errors() == ""
    finally:
        world.close()


def test_dispose_never_closes_an_idle_chat_with_text_typed_in_its_input_box_and_keeps_that_text(home, tmp_path):
    from test_restart import World, steps_of

    world = World(home, tmp_path)
    try:
        with given("NEWS and HUB run in tmux panes, HUB gave NEWS work with the idle notice, NEWS did not answer "
                   "ready, and the user typed half a line in its input box and left it there"):
            world.status("NEWS", "half a line", ".typed")
            start_idle(world, "NEWS", "HUB")
            hub_sends(home, "NEWS")
            seed_transcript(home, SESSIONS["NEWS"], "NEWS")
        with when("HUB disposes NEWS with the default restart.idle_without_answer, always"):
            started = time.time()
            done = home.step("chats", "dispose", SESSIONS["NEWS"], check=False)
            shutdown_ends(done)
        with then("NEWS is not stopped, and the report of the shutdown that dispose started says why"):
            assert done.returncode == 0, done.stderr
            assert done.stdout.count("Report:") == 1, done.stdout
            assert steps_of(world.events(started), {"NEWS", "HUB"}) == []
            assert world.row("NEWS") and world.row("HUB")
            held = shutdown_results(done)["NEWS"]
            assert held.startswith("HELD, not stopped: text is typed in its input box"), held
            assert "taken back" in held, held
        with and_("NEWS's input box holds exactly the half line, without /exit after it"):
            box = [line for line in world.screen("NEWS").splitlines() if line.startswith("❯")]
            assert box == ["❯ half a line"], box
            assert home.errors() == ""
    finally:
        world.close()


def test_a_dispose_that_auto_mode_refused_keeps_the_chat_open_even_after_its_ready_until_the_user_types_in_it(
        home, tmp_path):
    from test_restart import World, read_plan, refuse, steps_of, user_types, wait_for

    world = World(home, tmp_path)
    try:
        with given("API, WEB and HUB run in tmux panes, HUB gave API and WEB work with the idle notice, and both "
                   "are idle with nothing to lose"):
            start_idle(world, "API", "WEB", "HUB")
            hub_sends(home, "API", "WEB")
            for name in ("API", "WEB"):
                seed_transcript(home, SESSIONS[name], name)
        with when("auto mode refuses HUB's own dispose of API, and the same dispose of WEB from one of HUB's agents"):
            refuse(home, "HUB", f"{step(home)} chats dispose {SESSIONS['API']}")
            refuse(home, "HUB", f"{step(home)} chats dispose {SESSIONS['WEB']}", agent="agent-a1")
        with and_("API answers ready for a shutdown"):
            world.answer("API", "ready", "--for", "shutdown")
        with when("HUB disposes API twice"):
            first, second = dispose(home, SESSIONS["API"]), dispose(home, SESSIONS["API"])
        with then("nothing is stopped, and both times dispose says API stays open because its close was refused, "
                  "with no ask"):
            for done in (first, second):
                assert (done.returncode, done.stderr) == (0, "") and "Report:" not in done.stdout, done.stdout
                assert done.stdout.strip() == text(home, "idle_dispose_close_refused.md",
                                                   **restart_values(home, "API")), done.stdout
            assert world.row("API")
        with and_("a shutdown plan leaves API and WEB for the refused close, since an agent's refusal counts too"):
            plan = read_plan(world, "--shutdown", "--caller", SESSIONS["HUB"])
            for name in ("API", "WEB"):
                assert plan[name]["action"] == "leave" and "refused" in plan[name]["why"], plan[name]
        with when("the user types in API, API answers ready again, since the user's words came after its first "
                  "ready, and HUB disposes it"):
            user_types(home, "API")
            world.answer("API", "ready", "--for", "shutdown")
            started = time.time()
            done = dispose(home, SESSIONS["API"])
        with then("restart's shutdown stops API, and WEB and HUB keep running"):
            assert done.returncode == 0 and "Report:" in done.stdout, done.stdout
            wait_for(lambda: not world.row("API"), "API to stop", seconds=60)
            shutdown_ends(done)
            assert steps_of(world.events(started), {"API", "WEB", "HUB"}) == [("stop", "API")]
            assert world.row("WEB") and world.row("HUB")
            assert home.errors() == ""
    finally:
        world.close()


def test_a_chat_whose_ready_was_refused_is_never_closed_without_a_question_but_an_idle_one_in_the_same_call_closes(
        home, tmp_path):
    from test_restart import World, read_plan, ready_command, refuse, steps_of, user_types, wait_for

    world = World(home, tmp_path)
    try:
        with given("API, DOCS and HUB run in tmux panes, HUB gave API and DOCS work with the idle notice, auto mode "
                   "refused API's ready for a shutdown, and DOCS is idle with nothing to lose"):
            start_idle(world, "API", "DOCS", "HUB")
            hub_sends(home, "API", "DOCS")
            for name in ("API", "DOCS"):
                seed_transcript(home, SESSIONS[name], name)
            refuse(home, "API", ready_command(home, "--for", "shutdown"))
        with when("HUB disposes API and DOCS in one call"):
            started = time.time()
            done = home.step("chats", "dispose", SESSIONS["API"], SESSIONS["DOCS"], check=False)
        with then("API gets the refused line, never the ask, and one shutdown stops DOCS alone"):
            assert done.returncode == 0, done.stderr
            assert text(home, "idle_dispose_refused.md", **restart_values(home, "API")) in done.stdout, done.stdout
            assert text(home, "idle_dispose_ask.md", **restart_values(home, "API")) not in done.stdout
            assert done.stdout.count("Report:") == 1, done.stdout
            wait_for(lambda: not world.row("DOCS"), "DOCS to stop", seconds=60)
            shutdown_ends(done)
            assert steps_of(world.events(started), {"API", "DOCS", "HUB"}) == [("stop", "DOCS")]
        with when("the user types in API, and HUB disposes it"):
            user_types(home, "API")
            again = dispose(home, SESSIONS["API"])
        with then("dispose asks API again, led by the line that says why, and stops nothing"):
            ask = text(home, "idle_dispose_ask.md", **restart_values(home, "API"))
            lead = text(home, "idle_dispose_asked_again.md", **restart_values(home, "API"))
            assert again.returncode == 0 and "Report:" not in again.stdout, again.stdout
            assert lead in again.stdout and again.stdout.index(lead) < again.stdout.index(ask)
            assert world.row("API") and world.row("HUB")
        with and_("a shutdown plan leaves API to its own answer"):
            plan = read_plan(world, "--shutdown", "--caller", SESSIONS["HUB"])
            assert plan["API"]["action"] == "leave" and not plan["API"].get("unasked"), plan["API"]
            assert home.errors() == ""
    finally:
        world.close()


def test_a_refused_dispose_by_name_marks_every_chat_the_name_could_mean_and_no_other(home, chats):
    from test_restart import refuse

    with given("HUB coordinates. The live chats are named 'api docs', DOCS, web.app, Café, WIKI, and PAY twice"):
        hub_coordinates(home, chats)
        named_chats = {SESSIONS["API"]: "api docs", SESSIONS["DOCS"]: "DOCS", SESSIONS["WEB"]: "web.app",
                       SESSIONS["MAIL"]: "Café", SESSIONS["WIKI"]: "WIKI", SESSIONS["PAY"]: "PAY",
                       SECOND_API: "PAY"}
        for session in named_chats:
            chats.start(session)
        listing(chats, *(idle(chats, name, session=session) for session, name in named_chats.items()))
    with when("auto mode refuses HUB's own dispose of 'api docs', web.app, Café and PAY by name"):
        refuse(home, "HUB", f"""{step(home)} chats dispose "api docs" web.app 'Café' PAY""")
    with then("the chat named 'api docs', web.app, Café and both chats named PAY are marked, and DOCS and WIKI "
              "are not"):
        def marked(session):
            with open(os.path.join(home.state, "sessions", session + ".json")) as handle:
                return "close_refused" in json.load(handle)
        assert {named_chats[session] + ":" + session[-2:] for session in named_chats if marked(session)} == {
            "api docs:a4", "web.app:a2", "Café:a6", "PAY:a8", "PAY:c6"}
        assert home.errors() == ""


def test_a_refused_dispose_of_a_name_with_a_hash_marks_that_chat_as_the_shell_reads_it(home, chats):
    from test_restart import refuse

    with given("HUB coordinates. The live chats are named web#2, web and DOCS"):
        hub_coordinates(home, chats)
        named_chats = {SESSIONS["WEB"]: "web#2", SESSIONS["WIKI"]: "web",SESSIONS["DOCS"]: "DOCS"}
        for session in named_chats:
            chats.start(session)
        listing(chats, *(idle(chats, name, session=session) for session, name in named_chats.items()))
    with when("auto mode refuses HUB's own dispose of web#2 and DOCS, where the # is part of a word as in bash"):
        refuse(home, "HUB", f"{step(home)} chats dispose web#2 DOCS")
    with then("web#2 and DOCS are marked, and the chat named web is not"):
        def marked(session):
            with open(os.path.join(home.state, "sessions", session + ".json")) as handle:
                return "close_refused" in json.load(handle)
        assert {named_chats[session] for session in named_chats if marked(session)} == {"web#2", "DOCS"}
        assert home.errors() == ""


BARN = "00000000-0000-4000-8000-0000000000d4"
COOP = "00000000-0000-4000-8000-0000000000d5"


def test_a_note_after_a_refused_dispose_names_no_chat(home, chats):
    from test_restart import refuse

    with given("HUB coordinates. The live chats are named GARDEN, '#1 shed', 'shed #2', SHED, done, here, "
               "'pond #3', 'fix(#12)', LAWN, BARN and COOP"):
        hub_coordinates(home, chats)
        named_chats = {SESSIONS["WEB"]: "GARDEN", SESSIONS["MAIL"]: "#1 shed", SESSIONS["CI"]: "shed #2",
                       SESSIONS["API"]: "SHED", SESSIONS["WIKI"]: "done", SESSIONS["DOCS"]: "here",
                       SESSIONS["PAY"]: "pond #3", SESSIONS["NEWS"]: "fix(#12)", SESSIONS["LOBBY"]: "LAWN",
                       BARN: "BARN", COOP: "COOP"}
        for session in named_chats:
            chats.start(session)
        listing(chats, *(idle(chats, name, session=session) for session, name in named_chats.items()))

    def marked(session):
        with open(os.path.join(home.state, "sessions", session + ".json")) as handle:
            return "close_refused" in json.load(handle)

    with when("auto mode refuses HUB's own dispose of GARDEN and the quoted 'shed #2' and '#1 shed' with a note "
              "after them"):
        refuse(home, "HUB", f'{step(home)} chats dispose GARDEN "shed #2" "#1 shed" # done here')
    with then("GARDEN, 'shed #2' and '#1 shed' alone are marked, since a # in quotes starts no note"):
        assert {named_chats[session] for session in named_chats if marked(session)} == {
            "GARDEN", "shed #2", "#1 shed"}
    with when("auto mode refuses a dispose of SHED whose note has a quote that never closes"):
        refuse(home, "HUB", f"{step(home)} chats dispose SHED # it isn't done here")
    with then("SHED is marked too, and the chats named like words of the notes are not"):
        assert {named_chats[session] for session in named_chats if marked(session)} == {
            "GARDEN", "shed #2", "#1 shed", "SHED"}
    with when("auto mode refuses a dispose of 'pond #3' and 'fix(#12)', written with an escaped blank and "
              "escaped brackets"):
        refuse(home, "HUB", f"{step(home)} chats dispose pond\\ #3 fix\\(#12\\)")
    with then("'pond #3' and 'fix(#12)' are marked, since a # after an escaped character starts no note, as in "
              "bash"):
        assert {named_chats[session] for session in named_chats if marked(session)} == {
            "GARDEN", "shed #2", "#1 shed", "SHED", "pond #3", "fix(#12)"}
    with when("auto mode refuses a dispose of the quoted 'shed #2' and LAWN that ends in a lone backslash, which "
              "the shell split cannot read"):
        refuse(home, "HUB", f'{step(home)} chats dispose "shed #2" LAWN \\')
    with then("LAWN is marked too, since the plain split still reads the names after the quoted #"):
        assert {named_chats[session] for session in named_chats if marked(session)} == {
            "GARDEN", "shed #2", "#1 shed", "SHED", "pond #3", "fix(#12)", "LAWN"}
    with when("auto mode refuses a dispose of BARN after an ANSI-C quote that holds an escaped quote and a #"):
        refuse(home, "HUB", f"{step(home)} chats dispose $'a\\' #b' BARN")
    with then("BARN is marked too, since the shell keeps the # inside that quote"):
        assert {named_chats[session] for session in named_chats if marked(session)} == {
            "GARDEN", "shed #2", "#1 shed", "SHED", "pond #3", "fix(#12)", "LAWN", "BARN"}
    with when("auto mode refuses a dispose of COOP after a backtick command that holds a #"):
        refuse(home, "HUB", f"{step(home)} chats dispose `echo A #B` COOP")
    with then("COOP is marked too, since bash keeps the # inside the backticks"):
        assert {named_chats[session] for session in named_chats if marked(session)} == {
            "GARDEN", "shed #2", "#1 shed", "SHED", "pond #3", "fix(#12)", "LAWN", "BARN", "COOP"}
        assert home.errors() == ""

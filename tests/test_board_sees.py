"""What the user sees when a step is done, kept on a row through the board step.

A chat gives a row `--sees`, a short phrase for what the user gets, and the row keeps it while the chat moves it on
or asks again, until the chat gives a new one or clears it with `none`. Chats are real stand-in processes with
invented names, LOBBY is the coordinator, and at() sets the clock.
"""
import json
import os
import time

import pytest

from chats import Chats
from steps import given, then, when

T = 1_797_500_000  # 17 Dec 2026, 09:33 UTC
HOUR = 3600


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def at(home, moment):
    home.env["HUB_NOW"] = str(moment)
    home.env["HUB_TEST_NOW"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


def start(home, chats, *names):
    home.env["TZ"] = "UTC"
    home.install()
    home.step("on", "coordinator")
    home.step("set", "coordinator.name", "LOBBY")
    home.step("on", "chat_board")
    at(home, T)
    return [chats.start(name, title=name, live=True, commands=True) for name in ("LOBBY", *names)]


def task(home, chat, *args, check=True):
    """`board task` as the chat's own child. Returns what it printed, or (code, errors) without check."""
    code, out, err = chat.run(["env", "TZ=UTC", f"HUB_NOW={home.env['HUB_NOW']}", "python3",
                               os.path.join(home.plugin, "lib", "hub_switch.py"), "board", "task", *args])
    assert not check or code == 0, out + err
    return out if check else (code, err)


def ask(home, chat, name, *labels, extra=()):
    pairs = [part for label in labels for part in ("--option", label, "it goes on")]
    return task(home, chat, "ask", name, "--question", f"May {name} go on?", *pairs, *extra)


def sees(home, chat, name):
    """The row's `sees` as `board task list --json` reads it back, or None when the row has none."""
    rows = json.loads(task(home, chat, "list", "--json"))["tasks"]
    return next(row for row in rows if row["text"] == name).get("sees")


def test_a_row_keeps_what_the_user_sees_until_its_chat_changes_or_clears_it(home, chats):
    with given("GARDEN adds a step with what the user sees, written over two lines"):
        _, garden, shed = start(home, chats, "GARDEN", "SHED")
        task(home, garden, "add", "water plan", "--sees", "the new  water\nplan")
    with then("the row keeps it as one plain line"):
        assert sees(home, garden, "water plan") == "the new water plan"
    with when("GARDEN starts the step, puts it off and runs that again, each time with no --sees"):
        at(home, T + HOUR)
        task(home, garden, "now", "water plan")
        task(home, garden, "later", "water plan")
        task(home, garden, "later", "water plan")
    with then("the row still has it"):
        assert sees(home, garden, "water plan") == "the new water plan"
    with when("GARDEN runs the row's command again with a new --sees"):
        task(home, garden, "now", "water plan", "--sees", "the water plan for the beds")
    with then("the new one wins"):
        assert sees(home, garden, "water plan") == "the water plan for the beds"
    with when("GARDEN clears it with none"):
        task(home, garden, "now", "water plan", "--sees", "none")
    with then("the row has none"):
        assert sees(home, garden, "water plan") is None
    with when("GARDEN gives it one again and ends the step with another --sees"):
        task(home, garden, "add", "water plan", "--sees", "the new water plan")
        task(home, garden, "done", "water plan", "--sees", "something else")
    with then("the end is not refused and the ended row keeps its own text"):
        assert sees(home, garden, "water plan") == "the new water plan"
    with given("SHED asks a new question with what the user sees once it is answered"):
        ask(home, shed, "bed size", "small beds", "big beds", extra=("--sees", "the bed plan"))
    with then("the question has it"):
        assert sees(home, shed, "bed size") == "the bed plan"
    with when("SHED turns two of its steps with a --sees into questions, one with no --sees and one with a new one"):
        task(home, shed, "add", "seed order", "--sees", "the seed order")
        task(home, shed, "add", "shed paint", "--sees", "the paint")
        ask(home, shed, "seed order", "order now", "wait for the sale")
        ask(home, shed, "shed paint", "green", "blue", extra=("--sees", "the shed paint colour"))
    with then("the first question keeps the step's text and the second takes the new one"):
        assert sees(home, shed, "seed order") == "the seed order"
        assert sees(home, shed, "shed paint") == "the shed paint colour"

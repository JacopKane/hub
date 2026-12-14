"""Chat colors: the prompt bar color that the mod sets with /color, one per running chat.

The mod reads the screen model as a child of its chat, so each chat that asks here is a
small process that runs the real step the same way. The session files and the histories,
which Claude Code writes, are made up. The mod's side, which is when /color runs, is in
plugins/hub/mod/tests/hub.test.tsx.
"""
import fcntl
import json
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from chats import Chats
from steps import and_, given, then, when

SWITCH = "chat_colors"
NAMES = {"red", "blue", "green", "yellow", "purple", "orange", "pink", "cyan"}
OWN = "the chat's own session"
PLAIN = {"kind": "interactive", "entrypoint": "cli", "status": "idle"}


def session_id(number):
    return f"00000000-0000-4000-8000-{number:012d}"


class Tabs:
    """The running chats of one machine, with the files Claude Code keeps for them."""

    def __init__(self, home):
        self.home = home
        self.chats = Chats(home)
        self.sleepers = []
        self.count = 0

    def asks(self, **changes):
        """A chat whose mod reads the screen."""
        self.count += 1
        session = session_id(self.count)
        chat = self.chats.start(session, title=f"CHAT {self.count}", live=True, commands=True)
        self.claude_writes(chat.pid, session, **changes)
        return chat

    def wears(self, *rows, **changes):
        """A running chat that asks nothing, with these rows in its history. Returns its process and session."""
        self.count += 1
        process = subprocess.Popen(["sleep", "300"])
        self.sleepers.append(process)
        self.claude_writes(process.pid, session_id(self.count), **changes)
        if rows:
            self.history(session_id(self.count), *rows)
        return process, session_id(self.count)

    def claude_writes(self, pid, session, **changes):
        folder = os.path.join(self.home.root, ".claude", "sessions")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"{pid}.json"), "w") as handle:
            json.dump({"pid": pid, "sessionId": session, **PLAIN, **changes}, handle)

    def history(self, session, *rows, mode="a"):
        """Add lines to a chat's history. A color stands for the row that /color saves."""
        path = os.path.join(self.home.root, ".claude", "projects", "demo", session + ".jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, mode) as handle:
            for row in rows:
                handle.write((json.dumps(color_row(row, session)) if isinstance(row, str) else json.dumps(row)) + "\n")
        return path

    def read(self, chat):
        step = os.path.join(self.home.plugin, "lib", "hub_switch.py")
        code, out, err = chat.run([sys.executable, "-I", step, "screen", "--json", "--band"])
        assert code == 0, out + err
        return json.loads(out)["chat_color"]

    def color(self, chat):
        found = self.read(chat)
        assert found is None or found["session"] == chat.session
        return found and found["color"]

    def record(self):
        return os.path.join(self.home.state, "chat-colors.json")

    def lock(self):
        return os.path.join(self.home.state, "chat-colors.lock")

    def close(self):
        for process in self.sleepers:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)
        self.chats.close()


def color_row(color, session):
    return {"type": "agent-color", "agentColor": color, "sessionId": session}


def message(text, session=session_id(1)):
    return {"type": "user", "sessionId": session, "message": {"role": "user", "content": text}}


@pytest.fixture
def tabs(home):
    home.install()
    tabs = Tabs(home)
    yield tabs
    tabs.close()


def test_running_chats_all_get_their_own_color(tabs):
    with given("hub on its defaults, and three new chats"):
        first, second, third = tabs.asks(), tabs.asks(), tabs.asks()
    with when("each mod reads the screen"):
        colors = [tabs.color(chat) for chat in (first, second, third)]
    with then("each chat gets one of Claude Code's colors, and all differ"):
        assert set(colors) <= NAMES and len(set(colors)) == 3, colors
    with and_("a chat that can not send yet, because its user types, is offered the same color again"):
        assert [tabs.color(chat) for chat in (first, second, third)] == colors
    with when("Claude Code has saved the first chat's color"):
        tabs.history(first.session, message("hello"), colors[0])
    with then("the first chat gets nothing more, and the others keep theirs"):
        assert [tabs.color(chat) for chat in (first, second, third)] == [None, *colors[1:]]
    with when("the second chat ends before it got its color"):
        second.end()
        new = tabs.asks()
    with then("a new chat gets a color that nobody had yet, so the second one could come back with its own"):
        fourth = tabs.color(new)
        assert fourth in NAMES - set(colors)
    with and_("the record names no folder"):
        with open(tabs.record()) as handle:
            assert "demo" not in handle.read()
    with when("a chat clears its conversation, so the same tab has a new session"):
        tabs.claude_writes(first.pid, session_id(90))
    with then("the tab keeps its color, also when another chat asks before it"):
        assert tabs.color(tabs.asks()) in NAMES - {*colors, fourth}
        assert tabs.read(first) == {"session": session_id(90), "color": colors[0]}


def test_two_chats_that_ask_at_the_same_moment_differ(tabs):
    with given("two new chats, and a lock that another process holds"):
        chats = [tabs.asks(), tabs.asks()]
        colors = {}
        os.makedirs(os.path.dirname(tabs.lock()), exist_ok=True)
        readers = [threading.Thread(target=lambda chat=chat: colors.update({chat.session: tabs.color(chat)}))
                   for chat in chats]
        holder = open(tabs.lock(), "a")
        fcntl.flock(holder, fcntl.LOCK_EX)
    with when("both ask while it is held, and then it goes"):
        for reader in readers:
            reader.start()
        time.sleep(0.5)
        holder.close()
        for reader in readers:
            reader.join(timeout=30)
        colors = {chat.session: colors.get(chat.session) or tabs.color(chat) for chat in chats}
    with then("they differ"):
        assert set(colors.values()) <= NAMES and len(set(colors.values())) == 2, colors
    with when("a process stops with the lock in its hand"):
        stuck = subprocess.Popen([sys.executable, "-c", "import fcntl, sys, time\n"
                                  "handle = open(sys.argv[1], 'a')\nfcntl.flock(handle, fcntl.LOCK_EX)\n"
                                  "print('held', flush=True)\ntime.sleep(300)", tabs.lock()],
                                 stdout=subprocess.PIPE, text=True)
        tabs.sleepers.append(stuck)
        assert stuck.stdout.readline().strip() == "held"
        third = tabs.asks()
        started = time.monotonic()
        waited = tabs.color(third)
    with then("the screen still answers in time, and the chat gets no color that two could hold"):
        assert waited is None and time.monotonic() - started < 5  # SCREEN_TIMEOUT in the mod
    with when("that process is killed"):
        os.kill(stuck.pid, signal.SIGKILL)
        stuck.wait(timeout=10)
    with then("the lock is free, and the chat gets a color of its own"):
        assert tabs.color(third) in NAMES - set(colors.values())


def test_a_color_the_user_chose_stays(tabs):
    chosen = {
        "the user picked red": ["red"],
        "the user reset the color": ["blue", "default"],
        "the row lies 5 MB back": ["red", message("x" * 5_000_000)],
        "Claude Code knows a color that hub does not": ["teal"],
    }
    for reason, rows in chosen.items():
        with given(f"a chat where {reason}"):
            chat = tabs.asks()
            tabs.history(chat.session, *rows)
        with then("hub gives it nothing, now or later"):
            assert [tabs.color(chat), tabs.color(chat)] == [None, None], reason
        chat.end()
    with given("a running chat that wears blue from an earlier run, and one that also wears blue"):
        tabs.wears("blue")
        resumed = tabs.asks()
        tabs.history(resumed.session, "blue")
    with then("the second one keeps its blue"):
        assert tabs.color(resumed) is None
    not_its_own = {
        "a fork carries another chat's row": [color_row("red", session_id(77))],
        "a message quotes a row": [message(json.dumps(color_row("red", OWN)))],
        "a tool's answer holds a row": [{**message("done"), "toolUseResult": color_row("red", OWN)}],
    }
    for reason, rows in not_its_own.items():
        with when(reason):
            chat = tabs.asks()
            tabs.history(chat.session, *json.loads(json.dumps(rows).replace(OWN, chat.session)))
        with then("it is no color of this chat, so hub gives it one"):
            assert tabs.color(chat) in NAMES - {"blue"}, reason
        chat.end()
    with when("the user picks a color after hub offered one, and later the color that hub had offered"):
        chat = tabs.asks()
        offered = tabs.color(chat)
        tabs.history(chat.session, "pink")
        after = tabs.color(chat)
        tabs.history(chat.session, offered)
        other = tabs.asks()
    with then("hub takes its offer back, and the next chat sees the newest pick as taken"):
        assert offered in NAMES and after is None
        assert tabs.color(other) in NAMES - {"blue", offered}


def test_the_ninth_chat_shares_the_color_that_the_fewest_wear(tabs):
    with given("eight running chats with the eight colors, where a ninth also wears every color but orange"):
        wearers = {color: tabs.wears(color)[0] for color in sorted(NAMES)}
        for color in sorted(NAMES - {"orange"}):
            tabs.wears(color)
    with then("the next chat gets orange"):
        assert tabs.color(tabs.asks()) == "orange"
    with when("a chat with green ends, and only running chats count"):
        wearers["green"].kill()
        wearers["green"].wait(timeout=10)
    with then("the next chat gets green, which one chat wears now"):
        assert tabs.color(tabs.asks()) == "green"


def test_a_closed_chat_comes_back_to_a_color_that_is_still_its_own(tabs):
    with given("a chat that got a color, saved it and closed"):
        first = tabs.asks()
        color = tabs.color(first)
        tabs.history(first.session, color)
        first.end()
    with when("seven more chats start, one after the other, and each closes"):
        later = []
        for _ in range(7):
            chat = tabs.asks()
            later.append(tabs.color(chat))
            chat.end()
    with then("none of them took its color, and all differ"):
        assert len({color, *later}) == 8, (color, later)
    with when("the first chat is resumed"):
        back = tabs.wears()[0]
        tabs.claude_writes(back.pid, first.session)
    with then("the next chat does not match it"):
        assert tabs.color(tabs.asks()) in NAMES - {color}


def test_a_resumed_chat_gives_up_a_color_of_hubs_that_another_chat_wears_now(tabs):
    def closed_with(*rows):
        """A chat that hub gave a color, with these rows after it, closed. Returns its session and color."""
        chat = tabs.asks()
        color = tabs.color(chat)
        tabs.history(chat.session, message("hello"), color, *rows)
        chat.end()
        return chat.session, color

    def resumed(session):
        chat = tabs.asks()
        tabs.claude_writes(chat.pid, session)
        return chat

    with given("three chats that hub gave a color and that closed, where the user then picked red in the second one"):
        hubs, hubs_color = closed_with()
        users, _ = closed_with("red")
        alone, alone_color = closed_with()
    with and_("running chats that now wear the first two colors"):
        tabs.wears(hubs_color)
        tabs.wears("red")
        assert tabs.color(tabs.asks()) in NAMES - {hubs_color, "red"}  # a claim, so the record drops the closed chats
    with when("all three are resumed"):
        back = resumed(hubs)
        offer = tabs.read(back)
    with then("the first one gets a color that no running chat wears, and is offered the same one until it has it"):
        assert offer["session"] == hubs and offer["color"] in NAMES - {hubs_color, "red"}
        assert tabs.read(back) == offer
    with and_("the user's red stays, and so does a color that nobody else wears"):
        assert tabs.read(resumed(users)) is None
        assert alone_color != hubs_color and tabs.read(resumed(alone)) is None
    with when("Claude Code has saved the new color, and the chat is closed and resumed once more"):
        tabs.history(hubs, offer["color"])
        assert tabs.read(back) is None
        back.end()
        again = resumed(hubs)
    with then("it keeps that one"):
        assert [tabs.read(again), tabs.read(again)] == [None, None]
    with when("the user picks another color, and a chat with that color starts before the next resume"):
        tabs.history(hubs, "default", "pink")
        again.end()
        tabs.wears("pink")
        assert tabs.color(tabs.asks()) in NAMES
    with then("the user's pick stays"):
        assert tabs.read(resumed(hubs)) is None


def test_a_color_the_user_puts_back_after_hub_changed_it_stays(tabs):
    with given("a chat that hub gave a color and that closed, and a running chat that wears that color now"):
        chat = tabs.asks()
        color = tabs.color(chat)
        tabs.history(chat.session, message("hello"), color)
        chat.end()
        tabs.wears(color)
    with when("it is resumed, and hub's /color changes its color"):
        back = tabs.asks()
        tabs.claude_writes(back.pid, chat.session)
        offer = tabs.read(back)
        assert offer["session"] == chat.session and offer["color"] in NAMES - {color}
        tabs.history(chat.session, offer["color"])
        assert tabs.read(back) is None  # the mod reads the screen right after its own /color
    with and_("the user changes it back with no turn in between, and the chat is closed and resumed"):
        tabs.history(chat.session, color)
        back.end()
        again = tabs.asks()
        tabs.claude_writes(again.pid, chat.session)
    with then("hub offers nothing, although the two chats match"):
        assert [tabs.read(again), tabs.read(again)] == [None, None]


def test_a_tab_that_changes_its_conversation_keeps_its_color_and_frees_it_later(tabs):
    with given("a tab that hub gave a color, and seven more running chats with the other colors"):
        tab = tabs.asks()
        color = tabs.color(tab)
        tabs.history(tab.session, message("hello"), color)
        assert tabs.read(tab) is None
        others = sorted(NAMES - {color})
        for other in others:
            tabs.wears(other)
    with when("the tab clears its conversation, then branches it, and each new one saves the color it gets"):
        for number in (90, 91):
            tabs.claude_writes(tab.pid, session_id(number))
            assert tabs.read(tab) == {"session": session_id(number), "color": color}
            tabs.history(session_id(number), color)
            assert tabs.read(tab) is None
    with and_("clears it again, and the user picks a color there that another chat sees first"):
        tabs.claude_writes(tab.pid, session_id(92))
        tabs.history(session_id(92), others[0])
        neighbor = tabs.asks()
        tabs.color(neighbor)
        neighbor.end()
        assert tabs.read(tab) is None
    with then("the color the tab had before is free for the next chat"):
        assert tabs.color(tabs.asks()) == color


def test_files_that_fail_midway_never_bring_a_second_color(tabs):
    def slow_look(chat):
        code, out, err = chat.run([sys.executable, "-I", "-c", (
            "import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom hub import chat_colors\n"
            "chat_colors.LOOK_SECONDS = 0\nprint(json.dumps(chat_colors.own()))"),
            os.path.join(tabs.home.plugin, "lib")])
        assert code == 0, out + err
        return json.loads(out)

    with given("a chat whose user picked red long ago, where hub has read half of its history"):
        half_read = tabs.asks()
        path = tabs.history(half_read.session, "red", message("x" * 3_000_000))
        assert slow_look(half_read) is None
    with when("the history can not be read for a while, and another chat asks meanwhile"):
        os.chmod(path, 0)
        try:
            unseen = [slow_look(half_read), slow_look(half_read)]
            neighbor = tabs.asks()
            neighbors_color = tabs.color(neighbor)
            unseen.append(slow_look(half_read))
        finally:
            os.chmod(path, 0o600)
    with then("it gets no color, then or after, and the other chat still gets one"):
        assert unseen + [slow_look(half_read) for _ in range(10)] == [None] * 13
        assert neighbors_color in NAMES
    with when("the record can not be written, as a folder stands in its place"):
        os.unlink(tabs.record())
        os.makedirs(os.path.join(tabs.record(), "in the way"))
        new = tabs.asks()
        unsaved = [tabs.color(new), tabs.color(new), tabs.color(neighbor)]
    with then("no color goes out, since hub could not tell the next chat about it"):
        assert unsaved == [None] * 3
    with when("the record works again, the chat gets its color, and the record fails right after that"):
        os.rmdir(os.path.join(tabs.record(), "in the way"))
        os.rmdir(tabs.record())
        color = tabs.color(new)
        os.unlink(tabs.record())
        os.makedirs(os.path.join(tabs.record(), "in the way"))
        tabs.history(new.session, color)
    with then("the color never goes out again"):
        assert color in NAMES and [tabs.color(new), tabs.color(new)] == [None, None]


def test_a_look_that_runs_out_of_time_goes_on_at_the_next_one(tabs):
    def slow_look(chat):
        code, out, err = chat.run([sys.executable, "-I", "-c", (
            "import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom hub import chat_colors\n"
            "chat_colors.LOOK_SECONDS = 0\nprint(json.dumps(chat_colors.own()))"),
            os.path.join(tabs.home.plugin, "lib")])
        assert code == 0, out + err
        return json.loads(out)

    def read_from(chat):
        with open(tabs.record()) as handle:
            return next(iter(json.load(handle)["chats"][chat.session]["files"].values()))["from"]

    with given("two running chats with a color far back, and two that ask, where every look has no time at all"):
        for color in ("blue", "green"):
            tabs.wears(color, message("x" * 3_000_000))
        red, plain = tabs.asks(), tabs.asks()
        tabs.history(red.session, "red", message("x" * 5_000_000))
        tabs.history(plain.session, message("x" * 5_000_000))
    with when("each looks once"):
        assert slow_look(red) is None and slow_look(plain) is None
        before = read_from(plain)
        assert slow_look(plain) is None
    with then("no color goes out, and each look gets further"):
        assert 0 < read_from(plain) < before
    with when("they look again and again"):
        reds, plains = ([slow_look(chat) for _ in range(20)] for chat in (red, plain))
    with then("the red chat never gets a color, and the plain one gets one that no other chat wears"):
        assert set(map(str, reds)) == {"None"}
        assert plains[0] is None and plains[-1]["color"] in NAMES - {"red", "blue", "green"}
    with when("the plain chat's history grows by more than one look reads, and the user's pick is in the older part"):
        tabs.history(plain.session, "pink", message("x" * 3_000_000))
        grown = [slow_look(plain) for _ in range(10)]
    with then("hub offers nothing while it has not read that part, nor after"):
        assert grown == [None] * 10
        with open(tabs.record()) as handle:
            assert next(iter(json.load(handle)["chats"][plain.session]["files"].values()))["color"] == "pink"


def test_chats_without_a_prompt_box_get_nothing_and_the_switch_stops_it(tabs):
    with given("a chat that gets a color"):
        chat = tabs.asks()
        color = tabs.color(chat)
        assert color in NAMES
    unfit = {"runs in the background": {"kind": "bg"}, "runs in an editor": {"entrypoint": "claude-vscode"},
             "answers one prompt and ends": {"entrypoint": "sdk-cli"}, "has a dialog open": {"status": "waiting"}}
    for reason, changes in unfit.items():
        with when(f"the chat {reason}"):
            tabs.claude_writes(chat.pid, chat.session, **changes)
        with then("it gets nothing"):
            assert tabs.color(chat) is None, reason
    tabs.claude_writes(chat.pid, chat.session)
    with when("the user turns chat colors off, and then on"):
        tabs.home.step("off", SWITCH)
        off = tabs.color(chat)
        tabs.home.step("on", SWITCH)
    with then("no color goes out while it is off, and the same one is back after"):
        assert (off, tabs.color(chat)) == (None, color)


def test_a_damaged_record_is_written_again(tabs):
    with given("a chat with a saved color, and one that asks"):
        tabs.wears("blue")
        chat = tabs.asks()
        assert tabs.color(chat) in NAMES - {"blue"}
    damaged = {"empty": "", "cut off": '{"chats": {"0000', "a list": "[1]", "nested too deep": "[" * 60_000,
               "of another shape": json.dumps({"chats": {chat.session: {"files": 7}, "x": None},
                                               "given": [7, ["x"], [chat.session, ["/clear"]]]}),
               "with a color that is none": json.dumps(
                   {"chats": {chat.session: {"files": {}, "claim": "/clear", "pid": chat.pid}}})}
    for reason, text in damaged.items():
        with when(f"the record is {reason}"):
            with open(tabs.record(), "w") as handle:
                handle.write(text)
        with then("the chat gets a free color, and the record is whole again"):
            assert tabs.color(chat) in NAMES - {"blue"}, reason
            with open(tabs.record()) as handle:
                assert chat.session in json.load(handle)["chats"]
    with when("hub can not read the chat's own history"):
        path = tabs.history(chat.session, "red")
        os.chmod(path, 0)
        try:
            unseen = tabs.color(chat)
        finally:
            os.chmod(path, 0o600)
    with then("it gives no color, because the user may have picked one"):
        assert unseen is None


def test_a_long_history_is_read_in_parts_and_nothing_goes_out_before_its_end(tabs):
    with given("two chats with a history longer than one look reads, one with a color in its first line"):
        red, plain = tabs.asks(), tabs.asks()
        tabs.history(red.session, "red")
        for chat in (red, plain):
            path = tabs.history(chat.session, message("hello"))
            with open(path, "a") as handle:
                handle.truncate(os.path.getsize(path) + 600 * 1024 * 1024)  # a hole, which takes no disk
            tabs.history(chat.session, message("more"))
    with when("each mod looks until hub is done, which takes more looks on a slow disk"):
        looks = {chat.session: [tabs.color(chat)] for chat in (red, plain)}
        while looks[plain.session][-1] is None and len(looks[plain.session]) < 100:
            for chat in (red, plain):
                looks[chat.session].append(tabs.color(chat))
    with then("the first look gives neither a color, since a row may lie further back"):
        assert looks[red.session][0] is None and looks[plain.session][0] is None
    with and_("the chat with a color never gets one, and the plain one does at the end"):
        assert set(looks[red.session]) == {None} and looks[plain.session][-1] in NAMES - {"red"}

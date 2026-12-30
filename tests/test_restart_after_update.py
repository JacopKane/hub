"""Scenario 6, a hub update: the topic chats load the new hub by themselves, or each is told once how to load it.

Chats run in private tmux servers with tests/fakes/claude_restart.py as `claude`, as in test_restart.py. hub 1.4.0
runs in every chat. A step installs a newer copy beside it in the plugin cache and names it in
installed_plugins.json, as Claude Code does, and an orphaned 1.9.0 folder sits in the cache too. HUB's due work
check runs as the mod runs it.
"""
import fcntl
import glob
import json
import os
import shlex
import shutil
import subprocess
import sys
import time

import pytest

from chats import SESSIONS
from steps import and_, given, then, when
from test_alarm_widget import block
from test_due_work import press
from test_due_work import sent as sent_report
from test_due_work_texts import RESTART, due_restart, fill
from test_release_watch import native_file
from conftest import load_fixture
from test_restart import (FAKES, World, change_answer, change_record, clock_in, load_restart, prompt_input, read_plan,
                          ready_command, refuse, restart_lines, touched, user_types, wait_for, write_answer)
from test_when_to_ask import START, clock_at
from tmux_servers import alive

# The chats of this scenario, added to SESSIONS for each test only. A twin has its own session and the name of the
# chat it shares a name with.
NEW_SESSIONS = {"GARDEN": "00000000-0000-4000-8000-0000000000c1", "SHED": "00000000-0000-4000-8000-0000000000c2",
                "PORCH": "00000000-0000-4000-8000-0000000000c3", "O'NEIL": "00000000-0000-4000-8000-0000000000c4",
                "GARDEN twin": "00000000-0000-4000-8000-0000000000c5",
                "O'NEIL twin": "00000000-0000-4000-8000-0000000000c6"}
NAMES = {"GARDEN twin": "GARDEN", "O'NEIL twin": "O'NEIL"}
BY_HAND = "is installed, and this chat still runs"
TYPING = ("stop", "sent", "ctrl-c", "interrupted")
DAY = 24 * 60  # minutes
CASE = due_restart()  # the (why, fix) pair of each by-hand case
COMMAND = "/reload-plugins"
OLD_RELOAD = ["❯ /reload-plugins", "  ⎿  Reloaded: 3 plugins · 2 skills · 9 agents · 20 hooks"]


def read_json(path):
    with open(path) as handle:
        return json.load(handle)


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        json.dump(data, handle)


def set_version(plugin, version):
    manifest = os.path.join(plugin, ".claude-plugin", "plugin.json")
    write_json(manifest, {**read_json(manifest), "version": version})


def by_hand_lines(case, new, hook_ran="hub 1.4.0"):
    """The restart_by_hand.md line for a case, for a chat that ran hub 1.4.0 or has no recorded version."""
    why, fix = case
    return {fill(RESTART, "restart_by_hand.md", new=f"hub {new}", old=old, why=why.format(old=hook_ran), fix=fix)
            for old in ("hub 1.4.0", "an older hub")}


def one_line_of(texts, case, new):
    expected = by_hand_lines(case, new)
    return len(texts) == 1 and any(line in texts[0] for line in expected)


class Scene(World):
    """World, with HUB as the coordinator, hub 1.4.0 in every chat, and newer copies that a step installs."""

    def __init__(self, home, tmp_path):
        super().__init__(home, tmp_path)
        self.cache = os.path.join(home.root, "plugin-copy")
        self.taken = {}  # the notices that a prompt of the test took from each chat, by key
        set_version(home.plugin, "1.4.0")
        home.step("apply")
        home.step("on", "coordinator")
        home.step("set", "coordinator.name", "HUB")
        home.step("on", "chat_board")
        self.start("HUB")

    # chats

    def start(self, key, where="tmux", cwd=None, launcher=""):
        """Start the chat under its own session and the name NAMES gives it. Words are quoted, for O'NEIL. With
        launcher "exec" the chat takes the place of its shell, so no shell is left in its tab once it exits."""
        session, name = SESSIONS[key], NAMES.get(key, key)
        if where == "background":
            self.home.run(["claude", "--bg", "--session-id", session, "-n", name], cwd=cwd)
        else:
            self.open_pane(key, where)
            words = ["claude", "--session-id", session, "-n", name, "--model", "opus", "--effort", "high"]
            command = " ".join(filter(None, (launcher, shlex.join(words))))
            self.type(key, f"cd {shlex.quote(cwd or self.home.work)} && {command}")
        wait_for(lambda: self.row(key) and (where == "background" or self.record(key)), f"{key} to run")
        return session

    def set(self, key, value, suffix=""):
        self.status(NAMES.get(key, key), value, suffix)

    def unset(self, key, suffix):
        os.unlink(os.path.join(self.chats, "status", NAMES.get(key, key) + suffix))

    def record_file(self, key):
        path = os.path.join(self.home.state, "sessions", SESSIONS[key] + ".json")
        return read_json(path) if os.path.exists(path) else {}

    def reload_of(self, key):
        return self.record_file(key).get("reload")

    def reloads(self, key):
        return [line for line in self.events() if line["event"] == "reload" and line.get("session") == SESSIONS[key]]

    def typed_into(self, key):
        """Every key press that stops, sends to or interrupts the chat."""
        return [line["event"] for line in self.events() if line["event"] in TYPING and (
            line.get("session") == SESSIONS[key] or line["event"] == "sent" and line.get("name") == NAMES.get(key, key))]

    def keys_into(self, key, since=0):
        """Every key the chat read since then, in order, with a backspace as \\x7f."""
        return "".join(line["text"] for line in self.events(since)
                       if line["event"] == "keys" and line.get("session") == SESSIONS[key])

    def outcome(self, key):
        """The last reload outcome in the chat's record, as (version, outcome, why, until_prompt)."""
        found = self.reload_of(key) or {}
        return found.get("version"), found.get("outcome"), found.get("why"), found.get("until_prompt")

    def box_text(self, key):
        """What the chat's input box shows, with the rows that a narrow terminal wraps it into joined again."""
        lines = self.screen(key).splitlines()
        starts = [index for index, line in enumerate(lines) if line.startswith("❯")]
        if not starts:
            return None
        rows = [lines[starts[-1]][1:]]
        for line in lines[starts[-1] + 1:]:
            if line.startswith("─"):
                break
            rows.append(line)
        return "".join(rows).strip()

    def narrow(self, key, columns):
        server, pane, _tty = self.panes[key]
        self.tmux(server, "resize-window", "-t", pane, "-x", str(columns))
        wait_for(lambda: self.tmux(server, "display-message", "-p", "-t", pane, "#{pane_width}") == str(columns),
                 f"{key}'s terminal to be {columns} columns wide")

    def forget(self, key, field=None):
        """Drop one field of the chat's record, or the whole record, as for a chat that started before hub ran."""
        path = os.path.join(self.home.state, "sessions", SESSIONS[key] + ".json")
        if field is None:
            os.unlink(path)
            return
        write_json(path, {name: value for name, value in read_json(path).items() if name != field})

    # hub copies

    def install(self, version):
        """A newer hub in the cache, named in installed_plugins.json. The orphaned 1.9.0 is only in the cache."""
        copy = os.path.join(self.cache, version)
        if not os.path.isdir(copy):
            shutil.copytree(self.home.plugin, copy, symlinks=True)
            set_version(copy, version)
        orphan = os.path.join(self.cache, "1.9.0")
        if not os.path.isdir(orphan):
            write_json(os.path.join(orphan, ".claude-plugin", "plugin.json"),
                       {**read_json(os.path.join(self.home.plugin, ".claude-plugin", "plugin.json")), "version": "1.9.0"})
            with open(os.path.join(orphan, ".orphaned_at"), "w") as handle:
                handle.write(str(int(time.time() * 1000)))
        now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        write_json(os.path.join(self.home.root, ".claude", "plugins", "installed_plugins.json"), {
            "version": 2, "plugins": {"hub@hub": [{"scope": "user", "installPath": copy, "version": version,
                                                    "installedAt": now, "lastUpdated": now}]}})
        return copy

    def checkout(self):
        """A copy of hub outside the cache, as a developer runs HUB from a checkout."""
        folder = os.path.join(self.home.root, "checkout", "hub")
        if not os.path.isdir(folder):
            shutil.copytree(self.home.plugin, folder, symlinks=True)
        return folder

    # hooks and notices

    def notices(self, key):
        path = os.path.join(self.home.state, "chat_notices", SESSIONS[key] + ".jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as handle:
            return [json.loads(line)["text"] for line in handle if line.strip()]

    def keep_notices(self, key):
        """Keep what waits for the chat, since its next prompt takes it."""
        self.taken[key] = [*self.taken.get(key, []), *self.notices(key)]

    def by_hand(self, key):
        """Every by-hand line the chat got or still has waiting."""
        return [text for text in [*self.taken.get(key, []), *self.notices(key)] if BY_HAND in text]

    def hook_from(self, copy, key, words="Go on with the beds, please."):
        """The chat's next prompt hook, run by the copy of hub the chat runs now."""
        self.keep_notices(key)
        script = os.path.join(copy, "lib", "hub", "dispatch.py")
        self.home.run([sys.executable, "-I", script, "UserPromptSubmit"], cwd=self.home.work,
                      stdin=json.dumps(prompt_input(self.home, key, prompt=words)))

    def prompt(self, key, words="Also fix the second page, please."):
        self.keep_notices(key)
        return user_types(self.home, key, words)

    def late_row(self, key, pid):
        """A row for the chat that the listing gives from its second call on, as for a chat that starts while the
        check runs. The count of calls and hub's cached listing start fresh, so the check's first read is call 1."""
        folder = os.path.join(self.chats, "late-rows")
        write_json(os.path.join(folder, SESSIONS[key] + ".json"), {
            "cwd": self.home.work, "kind": "interactive", "startedAt": int(time.time() * 1000), "pid": pid,
            "status": "idle", "sessionId": SESSIONS[key], "name": NAMES.get(key, key)})
        with open(os.path.join(folder, "after"), "w") as handle:
            handle.write("2")
        for path in (os.path.join(self.chats, "listing-calls"),
                     os.path.join(self.home.state, "sessions", "listing.json")):
            if os.path.exists(path):
                os.unlink(path)

    def drop_late_row(self, key):
        path = os.path.join(self.chats, "late-rows", SESSIONS[key] + ".json")
        if os.path.exists(path):
            os.unlink(path)

    def take_turn(self, key):
        """The turn a prompt starts: the chat works, goes idle and runs its Stop hook."""
        since = time.time()
        self.set(key, "busy")
        wait_for(lambda: self.row(key)["status"] == "busy", f"{key} to be busy")
        self.set(key, "idle")
        wait_for(lambda: [line for line in self.events(since) if line["event"] == "turn-end"
                          and line.get("session") == SESSIONS[key]], f"{key}'s turn to end")

    # the check

    def check(self, minute, plugin=None, wait=True):
        """HUB's due work check at this minute, as the mod runs it, then the wait for the reload or restart it starts.
        Without wait, a step can end a chat's turn before the run ends."""
        clock_at(self.home, minute)
        kept, self.home.plugin = self.home.plugin, plugin or self.home.plugin
        try:
            found = self.home.step_from_mod("check", "--session", SESSIONS["HUB"], "--json", "--busy")
        finally:
            self.home.plugin = kept
        if wait:
            self.settle()
        return found

    def first_reload_result(self, seconds=60):
        """The result.json of the first reload run, looked for every 10 ms, so the test acts the moment it appears."""
        pattern = os.path.join(self.home.state, "restart", "reload", "*", "result.json")
        deadline = time.time() + seconds
        while time.time() < deadline:
            found = glob.glob(pattern)
            if found:
                return found[0]
            time.sleep(0.01)
        raise AssertionError(f"waited {seconds} s for a reload run's result.json")

    def answer_file(self, key):
        return os.path.join(self.home.state, "restart", "answers", SESSIONS[key] + ".json")

    def reload_runs(self, verb="reload"):
        listed = subprocess.run(["ps", "-axww", "-o", "pid=,command="], capture_output=True, text=True).stdout
        roots = (self.home.root, os.path.realpath(self.home.root))
        return [line for line in listed.splitlines()
                if f"restart.py {verb}" in line and any(root in line for root in roots)]

    def settle(self):
        time.sleep(0.3)
        wait_for(lambda: not self.reload_runs() and not self.reload_runs("run") and not self.unfinished_runs(),
                 "the reload or restart run to end", 60)

    def unfinished_runs(self):
        """The run folders with no result.json yet. A run is missing from ps for a moment while it forks into its own
        session, but its folder is there from before that fork until result.json is written last."""
        stamp = "[0-9]" * 8 + "-" + "[0-9]" * 6 + "-*"
        folders = [*glob.glob(os.path.join(self.home.state, "restart", stamp)),
                   *glob.glob(os.path.join(self.home.state, "restart", "reload", stamp))]
        return [folder for folder in folders if not os.path.exists(os.path.join(folder, "result.json"))]

    def due_folders(self):
        """The folders of the restart runs the check started."""
        return sorted(glob.glob(os.path.join(self.home.state, "restart", "*-due")))

    def restart_script(self, *words, plugin=None):
        script = os.path.join(plugin or self.home.plugin, "parts", "restart", "restart.py")
        return self.home.run([sys.executable, "-I", script, *words], check=False)

    def alarms_for(self, key):
        line = fill(RESTART, "due_restart_result.md", name=NAMES.get(key, key))
        return [row for row in block(self.home)["rows"] if line in row["text"]]


@pytest.fixture
def scene(home, tmp_path, monkeypatch):
    for key, session in NEW_SESSIONS.items():
        monkeypatch.setitem(SESSIONS, key, session)
    made = Scene(home, tmp_path)
    yield made
    made.close()


@pytest.mark.parametrize("lands_right_after, own_work, done_line", [
    (False, "1 shell", ""),
    (True, "1 shell", ""),
    (False, "2 background agents", "✻ Waiting for background work to finish"),
], ids=["one version", "a newer version minutes later", "a turn that ended waiting for its agents"])
def test_a_chat_with_its_own_work_running_reloads_the_installed_hub_once_without_a_restart(scene, lands_right_after,
                                                                                         own_work, done_line):
    with given(f"GARDEN is idle with an empty box, while work it started still runs ({own_work})"
               + (f", and the line above its box says \"{done_line}\"" if done_line else "")):
        scene.start("GARDEN")
        if done_line:
            scene.set("GARDEN", done_line, ".done-line")
        scene.set("GARDEN", own_work, ".own-work")
        wait_for(lambda: "← 2 agents" in scene.screen("GARDEN") and scene.row("GARDEN")["status"] == "busy"
                 and (done_line or "still running") in scene.screen("GARDEN"), "GARDEN's own work to show")
        pid = scene.row("GARDEN")["pid"]
    with when("hub 1.5.0 is installed, with an orphaned 1.9.0 beside it in the cache, and HUB's check runs"):
        installed = scene.install("1.5.0")
        scene.check(5)
    with then("GARDEN gets /reload-plugins and Return, and nothing that stops, sends to or interrupts it"):
        assert [line["ok"] for line in scene.reloads("GARDEN")] == [True]
        assert scene.typed_into("GARDEN") == []
        assert scene.row("GARDEN")["pid"] == pid
        assert "Reloaded:" in scene.screen("GARDEN")
    with and_("GARDEN's record says it reloaded the installed 1.5.0, never the newest folder in the cache"):
        assert (scene.reload_of("GARDEN")["version"], scene.reload_of("GARDEN")["outcome"]) == ("1.5.0", "RELOADED")
    with when("the check runs again before GARDEN's next hook, which marks its start record done"):
        scene.check(10)
    with then("no second reload starts"):
        assert len(scene.reloads("GARDEN")) == 1
    if lands_right_after:
        with when("hub 1.6.0 lands minutes after the reload, and the check runs"):
            installed = scene.install("1.6.0")
            scene.check(15)
        with then("GARDEN reloads again for 1.6.0 at once, with no wait of a day"):
            assert [line["ok"] for line in scene.reloads("GARDEN")] == [True, True]
            assert scene.reload_of("GARDEN")["version"] == "1.6.0"
            assert scene.typed_into("GARDEN") == []
    else:
        with when("the check runs once more before GARDEN's next hook"):
            scene.check(15)
        with then("still no second reload starts"):
            assert len(scene.reloads("GARDEN")) == 1
    version = os.path.basename(installed)
    reloaded = len(scene.reloads("GARDEN"))
    with when(f"GARDEN's next hook runs from the {version} copy"):
        scene.hook_from(installed, "GARDEN")
    with then(f"its record names {version}"):
        assert scene.record_file("GARDEN").get("hub_version") == version
    with when("the check runs twice more"):
        scene.check(20)
        scene.check(25)
    with then("GARDEN is not reloaded again and gets no by-hand line"):
        assert len(scene.reloads("GARDEN")) == reloaded
        assert scene.by_hand("GARDEN") == []
    with when("hub 1.7.0 is installed while HUB runs from a checkout outside the cache, and its check runs"):
        scene.install("1.7.0")
        scene.check(30, plugin=scene.checkout())
    with then("that check finds no installed version for its copy, so nothing is reloaded"):
        assert len(scene.reloads("GARDEN")) == reloaded
    with and_("HUB itself was never reloaded or typed into"):
        assert scene.reloads("HUB") == [] and scene.typed_into("HUB") == []
        assert scene.row("GARDEN")["pid"] == pid


def test_a_chat_in_a_long_turn_reloads_once_after_the_turn_ends_with_the_newest_version(scene):
    with given("SHED is in a long turn"):
        scene.start("SHED")
        scene.set("SHED", "busy")
        wait_for(lambda: scene.row("SHED")["status"] == "busy", "SHED to be busy")
    with when("hub 1.5.0, 1.6.0 and 1.7.0 land one after another while SHED works, each with a check after it"):
        for minute, version in ((5, "1.5.0"), (10, "1.6.0"), (15, "1.7.0")):
            scene.install(version)
            scene.check(minute)
    with then("nothing is typed into SHED while its turn runs"):
        assert scene.reloads("SHED") == [] and scene.typed_into("SHED") == []
    with when("SHED's turn ends and the check runs"):
        since = time.time()
        scene.set("SHED", "idle")
        wait_for(lambda: [line for line in scene.events(since) if line["event"] == "turn-end"
                          and line.get("session") == SESSIONS["SHED"]], "SHED's turn to end")
        scene.check(20)
    with then("SHED reloads once, and its record names the newest version, 1.7.0"):
        assert [line["ok"] for line in scene.reloads("SHED")] == [True]
        assert (scene.reload_of("SHED")["version"], scene.reload_of("SHED")["outcome"]) == ("1.7.0", "RELOADED")
    with when("the check runs again"):
        scene.check(25)
    with then("there is still only the one reload"):
        assert len(scene.reloads("SHED")) == 1
        assert scene.typed_into("SHED") == []


def test_a_chat_with_half_a_sentence_in_a_narrow_box_is_tried_once_and_keeps_its_text_until_its_next_prompt(scene):
    text = "Please water the seed tray"
    with given("PORCH has had half a sentence in its input box for a while, in a terminal 40 columns wide"):
        scene.set("PORCH", text, ".typed")
        scene.start("PORCH")
        scene.narrow("PORCH", 40)
        wait_for(lambda: scene.box_text("PORCH") == text, "PORCH's text to show")
    with when("hub 1.5.0 is installed and HUB's check runs"):
        since = time.time()
        scene.install("1.5.0")
        scene.check(5)
    with then("the reload is held because text is typed, until PORCH's next prompt"):
        assert scene.outcome("PORCH") == ("1.5.0", "HELD", load_restart().TYPED, True)
    with and_("the command was typed after the text, which the box wrapped, then taken back key by key, and the "
              "text is as it was"):
        assert scene.keys_into("PORCH", since) == COMMAND + "\x7f" * len(COMMAND)
        assert scene.box_text("PORCH") == text
    with and_("nothing was sent"):
        assert scene.reloads("PORCH") == [] and scene.typed_into("PORCH") == []
    held = scene.reload_of("PORCH")
    with when("the check runs twice more"):
        since = time.time()
        scene.check(10)
        scene.check(15)
    with then("no new reload is tried, since PORCH had no prompt since"):
        assert scene.reload_of("PORCH") == held
        assert scene.keys_into("PORCH", since) == ""
        assert scene.box_text("PORCH") == text
    with when("the user erases the text without a prompt, and the check runs"):
        scene.erase("PORCH", len(text))
        wait_for(lambda: scene.box_text("PORCH") == "", "PORCH's box to be empty")
        scene.check(20)
    with then("the reload still waits for PORCH's next prompt"):
        assert scene.reload_of("PORCH") == held and scene.reloads("PORCH") == []
    with when("PORCH says ready and the user orders a restart of it"):
        write_answer(scene.home, SESSIONS["PORCH"], "ready")
        plan = read_plan(scene, "--only", "PORCH")
        os.unlink(os.path.join(scene.home.state, "restart", "answers", SESSIONS["PORCH"] + ".json"))
    with then("the restart's own plan restarts PORCH, since the wait for a prompt binds only the check's reloads"):
        assert plan["PORCH"]["action"] == "restart", plan["PORCH"]
    with when("PORCH gets its next prompt, its turn ends with an empty box, and the check runs"):
        scene.prompt("PORCH")
        scene.take_turn("PORCH")
        scene.check(25)
    with then("PORCH reloads 1.5.0 once, and nothing else was typed into it"):
        assert [line["ok"] for line in scene.reloads("PORCH")] == [True]
        assert scene.outcome("PORCH")[:2] == ("1.5.0", "RELOADED")
        assert scene.typed_into("PORCH") == []


def test_chats_hub_can_not_type_into_each_get_one_by_hand_line_with_their_own_reason(scene):
    with given("O'NEIL in the background, a second O'NEIL in tmux, LOBBY in a plain terminal, PORCH with no record, "
               "SHED with no recorded hub version, and GARDEN in a long turn; an idle chat is asked before a "
               "restart"):
        scene.home.step("set", "restart.idle_without_answer", "never")
        scene.start("O'NEIL", "background")
        scene.start("O'NEIL twin")
        scene.start("LOBBY", "plain")
        scene.start("PORCH")
        scene.forget("PORCH")
        scene.start("SHED")
        scene.forget("SHED", "hub_version")
        scene.set("GARDEN", "busy")
        scene.start("GARDEN")
        wait_for(lambda: scene.row("GARDEN")["status"] == "busy", "GARDEN to be busy")
    with when("hub 1.5.0 is installed and HUB's check runs three times"):
        copy = scene.install("1.5.0")
        for minute in (5, 10, 15):
            scene.check(minute)
    with then("SHED, with no recorded version, counts as older and reloads"):
        assert [line["ok"] for line in scene.reloads("SHED")] == [True]
        assert scene.outcome("SHED")[:2] == ("1.5.0", "RELOADED")
    with and_("nothing is typed into a chat that hub can not reach"):
        for key in ("O'NEIL", "O'NEIL twin", "LOBBY", "PORCH"):
            assert (scene.reloads(key), scene.typed_into(key)) == ([], []), key
    with and_("each of those but O'NEIL gets the by-hand line once, with its own reason and fix"):
        for key, case in (("O'NEIL twin", CASE.SHARED_NAME), ("LOBBY", CASE.PLAIN_TERMINAL),
                          ("PORCH", CASE.NO_RECORD)):
            assert one_line_of(scene.by_hand(key), case, "1.5.0"), (key, scene.by_hand(key))
        assert scene.by_hand("SHED") == []
    with and_("O'NEIL in the background, with no prompt yet, is asked to restart in a message, with no by-hand "
              "line"):
        record = due_records(scene)["restart " + SESSIONS["O'NEIL"]]
        assert (record["route"], record["values"]["why"]) == (
            "message", CASE.HUB_WHY.format(installed="1.5.0", reason=CASE.BACKGROUND[0])), record
        assert scene.by_hand("O'NEIL") == []
    with and_("GARDEN, in its turn, got nothing yet"):
        assert (scene.reloads("GARDEN"), scene.typed_into("GARDEN"), scene.by_hand("GARDEN")) == ([], [], [])
    with when("a second chat starts under the name GARDEN while GARDEN's start item is open, the turns of both end, "
              "and the check runs twice"):
        since = time.time()
        scene.start("GARDEN twin")
        scene.set("GARDEN", "idle")
        wait_for(lambda: {line.get("session") for line in scene.events(since) if line["event"] == "turn-end"}
                 >= {SESSIONS["GARDEN"], SESSIONS["GARDEN twin"]}, "the turns of both GARDEN chats to end")
        scene.check(20)
        scene.check(25)
    with then("nothing is typed into either GARDEN"):
        assert scene.reloads("GARDEN") == [] and scene.reloads("GARDEN twin") == []
        assert scene.typed_into("GARDEN") == [] and scene.typed_into("GARDEN twin") == []
    with and_("each GARDEN gets the by-hand line once, for the name they share"):
        for key in ("GARDEN", "GARDEN twin"):
            assert one_line_of(scene.by_hand(key), CASE.SHARED_NAME, "1.5.0"), (key, scene.by_hand(key))
    with when("the user restarts O'NEIL twin by hand, so its next hook runs 1.5.0, and the check runs"):
        scene.hook_from(copy, "O'NEIL twin")
        scene.check(30)
    with then("its by-hand record is done"):
        assert due_records(scene)["by hand " + SESSIONS["O'NEIL twin"]]["state"] == "done"
    with when("hub 1.6.0 lands and the check runs"):
        before = len(scene.by_hand("O'NEIL twin"))
        scene.install("1.6.0")
        scene.check(40)
    with then("the shared name brings the by-hand line back at once, not a day later"):
        why, fix = CASE.SHARED_NAME
        line = fill(RESTART, "restart_by_hand.md", new="hub 1.6.0", old="hub 1.5.0", why=why, fix=fix)
        lines = scene.by_hand("O'NEIL twin")[before:]
        assert len(lines) == 1 and line in lines[0], lines


def test_a_reload_whose_look_for_the_iterm_tab_gets_no_answer_holds_the_chat_and_reloads_it_next_round(scene):
    error = os.path.join(scene.tools, "osascript-error.txt")
    with given("DOCS runs in an iTerm tab, and iTerm does not answer hub's look for its tabs in time"):
        scene.start("DOCS", "iterm")
        with open(error, "w") as handle:
            handle.write("execution error: iTerm2 got an error: AppleEvent timed out. (-1712)")
    with when("hub 1.5.0 is installed and HUB's check runs twice"):
        scene.install("1.5.0")
        scene.check(5)
        scene.check(10)
    with then("DOCS's reload is held for a look that got no answer, nothing is typed, and no by-hand line comes"):
        version, outcome, why, _until_prompt = scene.outcome("DOCS")
        assert (version, outcome) == ("1.5.0", "HELD") and "did not answer" in why, scene.outcome("DOCS")
        assert (scene.reloads("DOCS"), scene.typed_into("DOCS"), scene.by_hand("DOCS")) == ([], [], [])
    with when("iTerm answers again, and the check runs"):
        os.remove(error)
        scene.check(15)
    with then("DOCS reloads 1.5.0 once, still with no by-hand line"):
        assert [line["ok"] for line in scene.reloads("DOCS")] == [True]
        assert scene.outcome("DOCS")[:2] == ("1.5.0", "RELOADED")
        assert scene.by_hand("DOCS") == []


def test_a_reload_with_no_reloaded_line_fails_once_and_a_newer_version_reloads_with_no_alarm(scene):
    with given("DOCS is idle, its screen shows an older reload's echo and Reloaded line, and its next reload fails; "
               "an idle chat is asked before a restart"):
        scene.home.env["HUB_RESTART_RELOAD_LOOK"] = "5"
        scene.home.step("set", "restart.idle_without_answer", "never")
        scene.set("DOCS", "\n".join(OLD_RELOAD), ".history")
        scene.set("DOCS", "", ".reload-fails")
        scene.start("DOCS")
        wait_for(lambda: "Reloaded:" in scene.screen("DOCS"), "DOCS's old Reloaded line to show")
    with when("hub 1.5.0 is installed and HUB's check runs"):
        scene.install("1.5.0")
        scene.check(5)
    with then("DOCS gets /reload-plugins once, the old Reloaded line above its echo does not count, and it FAILED"):
        assert [line["ok"] for line in scene.reloads("DOCS")] == [False]
        assert scene.outcome("DOCS")[:2] == ("1.5.0", "FAILED")
        assert scene.typed_into("DOCS") == []
    with when("the check runs again, the first one to read that outcome"):
        scene.check(10)
    with then("DOCS, with no prompt yet, is asked to restart in a message, and gets no by-hand line"):
        restart = "restart " + SESSIONS["DOCS"]
        record = due_records(scene)[restart]
        assert (record["route"], record["values"]["why"]) == (
            "message", CASE.HUB_WHY.format(installed="1.5.0", reason=CASE.FAILED[0])), record
        assert scene.by_hand("DOCS") == []
    with when("the check runs once more"):
        scene.check(15)
    with then("no second reload starts for 1.5.0, and no by-hand line comes"):
        assert len(scene.reloads("DOCS")) == 1
        assert scene.by_hand("DOCS") == []
    with when("hub 1.6.0 lands, DOCS's reload works again, and the check runs"):
        scene.unset("DOCS", ".reload-fails")
        scene.install("1.6.0")
        scene.check(20)
    with then("the restart ask ends, and DOCS gets a start item again and reloads 1.6.0"):
        assert due_records(scene)[restart]["state"] == "done"
        assert [line["ok"] for line in scene.reloads("DOCS")] == [False, True]
        assert scene.outcome("DOCS")[:2] == ("1.6.0", "RELOADED")
        assert scene.typed_into("DOCS") == []
        assert scene.by_hand("DOCS") == []
    with when("a day passes and the check runs"):
        scene.check(DAY + 30)
    with then("no alarm names DOCS, since the reload ended its open restart item"):
        assert alarm_rows(scene, "DOCS") == []


def test_a_reload_that_works_ends_once_its_reloaded_line_shows_and_not_when_its_look_runs_out(scene):
    with given("GARDEN is idle with an empty box, its reload shows a spinner under its echo for 2 s before its "
               "Reloaded line, and the reload looks for that line for its full 20 s"):
        assert "HUB_RESTART_RELOAD_LOOK" not in scene.home.env
        scene.set("GARDEN", "2", ".reload-spins")
        scene.start("GARDEN")
    with when("hub 1.5.0 is installed and HUB's check runs"):
        scene.install("1.5.0")
        began = time.monotonic()
        scene.check(5)
        took = time.monotonic() - began
    with then("GARDEN RELOADED, and the run ended well before the 20 s look ran out"):
        assert [line["ok"] for line in scene.reloads("GARDEN")] == [True]
        assert scene.outcome("GARDEN")[:2] == ("1.5.0", "RELOADED"), scene.outcome("GARDEN")
        assert took < 15, f"the check and its reload took {took:.1f} s"


def test_a_reload_whose_spinner_shows_first_waits_for_its_reloaded_line_and_a_spinner_that_stays_fails(scene):
    with given("GARDEN and SHED are idle with empty boxes, and the reload looks for 4 s; GARDEN's reload shows a "
               "spinner under its echo for 1 s before its Reloaded line, and SHED's spinner stays longer"):
        scene.home.env["HUB_RESTART_RELOAD_LOOK"] = "4"
        scene.set("GARDEN", "1", ".reload-spins")
        scene.set("SHED", "60", ".reload-spins")
        for key in ("GARDEN", "SHED"):
            scene.start(key)
    with when("hub 1.5.0 is installed and HUB's check runs"):
        scene.install("1.5.0")
        scene.check(5)
    with then("GARDEN gets /reload-plugins once and RELOADED, since the spinner is not the line the reload drew"):
        assert [line["ok"] for line in scene.reloads("GARDEN")] == [True]
        assert scene.outcome("GARDEN")[:2] == ("1.5.0", "RELOADED"), scene.outcome("GARDEN")
        assert "Reloaded:" in scene.screen("GARDEN")
    with and_("SHED FAILED, naming the last line it saw under the echo"):
        version, outcome, why, _until_prompt = scene.outcome("SHED")
        assert (version, outcome) == ("1.5.0", "FAILED") and "Kerfuffling" in why, scene.outcome("SHED")
        assert scene.typed_into("GARDEN") == scene.typed_into("SHED") == []


def test_a_reload_that_did_not_take_gets_one_restart_ask_and_only_that_ask_raises_an_alarm(scene):
    with given("WEB and API are idle with empty boxes, on hub 1.4.0; an idle chat is asked before a restart"):
        scene.home.step("set", "restart.idle_without_answer", "never")
        for key in ("WEB", "API"):
            scene.start(key)
    with when("hub 1.5.0 is installed and HUB's check runs"):
        scene.install("1.5.0")
        scene.check(5)
    with then("both show Reloaded for 1.5.0"):
        for key in ("WEB", "API"):
            assert [line["ok"] for line in scene.reloads(key)] == [True], key
            assert scene.outcome(key)[:2] == ("1.5.0", "RELOADED"), key
    with when("API's next hook still runs hub 1.4.0, before the next check, and the check runs twice"):
        scene.hook_from(scene.home.plugin, "API")
        scene.check(10)
        scene.check(15)
    with and_("WEB's next hook still runs hub 1.4.0 after those two checks ended its start record, and the check "
              "runs twice more"):
        scene.hook_from(scene.home.plugin, "WEB")
        scene.check(20)
        scene.check(25)
    with then("each record names 1.4.0, and each chat got exactly one reload and nothing else"):
        for key in ("WEB", "API"):
            assert scene.record_file(key).get("hub_version") == "1.4.0", key
            assert len(scene.reloads(key)) == 1 and scene.typed_into(key) == [], key
    with and_("each is asked to restart once, since the reload did not take, and gets no by-hand line"):
        records = due_records(scene)
        for key in ("WEB", "API"):
            why = CASE.HUB_WHY.format(installed="1.5.0", reason=CASE.DID_NOT_TAKE[0].format(old="hub 1.4.0"))
            assert records["restart " + SESSIONS[key]]["values"]["why"] == why, (key, records)
            assert scene.by_hand(key) == [], key
    with when("a day passes and the check runs"):
        scene.check(DAY + 30)
    with then("each chat has one alarm, the restart item's, since its start item ended at the reload"):
        for key in ("WEB", "API"):
            [row] = alarm_rows(scene, key)
            assert "needs a restart" in row["text"], (key, row)


def test_a_chat_whose_ready_or_call_auto_mode_refused_is_not_typed_into_until_a_prompt_comes_after_it(scene):
    refused_reload = " ".join(["python3", "-I", os.path.join(scene.home.plugin, "parts", "restart", "restart.py"),
                               "reload", "--only", "GARDEN"])
    with given("SHED's ready was refused, PORCH's ready was refused and the user typed in it after, and LOBBY, "
               "O'NEIL and GARDEN are idle"):
        for key in ("SHED", "PORCH", "LOBBY", "O'NEIL", "GARDEN"):
            scene.start(key)
        refuse(scene.home, "SHED", ready_command(scene.home))
        refuse(scene.home, "PORCH", ready_command(scene.home))
        scene.prompt("PORCH")
    with when("hub 1.5.0 is installed, LOBBY has a call refused with a real verdict, O'NEIL has one refused with no "
              "verdict, and HUB's check runs"):
        installed = scene.install("1.5.0")
        refuse(scene.home, "LOBBY", "rm -r old-seed-orders")
        refuse(scene.home, "O'NEIL", "rm -r old-seed-orders",
               reason="Classifier unavailable, so this action was not checked. Try again.")
        scene.check(5)
    with then("nothing is typed into SHED or PORCH, and each gets the by-hand line once for its refusal"):
        for key in ("SHED", "PORCH"):
            assert (scene.reloads(key), scene.typed_into(key), scene.keys_into(key)) == ([], [], ""), key
            assert one_line_of(scene.by_hand(key), CASE.REFUSED, "1.5.0"), (key, scene.by_hand(key))
    with and_("LOBBY is not reloaded, since its refusal came after its last prompt"):
        assert (scene.reloads("LOBBY"), scene.keys_into("LOBBY")) == ([], "")
    with and_("O'NEIL's refusal had no verdict, so O'NEIL reloads at once, and so does GARDEN"):
        for key in ("O'NEIL", "GARDEN"):
            assert [line["ok"] for line in scene.reloads(key)] == [True], key
            assert scene.outcome(key)[:2] == ("1.5.0", "RELOADED"), key
    with when("the check runs twice more"):
        scene.check(10)
        scene.check(15)
    with then("no second by-hand line comes, and LOBBY is still not reloaded"):
        for key in ("SHED", "PORCH"):
            assert len(scene.by_hand(key)) == 1, (key, scene.by_hand(key))
        assert (scene.reloads("LOBBY"), scene.keys_into("LOBBY")) == ([], "")
    with when("SHED's reload is run by hand, after its record of the check's outcome is dropped"):
        scene.forget("SHED", "reload")
        since = time.time()
        scene.restart_script("reload", "--only", "SHED")
        scene.settle()
    with then("the run itself holds SHED: it types nothing and records REFUSED"):
        assert (scene.reloads("SHED"), scene.keys_into("SHED", since)) == ([], "")
        assert scene.outcome("SHED")[:2] == ("1.5.0", "REFUSED")
    with when("a message from another chat reaches LOBBY, its turn ends with an empty box, and the check runs"):
        scene.prompt("LOBBY", '<cross-session-message from="GARDEN">The frost check is done.</cross-session-message>')
        scene.take_turn("LOBBY")
        scene.check(20)
    with then("LOBBY reloads 1.5.0"):
        assert [line["ok"] for line in scene.reloads("LOBBY")] == [True]
        assert scene.outcome("LOBBY")[:2] == ("1.5.0", "RELOADED")
    with when("GARDEN's next hook runs hub 1.5.0, hub 1.6.0 lands, and auto mode refuses HUB's reload of GARDEN "
              "with a real verdict"):
        scene.hook_from(installed, "GARDEN")
        scene.install("1.6.0")
        refuse(scene.home, "HUB", refused_reload)
    with then("GARDEN's record keeps the time of that refusal"):
        assert scene.record_file("GARDEN").get("refused_call_at"), scene.record_file("GARDEN")
    with when("the check runs twice"):
        scene.check(25)
        scene.check(30)
    with then("GARDEN is not reloaded again before its next prompt"):
        assert len(scene.reloads("GARDEN")) == 1
    with when("GARDEN gets its next prompt, its turn ends with an empty box, and the check runs"):
        scene.prompt("GARDEN")
        scene.take_turn("GARDEN")
        scene.check(35)
    with then("GARDEN reloads 1.6.0, and nothing else was typed into any of the chats"):
        assert [line["ok"] for line in scene.reloads("GARDEN")] == [True, True]
        assert scene.outcome("GARDEN")[:2] == ("1.6.0", "RELOADED")
        for key in ("SHED", "PORCH", "LOBBY", "O'NEIL", "GARDEN"):
            assert scene.typed_into(key) == [], key


def test_a_reload_never_runs_beside_another_run_and_a_restart_right_after_one_is_not_refused(scene):
    from hub import sessions  # test_due_work_texts put hub's lib folder on the path

    lock = os.path.join(scene.home.state, "restart", "lock")
    with given("GARDEN is idle on hub 1.4.0, SHED said ready for a restart, and hub 1.5.0 is installed"):
        for key in ("GARDEN", "SHED"):
            scene.start(key)
        write_answer(scene.home, SESSIONS["SHED"], "ready")
        scene.install("1.5.0")
        os.makedirs(os.path.dirname(lock), exist_ok=True)
    holder = open(lock, "a")
    try:
        with when("another run has taken the lock's flock at the same moment, before it wrote its pid, and a restart "
                  "and a reload start by hand"):
            fcntl.flock(holder, fcntl.LOCK_EX)
            restarted = scene.restart_script("run", "--only", "SHED")
            reloaded = scene.restart_script("reload", "--only", "GARDEN")
        with then("both end at once and say why"):
            for found in (restarted, reloaded):
                assert found.returncode == 1 and "Another restart is running" in found.stderr, (found.stdout,
                                                                                                found.stderr)
        with and_("SHED's ready is still there, the other run's lock file is as it was, and nothing was typed"):
            assert os.path.exists(scene.answer_file("SHED"))
            assert os.path.getsize(lock) == 0
            for key in ("GARDEN", "SHED"):
                assert (scene.reloads(key), scene.typed_into(key), scene.keys_into(key)) == ([], [], ""), key
    finally:
        holder.close()  # closing it gives the flock up
    sleeper = subprocess.Popen(["sleep", "600"])
    try:
        with when("a lock that an older hub wrote names a live pid with its start time, and a reload by hand and "
                  "HUB's check run"):
            with open(lock, "w") as handle:
                handle.write(str(sleeper.pid))
            write_json(lock + "-start", {"pid": sleeper.pid, "start": sessions.process_info(sleeper.pid)["start"]})
            reloaded = scene.restart_script("reload", "--only", "GARDEN")
            scene.check(10)
        with then("the reload by hand ends with nothing done, and the check starts none"):
            assert reloaded.returncode == 1 and "Another restart is running" in reloaded.stderr, (reloaded.stdout,
                                                                                                  reloaded.stderr)
            assert (scene.reloads("GARDEN"), scene.keys_into("GARDEN")) == ([], "")
        with when("the lock's start record names a reload, as a reload run writes it, and the user runs hub doctor"):
            write_json(lock + "-start", {"pid": sleeper.pid, "verb": "reload",
                                         "start": sessions.process_info(sleeper.pid)["start"]})
            lines = restart_lines(scene)
        with then("the doctor says a reload runs now, with its pid, and not that a restart runs"):
            [line] = [line for line in lines if "runs now" in line]
            assert line.startswith("note: ") and f"a reload runs now (pid {sleeper.pid})" in line, line
            assert "a restart runs" not in line, line
    finally:
        sleeper.kill()
        sleeper.wait()
    with when("that run has ended, HUB's check starts a reload, and a restart of SHED starts the moment the "
              "reload's result.json appears"):
        clock_at(scene.home, 15)
        scene.home.step_from_mod("check", "--session", SESSIONS["HUB"], "--json", "--busy")
        scene.first_reload_result()
        started = time.time()
        restarted = scene.restart_script("run", "--only", "SHED")
    with then("the restart is not refused as a second run"):
        assert restarted.returncode == 0 and "Another restart" not in restarted.stderr, (restarted.stdout,
                                                                                        restarted.stderr)
    with and_("GARDEN reloaded once, and the restart runs to its end"):
        assert [line["ok"] for line in scene.reloads("GARDEN")] == [True]
        scene.finish((started, restarted.stdout.split("Report: ", 1)[1].split()[0]))


def test_the_check_reloads_the_chats_it_can_and_raises_one_alarm_for_a_chat_that_never_reloads(scene):
    folder = os.path.join(scene.home.root, "porch-bed")
    with given("O'NEIL, GARDEN and SHED are idle, SHED said ready for a restart the user ordered, PORCH's folder "
               "is gone, and DOCS and LOBBY are in long turns"):
        os.makedirs(folder)
        scene.start("PORCH", cwd=folder)
        shutil.rmtree(folder)
        for key in ("O'NEIL", "GARDEN", "SHED"):
            scene.start(key)
        write_answer(scene.home, SESSIONS["SHED"], "ready")
        for key in ("DOCS", "LOBBY"):
            scene.set(key, "busy")
            scene.start(key)
        wait_for(lambda: all(scene.row(key)["status"] == "busy" for key in ("DOCS", "LOBBY")),
                 "DOCS and LOBBY to be busy")
    sleeper = subprocess.Popen(["sleep", "600"])
    try:
        with when("hub 1.5.0 is installed, a second chat named GARDEN shows in the listing just after the check "
                  "first reads it, and the check runs"):
            scene.install("1.5.0")
            scene.late_row("GARDEN twin", sleeper.pid)
            scene.check(5)
        with then("O'NEIL, whose name holds a quote, SHED and PORCH, whose folder is gone, each reload 1.5.0 once"):
            for key in ("O'NEIL", "SHED", "PORCH"):
                assert [line["ok"] for line in scene.reloads(key)] == [True], key
                assert scene.outcome(key)[:2] == ("1.5.0", "RELOADED"), key
        with and_("GARDEN, whose name two live chats share by then, is left out: nothing is typed and no by-hand "
                  "line comes from that check"):
            assert (scene.reloads("GARDEN"), scene.keys_into("GARDEN"), scene.by_hand("GARDEN")) == ([], "", [])
        with and_("SHED's ready still counts for the restart the user ordered"):
            assert os.path.exists(scene.answer_file("SHED"))
            assert read_plan(scene, "--only", "SHED")["SHED"]["action"] == "restart"
        with and_("HUB itself is never reloaded"):
            assert (scene.reloads("HUB"), scene.keys_into("HUB")) == ([], "")
    finally:
        scene.drop_late_row("GARDEN twin")
        sleeper.kill()
        sleeper.wait()
    with when("DOCS exits in its turn, and the check runs"):
        scene.type("DOCS", "/exit")
        wait_for(lambda: not scene.row("DOCS"), "DOCS to exit")
        scene.check(10)
    with and_("a day passes while LOBBY's turn still runs, and the check runs"):
        scene.check(DAY + 30)
    with then("DOCS, which left the live list, raised no alarm, and LOBBY raised one"):
        assert scene.alarms_for("DOCS") == []
        alarms = scene.alarms_for("LOBBY")
        assert len(alarms) == 1, alarms
    with when("LOBBY's turn ends with an empty box, and the check runs"):
        since = time.time()
        scene.set("LOBBY", "idle")
        wait_for(lambda: [line for line in scene.events(since) if line["event"] == "turn-end"
                          and line.get("session") == SESSIONS["LOBBY"]], "LOBBY's turn to end")
        scene.check(DAY + 35)
    with then("no reload is tried, since nobody pressed Try again"):
        assert (scene.reloads("LOBBY"), scene.keys_into("LOBBY")) == ([], "")
    with when("Try again is pressed on LOBBY's alarm, and the check runs"):
        press(scene.home, alarms[0], "Try again")
        scene.check(DAY + 40)
    with then("LOBBY reloads 1.5.0, and nothing else was typed into it"):
        assert [line["ok"] for line in scene.reloads("LOBBY")] == [True]
        assert scene.outcome("LOBBY")[:2] == ("1.5.0", "RELOADED")
        assert scene.typed_into("LOBBY") == []


NEWER_CLAUDE = "a newer Claude Code is installed"
PAST_START = 1_765_859_040  # a job that started on an earlier day, so its start shows the day too


def left_by_hand(scene, key, case, version):
    """The by-hand record an older hub's check left out for the chat, in the shape due_work.new_record gives one."""
    why, fix = case
    words = {"new": f"hub {version}", "old": "hub 1.4.0", "why": why, "fix": fix}
    record = {"kind": "restart", "key": f"by hand {SESSIONS[key]}", "name": NAMES.get(key, key), "chat": SESSIONS[key],
              "route": "next_turn", "text": fill(RESTART, "restart_by_hand.md", **words),
              "values": {**words, "version": version, "reload_at": None}, "since": START, "state": "out",
              "attempt": 1, "out_at": START}
    path = os.path.join(scene.home.state, "coordinator_periodic.json")
    state = read_json(path) if os.path.exists(path) else {}
    write_json(path, {**state, "items": {**state.get("items", {}),
                                         CASE.due_work.item_id("restart", record["key"]): record}})


def hub_sends(scene, key):
    """HUB's SendMessage of a next step to the chat, with the idle notice, as its PreToolUse hook sees it."""
    data = load_fixture("claude_code", "PreToolUse.Bash.json")
    data.update(session_id=SESSIONS["HUB"], cwd=scene.home.work, tool_name="SendMessage",
                tool_use_id=f"toolu_send_{time.time_ns()}",
                tool_input={"to": NAMES.get(key, key), "message": "Sort the seed packets and report.",
                            "summary": "next step", "notify_when_idle": True})
    return scene.home.send("claude_code", "PreToolUse", data)


def test_a_hub_update_restarts_chats_a_reload_can_not_reach_and_an_old_key_ends_when_the_case_moves(scene):
    keys = {(verb, key): f"{verb} {SESSIONS[key]}" for verb in ("reload", "by hand", "restart")
            for key in ("DOCS", "WEB", "LOBBY", "O'NEIL")}
    with given("hub 1.4.0 runs in DOCS, WEB, LOBBY and O'NEIL; DOCS's next reload fails, and WEB does not come back "
               "from a restart; LOBBY is in a plain terminal; O'NEIL runs in the background, had a prompt, and an "
               "older hub's check left its by-hand line out"):
        scene.home.step("set", "restart.wait_minutes", "0.2")
        scene.home.env.update(HUB_RESTART_RESUME_WAIT="6", HUB_RESTART_RESUME_IDLE_WAIT="3",
                              HUB_RESTART_CLOSE_SETTLE="0.5", HUB_RESTART_RELOAD_LOOK="5")
        scene.set("DOCS", "", ".reload-fails")
        scene.set("WEB", "", ".resume-fails")
        for key in ("DOCS", "WEB"):
            scene.start(key)
        scene.start("LOBBY", "plain")
        scene.start("O'NEIL", "background")
        scene.prompt("O'NEIL")
        left_by_hand(scene, "O'NEIL", CASE.BACKGROUND, "1.5.0")
    with when("hub 1.5.0 is installed and the check runs at 10:05, then WEB's next hook still runs 1.4.0"):
        copy = scene.install("1.5.0")
        scene.check(5)
        scene.hook_from(scene.home.plugin, "WEB")
    with then("DOCS's reload FAILED and WEB's RELOADED, one reload each"):
        assert scene.outcome("DOCS")[:2] == ("1.5.0", "FAILED")
        assert scene.outcome("WEB")[:2] == ("1.5.0", "RELOADED")
        assert len(scene.reloads("DOCS")) == 1 and len(scene.reloads("WEB")) == 1
    with and_("O'NEIL's old by-hand line ends at once, since a restart gets past the background"):
        record = due_records(scene)[keys["by hand", "O'NEIL"]]
        assert record["state"] == "done", record
    with when("the check runs at 10:10"):
        scene.check(10)
    with then("the old reload keys end"):
        records = due_records(scene)
        for key in ("DOCS", "WEB"):
            assert records[keys["reload", key]]["state"] == "done", (key, records[keys["reload", key]])
    with and_("DOCS and WEB, idle with nothing to lose, are restarted by the check in one run, and WEB does not "
              "come back"):
        assert touched(scene, "DOCS") == ["stop", "resume"]
        assert touched(scene, "WEB") == ["stop"] and not scene.row("WEB")
        [due] = scene.due_folders()
        assert run_results(due)["WEB"].startswith("NOT BACK"), run_results(due)
    with and_("each restart names the hub reason it came from"):
        for key, reason in (("DOCS", CASE.FAILED[0]), ("WEB", CASE.DID_NOT_TAKE[0].format(old="hub 1.4.0"))):
            assert records[keys["restart", key]]["values"]["why"] == \
                CASE.HUB_WHY.format(installed="1.5.0", reason=reason), records[keys["restart", key]]
    with and_("O'NEIL is asked in its next turn, with no by-hand line"):
        record = records[keys["restart", "O'NEIL"]]
        assert (record["route"], record["state"]) == ("next_turn", "out"), record
        assert len(restart_asks(scene, "O'NEIL")) == 1 and scene.by_hand("O'NEIL") == []
    with and_("LOBBY keeps the by-hand line, and gets no restart"):
        assert one_line_of(scene.by_hand("LOBBY"), CASE.PLAIN_TERMINAL, "1.5.0"), scene.by_hand("LOBBY")
        assert keys["restart", "LOBBY"] not in records
    with when("DOCS, back from its restart, runs hub 1.5.0, and the check runs at 10:11"):
        scene.hook_from(copy, "DOCS")
        scene.check(11)
    with then("DOCS's restart is done, and no run starts"):
        assert due_records(scene)[keys["restart", "DOCS"]]["state"] == "done"
        assert len(scene.due_folders()) == 1
    with and_("WEB's restart is late at once, with one alarm that says WEB did not come back"):
        record = due_records(scene)[keys["restart", "WEB"]]
        assert (record["state"], record["route"], record["late_hours"]) == ("late", "start", 0.01), record
        [row] = alarm_rows(scene, "WEB")
        assert row["text"][row["text"].index("⚠ ") + 2:].split(", ", 1)[1].startswith(
            "WEB did not come back after a restart."), row["text"]
    with when("WEB runs again on hub 1.5.0, O'NEIL says ready while the listing shows it idle and blocked, and the "
              "check runs at 10:15"):
        scene.unset("WEB", ".resume-fails")
        scene.start("WEB")
        scene.hook_from(copy, "WEB")
        scene.set("O'NEIL", "blocked", ".state")
        wait_for(lambda: (scene.row("O'NEIL") or {}).get("state") == "blocked", "O'NEIL to show blocked")
        write_answer(scene.home, SESSIONS["O'NEIL"], "ready")
        drop_listing(scene)
        scene.check(15)
    with then("O'NEIL is stopped and comes back in a second run, and WEB's restart is done with no alarm left"):
        assert touched(scene, "O'NEIL") == ["stop", "resume"]
        assert len(scene.due_folders()) == 2
        assert not run_results(scene.due_folders()[-1])["O'NEIL"].startswith("NOT BACK")
        assert due_records(scene)[keys["restart", "WEB"]]["state"] == "done"
        assert alarm_rows(scene, "WEB") == []
    with when("O'NEIL runs hub 1.5.0 and the check runs at 10:20"):
        scene.hook_from(copy, "O'NEIL")
        scene.check(20)
    with then("O'NEIL's restart is done, and no run starts"):
        assert due_records(scene)[keys["restart", "O'NEIL"]]["state"] == "done"
        assert len(scene.due_folders()) == 2
    with when("LOBBY is reloaded by hand, its next hook runs hub 1.5.0, and the check runs at 10:25"):
        scene.hook_from(copy, "LOBBY")
        scene.check(25)
    with then("LOBBY's by-hand line is done"):
        assert due_records(scene)[keys["by hand", "LOBBY"]]["state"] == "done"
    with when("DOCS's reload works again, hub 1.6.0 lands an hour later, and the check runs at 11:25 and 11:30"):
        scene.unset("DOCS", ".reload-fails")
        scene.install("1.6.0")
        scene.check(85)
        scene.check(90)
    with then("LOBBY gets the by-hand line for 1.6.0 at once, with no wait for a day"):
        line = fill(RESTART, "restart_by_hand.md", new="hub 1.6.0", old="hub 1.5.0", why=CASE.PLAIN_TERMINAL[0],
                    fix=CASE.PLAIN_TERMINAL[1])
        assert len([text for text in scene.by_hand("LOBBY") if line in text]) == 1, scene.by_hand("LOBBY")
    with when("a day passes and the check runs"):
        scene.check(DAY + 30)
    with then("no old key raised an alarm"):
        for key in ("DOCS", "WEB", "O'NEIL", "LOBBY"):
            assert alarm_rows(scene, NAMES.get(key, key)) == [], (key, alarm_rows(scene, key))


def land_claude(scene, version):
    """Claude Code at version from the native installer, with the claude on PATH pointed at it. Returns the time the
    install changed, as hub reads it."""
    binary = native_file(scene.home, version)
    os.makedirs(os.path.dirname(binary), exist_ok=True)
    shutil.copy(os.path.join(FAKES, "claude_restart.py"), binary)
    os.chmod(binary, 0o755)
    link = os.path.join(scene.home.root, "replay-bin", "claude")
    os.unlink(link)
    os.symlink(binary, link)
    return os.stat(binary).st_ctime


def own_job(scene, key, task_id, source, title, started, state="running"):
    """A job of the chat on hub's task list, kept as the task list keeps one."""
    write_json(os.path.join(scene.home.state, "task_list", "tasks", task_id + ".json"), {
        "id": task_id, "kind": "agent" if source == "agent" else "job", "state": state, "title": title,
        "source": {"type": source}, "owner": {"session": SESSIONS[key]}, "started": started})


def due_records(scene):
    """The check's open and ended records, by their key."""
    items = read_json(os.path.join(scene.home.state, "coordinator_periodic.json"))["items"]
    return {record["key"]: record for record in items.values()}


def restart_asks(scene, key):
    return [text for text in scene.notices(key) if text.startswith("From hub's check of new versions")]


def test_chats_on_an_older_claude_code_are_asked_once_to_restart_when_safe_and_a_quiet_one_gets_it_as_a_message(
        scene):
    today = time.time()
    script = shlex.quote(os.path.join(scene.home.plugin, "parts", "restart", "restart.py"))
    past = time.localtime(PAST_START)
    garden_jobs = (f"a monitor \"garden sensor job\" at {past.tm_mday} {time.strftime('%b %H:%M', past)} and "
                   f"a shell \"water the beds\" at {time.strftime('%H:%M', time.localtime(today))}")
    garden_ask = fill(RESTART, "restart_due.md", why=NEWER_CLAUDE, held="", jobs=garden_jobs, script=script)
    shed_ask = fill(RESTART, "restart_due.md", why=NEWER_CLAUDE, held="", jobs="no shell, agent or monitor",
                    script=script)
    o_neil_line = fill(RESTART, "restart_by_hand.md", new="a newer Claude Code", old="an older Claude Code",
                       why=CASE.SHARED_NAME[0], fix=CASE.SHARED_NAME[1])
    with given("the task list is on, GARDEN is idle with a monitor and a shell it started, SHED is in a long turn and "
               "the only shell it started has ended, two chats named O'NEIL run in tmux, each chat had a prompt just "
               "now, and hub 1.5.0 is installed"):
        scene.home.step("on", "task_list")
        own_job(scene, "GARDEN", "monitor1", "monitor", "garden sensor job", PAST_START)
        own_job(scene, "GARDEN", "shell1", "shell", "water the beds", today)
        own_job(scene, "SHED", "shell2", "shell", "fix the shed door", today, state="done")
        scene.start("GARDEN")
        scene.set("SHED", "busy")
        scene.start("SHED")
        wait_for(lambda: scene.row("SHED")["status"] == "busy", "SHED to be busy")
        scene.start("O'NEIL")
        scene.start("O'NEIL twin")
        for key in ("GARDEN", "SHED", "O'NEIL", "O'NEIL twin"):
            scene.prompt(key)
        installed = scene.install("1.5.0")
    with when("Claude Code 2.1.1 lands, and HUB's check runs"):
        changed = land_claude(scene, "2.1.1")
        first = json.loads(scene.check(545).stdout)
    with then("GARDEN and SHED each have one ask for a restart waiting for their next turn, GARDEN's naming its two "
              "running jobs and SHED's none"):
        assert restart_asks(scene, "GARDEN") == [garden_ask]
        assert restart_asks(scene, "SHED") == [shed_ask]
    with and_("nothing is typed or sent into any chat, and no reload starts, though both run the older hub too"):
        assert first["sends"] == []
        for key in ("GARDEN", "SHED", "O'NEIL", "O'NEIL twin"):
            assert (scene.reloads(key), scene.typed_into(key)) == ([], []), key
    with and_("each O'NEIL, which hub can not tell apart by name, gets one by-hand line about Claude Code"):
        for key in ("O'NEIL", "O'NEIL twin"):
            lines = scene.by_hand(key)
            assert len(lines) == 1 and o_neil_line in lines[0], (key, lines)
    with and_("each record holds the line its alarm would show and the time Claude Code changed"):
        records = due_records(scene)
        garden = records[f"restart {SESSIONS['GARDEN']}"]
        assert (garden["route"], garden["since"], garden["out_at"]) == ("next_turn", changed, START + 545 * 60)
        assert garden["result"] == fill(RESTART, "due_restart_due_result.md", name="GARDEN", why=NEWER_CLAUDE,
                                        holds=f"it waits for {garden_jobs}")
        o_neil = records["by hand " + SESSIONS["O'NEIL"]]
        assert o_neil["since"] == changed
        assert o_neil["result"] == fill(RESTART, "due_restart_by_hand_result.md", name="O'NEIL",
                                        why=CASE.SHARED_NAME[0])
    with when("Claude Code 2.1.2 and then 2.1.3 land, and the check runs after each"):
        land_claude(scene, "2.1.2")
        scene.check(550)
        land_claude(scene, "2.1.3")
        last = json.loads(scene.check(555).stdout)
    with then("each chat still has its one line, and each record still dates from 2.1.1"):
        assert restart_asks(scene, "GARDEN") == [garden_ask] and restart_asks(scene, "SHED") == [shed_ask]
        for key in ("O'NEIL", "O'NEIL twin"):
            assert len(scene.by_hand(key)) == 1, key
        assert last["sends"] == []
        assert due_records(scene)[f"restart {SESSIONS['SHED']}"]["since"] == changed
    with when("SHED's last prompt is more than a day old, and the check runs"):
        record = os.path.join(scene.home.state, "sessions", SESSIONS["SHED"] + ".json")
        write_json(record, {**read_json(record), "prompted": time.time() - 25 * 3600})
        quiet = json.loads(scene.check(560).stdout)
    with then("SHED gets the same ask as a message now, with its clock still from the first check"):
        assert [(send["session"], send["text"]) for send in quiet["sends"]] == [(SESSIONS["SHED"], shed_ask)]
        shed = due_records(scene)[f"restart {SESSIONS['SHED']}"]
        assert (shed["route"], shed["out_at"]) == ("message", START + 545 * 60)
    with and_("GARDEN, with a recent prompt, is not sent anything"):
        assert restart_asks(scene, "GARDEN") == [garden_ask]
    with when("PORCH starts on the newest Claude Code before hub has any record of it, and the check runs twice"):
        scene.start("PORCH")
        scene.forget("PORCH")
        os.unlink(os.path.join(scene.home.state, "sessions", "listing.json"))  # so the check lists PORCH at once
        scene.check(565)
        porch_first = due_records(scene)[f"by hand {SESSIONS['PORCH']}"]["since"]
        scene.check(570)
    with then("PORCH gets the hub by-hand line once, dated from when hub 1.5.0 was installed both times"):
        assert one_line_of(scene.by_hand("PORCH"), CASE.NO_RECORD, "1.5.0"), scene.by_hand("PORCH")
        mtime = os.stat(installed).st_mtime
        assert porch_first == mtime
        assert due_records(scene)[f"by hand {SESSIONS['PORCH']}"]["since"] == mtime
        assert restart_asks(scene, "PORCH") == []


def due_result(key, holds):
    return fill(RESTART, "due_restart_due_result.md", name=key, why=NEWER_CLAUDE, holds=holds)

def test_chats_on_an_older_claude_code_restart_when_the_check_may_start_it(scene):
    words = "plant the seeds"
    folder = os.path.join(scene.home.root, "old-beds")
    script = shlex.quote(os.path.join(scene.home.plugin, "parts", "restart", "restart.py"))
    with given("a restart waits a minute for a turn, hub 1.4.0 is installed, GARDEN is idle with nothing to lose, "
               "SHED is in a long turn, PORCH is idle with words in its input box, O'NEIL is in a long turn in a "
               "folder of its own, LOBBY is idle with no shell around it, DOCS is idle and auto mode refused one of "
               "its calls after its last prompt, and each chat had a prompt just now"):
        scene.home.step("set", "restart.wait_minutes", "1")
        os.makedirs(folder)
        scene.start("GARDEN")
        scene.set("SHED", "busy")
        scene.start("SHED")
        scene.set("PORCH", words, ".typed")
        scene.start("PORCH")
        scene.set("O'NEIL", "busy")
        scene.start("O'NEIL", cwd=folder)
        wait_for(lambda: scene.row("SHED")["status"] == scene.row("O'NEIL")["status"] == "busy",
                 "SHED and O'NEIL to be busy")
        scene.start("LOBBY", launcher="exec")
        scene.start("DOCS")
        for key in ("GARDEN", "SHED", "PORCH", "LOBBY", "DOCS"):
            scene.prompt(key)
        refuse(scene.home, "DOCS", "rm -r old-seed-orders")
        scene.keep_notices("O'NEIL")
        scene.home.send("claude_code", "UserPromptSubmit", prompt_input(scene.home, "O'NEIL", cwd=folder))
        scene.install("1.4.0")
    with when("Claude Code 2.1.1 lands, and HUB's check runs four times"):
        changed = land_claude(scene, "2.1.1")
        scene.check(545)
        lobby_tried = scene.record_file("LOBBY").get("restart")
        for minute in (550, 555, 560):
            scene.check(minute)
    with then("LOBBY, which a restart would leave with no shell, was held by that first run alone and got one "
              "by-hand line that says why"):
        not_shell = load_restart().NOT_SHELL
        assert (lobby_tried or {}).get("outcome") == "BY_HAND" and lobby_tried["why"] == not_shell, lobby_tried
        assert scene.record_file("LOBBY")["restart"] == lobby_tried
        lines = scene.by_hand("LOBBY")
        assert len(lines) == 1 and fill(RESTART, "restart_by_hand.md", new="a newer Claude Code",
                                        old="an older Claude Code", why=not_shell, fix=CASE.RESTART_BY_HAND) in lines[0]
        assert touched(scene, "LOBBY") == []
    with and_("DOCS, whose refused call came after its prompt, is asked in its next turn and not restarted"):
        docs_ask = fill(RESTART, "restart_due.md", why=NEWER_CLAUDE, held="", jobs="no shell, agent or monitor",
                        script=script)
        assert restart_asks(scene, "DOCS") == [docs_ask]
        assert touched(scene, "DOCS") == []
    with and_("GARDEN was restarted by one run of the check, and that run kept its folder"):
        assert touched(scene, "GARDEN") == ["stop", "resume"]
        assert len(scene.due_folders()) == 1
    with and_("PORCH got /exit after its words only once, the words are back, and it is held until its next prompt"):
        assert scene.keys_into("PORCH").count("/exit") == 1
        assert scene.box_text("PORCH") == words
        porch = scene.record_file("PORCH")["restart"]
        assert (porch["outcome"], porch["until_prompt"]) == ("HELD", True)
        assert porch["why"].startswith(load_restart().TYPED + "; /exit was typed after it"), porch["why"]
        porch_record = due_records(scene)[f"restart {SESSIONS['PORCH']}"]
        assert porch_record["values"].get("wait") is True
        held = f"the last try at {CASE.moment_words(porch['at'], time.time())} held it, because {porch['why']}"
        assert porch_record["result"] == due_result("PORCH", held)
    with and_("SHED and O'NEIL, in their turns, are asked once, and SHED's record says it has had no answer"):
        assert restart_asks(scene, "SHED") == [fill(RESTART, "restart_due.md", why=NEWER_CLAUDE, held="",
                                                    jobs="no shell, agent or monitor", script=script)]
        assert len(restart_asks(scene, "O'NEIL")) == 1
        silent = f"it has had no answer since {CASE.moment_words(changed, time.time())}"
        assert due_records(scene)[f"restart {SESSIONS['SHED']}"]["result"] == due_result("SHED", silent)
    with when("SHED answers ready while still in its turn, the check runs, and then SHED's turn ends"):
        write_answer(scene.home, SESSIONS["SHED"], "ready")
        scene.check(565, wait=False)
        wait_for(lambda: scene.reload_runs("run"), "the check's restart run to start")
        scene.set("SHED", "idle")
        scene.settle()
    with then("SHED was restarted after its turn, and O'NEIL was left alone"):
        assert touched(scene, "SHED") == ["stop", "resume"]
        assert touched(scene, "O'NEIL") == []
        assert len(scene.due_folders()) == 2
    with when("PORCH's words are erased, PORCH gets a prompt, and the check runs"):
        scene.erase("PORCH", len(words))
        scene.unset("PORCH", ".typed")
        scene.prompt("PORCH")
        scene.check(570)
    with then("PORCH is restarted now"):
        assert touched(scene, "PORCH") == ["stop", "resume"]
        assert len(scene.due_folders()) == 3
    with when("O'NEIL answers ready, its folder is removed, and the check runs twice"):
        write_answer(scene.home, SESSIONS["O'NEIL"], "ready")
        shutil.rmtree(folder)
        scene.check(575)
        tried = scene.record_file("O'NEIL")["restart"]
        scene.check(580)
    with then("O'NEIL keeps running and gets one by-hand line that says its folder is gone"):
        gone = load_restart().FOLDER_GONE.format(os.path.realpath(folder))
        assert (tried["outcome"], tried["why"]) == ("BY_HAND", gone)
        lines = scene.by_hand("O'NEIL")
        assert len(lines) == 1 and fill(RESTART, "restart_by_hand.md", new="a newer Claude Code",
                                        old="an older Claude Code", why=gone, fix=CASE.RESTART_BY_HAND) in lines[0]
        assert touched(scene, "O'NEIL") == []
        assert due_records(scene)["by hand " + SESSIONS["O'NEIL"]]["result"] == fill(
            RESTART, "due_restart_by_hand_result.md", name="O'NEIL", why=gone)
    with and_("only one run tried O'NEIL, that run left no folder, and no later run tried LOBBY"):
        assert scene.record_file("O'NEIL")["restart"] == tried
        assert scene.record_file("LOBBY")["restart"] == lobby_tried
        assert len(scene.due_folders()) == 3
    with when("DOCS has had no prompt for a day, the check runs, and the message it sends reaches DOCS as a prompt"):
        record = os.path.join(scene.home.state, "sessions", SESSIONS["DOCS"] + ".json")
        write_json(record, {**read_json(record), "prompted": time.time() - 25 * 3600})
        sends = [send for send in json.loads(scene.check(585).stdout)["sends"] if send["session"] == SESSIONS["DOCS"]]
        scene.set("DOCS", "busy")
        wait_for(lambda: scene.row("DOCS")["status"] == "busy", "DOCS to be busy")
        for send in sends:
            scene.hook_from(scene.home.plugin, "DOCS", words=send["text"])
            sent_report(scene.home, send)
    with and_("the check runs in the turn that message started, hub lists the chats once more near that turn's end, "
              "and the check runs again as soon as that turn is over"):
        sends += json.loads(scene.check(590).stdout)["sends"]
        in_turn = touched(scene, "DOCS")
        scene.keep_notices("DOCS")
        drop_listing(scene)
        scene.home.step_from_mod("chats", "find", "--json")
        listing = os.path.join(scene.home.state, "sessions", "listing.json")
        cached = read_json(listing)
        assert [row["status"] for row in cached["rows"] if row["sessionId"] == SESSIONS["DOCS"]] == ["busy"]
        scene.set("DOCS", "idle")
        wait_for(lambda: scene.row("DOCS")["status"] == "idle", "DOCS to be idle")
        write_json(listing, {**cached, "time": time.time()})  # still fresh, however slow the run is
        sends += json.loads(scene.check(595).stdout)["sends"]
    with then("DOCS got the ask as one message, and the message ended its refused call, so the check restarted it "
              "after the message's turn"):
        messages = [send["text"] for send in sends if send["session"] == SESSIONS["DOCS"]]
        assert messages == [docs_ask]
        assert in_turn == [] and touched(scene, "DOCS") == ["stop", "resume"]
    with and_("DOCS got the ask three times in all: in a next turn, as the message, and in the next turn once more"):
        lines = [text for text in [*scene.taken.get("DOCS", []), *scene.notices("DOCS")] if text == docs_ask]
        assert len(lines) + len(messages) == 3, (lines, messages)
    with when("a day passes, and the check runs"):
        scene.check(DAY + 600)
    with then("LOBBY's and O'NEIL's alarms each start to say why the chat needs a restart by hand, as far as the "
              "alarm's width shows"):
        for key, why in (("LOBBY", not_shell), ("O'NEIL", gone)):
            result = fill(RESTART, "due_restart_by_hand_result.md", name=key, why=why) + "."
            start = f'"New version" for {key} is late since '
            rows = [row["text"][row["text"].index(start):] for row in block(scene.home)["rows"] if start in row["text"]]
            assert len(rows) == 1, (key, block(scene.home)["rows"])
            shown = rows[0].split(", ", 1)[1]
            assert len(rows[0]) == 120 and result.startswith(shown) and why[:20] in shown, (key, rows[0])


def test_a_new_chat_with_no_saved_file_is_held_only_until_its_first_prompt_and_then_restarts(scene):
    saved = os.path.join(scene.chats, "saved", SESSIONS["GARDEN"] + ".jsonl")
    with given("hub 1.4.0 is installed, GARDEN is idle with no saved file yet, as a new chat has before its first "
               "prompt, and Claude Code 2.1.1 landed"):
        scene.start("GARDEN")
        os.unlink(saved)
        scene.install("1.4.0")
        land_claude(scene, "2.1.1")
    with when("the check runs, GARDEN answers ready, and the check runs again"):
        scene.check(545)
        write_answer(scene.home, SESSIONS["GARDEN"], "ready")
        scene.check(550)
    with then("that run left GARDEN running and held it until its next prompt, not for good"):
        tried = scene.record_file("GARDEN")["restart"]
        assert (tried["outcome"], tried["why"], tried["until_prompt"]) == \
            ("HELD", load_restart().NOT_SAVED, True), tried
        assert touched(scene, "GARDEN") == []
    with when("GARDEN's first prompt writes its saved file, and the check runs"):
        open(saved, "a").close()
        scene.prompt("GARDEN")
        scene.check(555)
    with then("GARDEN is restarted now, with no by-hand line"):
        assert touched(scene, "GARDEN") == ["stop", "resume"]
        assert scene.by_hand("GARDEN") == []


def test_with_idle_without_answer_at_never_an_idle_chat_on_an_older_claude_code_is_asked_and_not_started(scene):
    with given("an idle chat may never restart without an answer, hub 1.4.0 is installed, and GARDEN is idle with "
               "nothing to lose and had a prompt just now"):
        scene.home.step("set", "restart.idle_without_answer", "never")
        scene.home.step("set", "restart.wait_minutes", "1")
        scene.start("GARDEN")
        scene.prompt("GARDEN")
        scene.install("1.4.0")
    with when("Claude Code 2.1.1 lands, and HUB's check runs"):
        land_claude(scene, "2.1.1")
        scene.check(545)
    with then("GARDEN is asked once and no run starts"):
        assert len(restart_asks(scene, "GARDEN")) == 1
        assert touched(scene, "GARDEN") == [] and scene.due_folders() == []
    with when("GARDEN answers ready, and the check runs"):
        write_answer(scene.home, SESSIONS["GARDEN"], "ready")
        scene.check(550)
    with then("GARDEN is restarted"):
        assert touched(scene, "GARDEN") == ["stop", "resume"]
        assert len(scene.due_folders()) == 1


def test_the_check_starts_one_run_at_a_time_and_takes_a_reload_and_a_restart_in_turn(scene):
    with given("GARDEN is idle on an older Claude Code and answered ready, SHED started on the newest Claude Code and "
               "is in a long turn, and hub 1.5.0 is installed, newer than both chats run"):
        scene.home.step("set", "restart.wait_minutes", "1")
        scene.start("GARDEN")
        scene.prompt("GARDEN")
        land_claude(scene, "2.1.1")
        scene.set("SHED", "busy")
        scene.start("SHED")
        wait_for(lambda: scene.row("SHED")["status"] == "busy", "SHED to be busy")
        scene.prompt("SHED")
        scene.install("1.5.0")
        write_answer(scene.home, SESSIONS["GARDEN"], "ready")
    with when("HUB's check runs"):
        scene.check(545)
    with then("only the reload ran: it held SHED in its turn, and GARDEN was left alone"):
        assert scene.outcome("SHED")[1] == "HELD"
        reloaded_at = scene.reload_of("SHED")["at"]
        assert touched(scene, "GARDEN") == [] and scene.due_folders() == []
    with when("the check runs again"):
        scene.check(550)
    with then("only GARDEN's restart ran this time"):
        assert touched(scene, "GARDEN") == ["stop", "resume"]
        assert scene.reload_of("SHED")["at"] == reloaded_at
    with and_("the check logged no error"):
        errors = os.path.join(scene.home.state, "errors.log")
        assert not os.path.exists(errors) or "due work" not in open(errors).read()


def ready_with_jobs(scene, key, jobs):
    """A ready that lets the jobs the chat runs now stop, stored as restart.py stores it."""
    write_json(scene.answer_file(key), {"answer": "ready", "for": "restart", "jobs_may_stop": True, "jobs": jobs,
                                        "time": time.time()})


def garden_with_a_shell(scene):
    """The task list is on, hub 1.4.0 is installed, and GARDEN, which had a prompt just now, runs a shell that its
    footer shows."""
    scene.home.step("on", "task_list")
    scene.home.step("set", "restart.wait_minutes", "0.2")
    own_job(scene, "GARDEN", "shell1", "shell", "water the beds", time.time())
    scene.set("GARDEN", "1 shell", ".jobs")
    scene.start("GARDEN")
    scene.prompt("GARDEN")
    scene.install("1.4.0")


def test_a_chat_asked_then_held_by_a_new_shell_raises_one_alarm_a_day_after_its_first_ask(scene):
    key = f"restart {SESSIONS['GARDEN']}"
    with given("GARDEN runs a shell, and hub 1.4.0 is installed"):
        garden_with_a_shell(scene)
    with when("Claude Code 2.1.1 lands, and HUB's check runs at 10:00"):
        land_claude(scene, "2.1.1")
        scene.check(600)
    with then("GARDEN is asked in its next turn"):
        assert len(restart_asks(scene, "GARDEN")) == 1
        assert (due_records(scene)[key]["route"], due_records(scene)[key]["out_at"]) == ("next_turn",
                                                                                         START + 600 * 60)
    with when("GARDEN says ready at 10:30 and lets its shell stop, then starts a new shell, and the check runs at "
              "10:35 and 10:40"):
        ready_with_jobs(scene, "GARDEN", ["shell1"])
        own_job(scene, "GARDEN", "shell3", "shell", "fill the water tank", time.time())
        scene.check(635)
        held = scene.record_file("GARDEN").get("restart")
        scene.check(640)
    with then("the run held GARDEN for its new shell, and its next turn carries the ask again"):
        assert (held or {}).get("outcome") == "HELD", held
        assert touched(scene, "GARDEN") == []
        record = due_records(scene)[key]
        assert (record["route"], record["state"]) == ("next_turn", "out"), record
    with when("the check runs just before 10:00 the next day, and again just after"):
        scene.check(DAY + 595)
        before = due_records(scene)[key]["state"]
        scene.check(DAY + 605)
    with then("exactly one alarm came, with the time of the first ask"):
        assert before == "out"
        record = due_records(scene)[key]
        assert (record["state"], record["out_at"]) == ("late", START + 600 * 60), record
        assert len([row for row in block(scene.home)["rows"] if "GARDEN" in row["text"]]) == 1, \
            block(scene.home)["rows"]
    with and_("the alarm starts to name what holds the restart, the last try that held GARDEN, inside its width"):
        text = next(row["text"] for row in block(scene.home)["rows"] if "GARDEN" in row["text"])
        shown = text[text.index("⚠ ") + 2:]
        holds = f"the last try at {CASE.moment_words(held['at'], time.time())} held it, because {held['why']}"
        tail = shown.split(", ", 1)[1]
        assert len(shown) == 120 and f"{due_result('GARDEN', holds)}.".startswith(tail), shown
        assert f"GARDEN needs a restart, and {holds[:30]}" in tail, shown


def test_a_chat_restarted_by_hand_is_asked_again_at_once_when_a_newer_claude_code_lands(scene):
    key = f"restart {SESSIONS['GARDEN']}"
    with given("GARDEN runs a shell, hub 1.4.0 is installed, Claude Code 2.1.1 landed, and the check at 10:00 asked "
               "GARDEN in its next turn"):
        garden_with_a_shell(scene)
        land_claude(scene, "2.1.1")
        scene.check(600)
        assert due_records(scene)[key]["route"] == "next_turn"
    with when("the user restarts GARDEN by hand at 11:00 in its own tab, and the check runs at 11:05"):
        garden_pid = scene.row("GARDEN")["pid"]
        scene.type("GARDEN", "/exit")
        wait_for(lambda: not scene.row("GARDEN"), "GARDEN to exit")
        # The chat leaves the listing before its program ends and gives the tab back. A line typed before then
        # reaches a terminal still in the chat's raw mode, where Linux keeps its Return as a carriage return,
        # so the shell never runs it. The user types once the shell's prompt is back.
        wait_for(lambda: not alive(garden_pid), "GARDEN's program to end")
        scene.type("GARDEN", shlex.join(["claude", "--resume", SESSIONS["GARDEN"], "-n", "GARDEN"]))
        wait_for(lambda: scene.row("GARDEN"), "GARDEN to come back")
        scene.prompt("GARDEN")
        os.unlink(os.path.join(scene.home.state, "sessions", "listing.json"))  # so the check sees GARDEN's new start
        scene.check(665)
    with then("GARDEN's ask has ended"):
        record = due_records(scene)[key]
        assert (record["state"], record["route"]) == ("done", "next_turn"), record
    with when("Claude Code 2.1.2 lands at 11:20, and the check runs at 11:25"):
        scene.keep_notices("GARDEN")
        land_claude(scene, "2.1.2")
        scene.check(685)
    with then("GARDEN is asked again at once"):
        record = due_records(scene)[key]
        assert (record["state"], record["route"], record["out_at"]) == ("out", "next_turn", START + 685 * 60), record
        assert len(restart_asks(scene, "GARDEN")) == 1


def test_a_restart_the_user_ordered_that_held_two_chats_is_tried_again_by_the_check_with_no_new_order(scene):
    words = "plant the seeds"
    with given("hub 1.4.0 is installed, GARDEN shows a shell in its footer and said ready, PORCH is idle with words "
               "in its input box, SHED is idle with a shell in its footer, and each had a prompt just now"):
        scene.home.step("set", "restart.wait_minutes", "0.2")
        for chat in ("GARDEN", "SHED"):
            scene.set(chat, "1 shell", ".jobs")
        scene.start("GARDEN")
        scene.set("PORCH", words, ".typed")
        scene.start("PORCH")
        scene.start("SHED")
        for chat in ("GARDEN", "PORCH", "SHED"):
            scene.prompt(chat)
        scene.install("1.4.0")
        land_claude(scene, "2.1.1")
        write_answer(scene.home, SESSIONS["GARDEN"], "ready")
    with when("the user orders a restart of both from HUB"):
        ordered = scene.restart_script("run", "--only=GARDEN,PORCH", "--caller", SESSIONS["HUB"], "--leave-caller")
        scene.settle()
    with then("the run held both and restarted neither"):
        assert ordered.returncode == 0, (ordered.stdout, ordered.stderr)
        for chat in ("GARDEN", "PORCH"):
            assert scene.record_file(chat).get("restart", {}).get("outcome") == "HELD", (chat, ordered.stdout)
            assert touched(scene, chat) == [], chat
    with when("GARDEN's shell ends, PORCH's words are erased and PORCH gets a prompt, and HUB's check runs"):
        scene.unset("GARDEN", ".jobs")
        scene.erase("PORCH", len(words))
        scene.unset("PORCH", ".typed")
        scene.prompt("PORCH")
        scene.check(545)
    with then("the check restarted both, though nobody ordered it again"):
        for chat in ("GARDEN", "PORCH"):
            assert touched(scene, chat) == ["stop", "resume"], chat
        assert len(scene.due_folders()) == 1
    with and_("SHED, with its shell, is asked and not restarted"):
        shed = "restart " + SESSIONS["SHED"]
        assert due_records(scene)[shed]["state"] == "out" and touched(scene, "SHED") == []
    with when("SHED's shell ends, HUB sends SHED its next step and closes it with chats dispose, and the check runs"):
        scene.unset("SHED", ".jobs")
        hub_sends(scene, "SHED")
        disposed = scene.home.step("chats", "dispose", SESSIONS["SHED"], check=False)
        assert disposed.returncode == 0, (disposed.stdout, disposed.stderr)
        wait_for(lambda: not scene.row("SHED"), "SHED to close")
        drop_listing(scene)
        scene.check(550)
    with then("its restart ask ended with it"):
        assert due_records(scene)[shed]["state"] == "done"
    with when("a day passes, and the check runs"):
        scene.check(DAY + 600)
    with then("no alarm names SHED"):
        assert alarm_rows(scene, "SHED") == []


def chats_with_shells(scene, with_shell, without_shell=()):
    """The task list is on, each chat in with_shell runs a shell its footer shows, every chat had a prompt just now,
    hub 1.4.0 is installed and a newer Claude Code lands. An idle chat is asked before a restart."""
    scene.home.step("on", "task_list")
    scene.home.step("set", "restart.wait_minutes", "0.2")
    scene.home.step("set", "restart.idle_without_answer", "never")
    for key in with_shell:
        own_job(scene, key, "shell-" + key.lower(), "shell", "water the beds", time.time())
        scene.set(key, "1 shell", ".jobs")
    for key in (*with_shell, *without_shell):
        scene.start(key)
        scene.prompt(key)
    scene.install("1.4.0")
    land_claude(scene, "2.1.1")


def restart_record(scene, key):
    return due_records(scene)[f"restart {SESSIONS[key]}"]


def asked_back(scene, key, minutes):
    """The restart asks that wait for the chat after the check ran at each of these minutes."""
    for minute in minutes:
        scene.check(minute)
    return restart_asks(scene, key)


def hand_out_earlier(scene, key, seconds):
    """Moves the hand-out of the chat's restart ask that many seconds into the past, in real time."""
    path = os.path.join(scene.home.state, "coordinator_periodic.json")
    data = read_json(path)
    for record in data["items"].values():
        if record["key"] == f"restart {SESSIONS[key]}":
            record["handed_at"] = time.time() - seconds
    write_json(path, data)


def test_a_held_chat_is_asked_again_once_its_shell_ends_or_its_time_passes_and_restarts_after_that_turn(scene):
    with given("GARDEN runs a shell and SHED runs none, both had a prompt, and a newer Claude Code lands"):
        chats_with_shells(scene, ["GARDEN"], ["SHED"])
    with when("HUB's check runs"):
        scene.check(5)
    with then("each is asked once in its next turn, and nothing is started"):
        for key in ("GARDEN", "SHED"):
            assert len(restart_asks(scene, key)) == 1, key
            record = restart_record(scene, key)
            assert (record["route"], record["out_at"]) == ("next_turn", START + 300), record
        assert scene.due_folders() == []

    with when("each takes the ask in its next turn and holds for two hours, and the check runs twice"):
        until, _ = clock_in(2 * 3600)
        for key, why in (("GARDEN", "the export still runs"), ("SHED", "the seed order is open")):
            scene.prompt(key)
            scene.answer(key, "hold", "--until", until, why)
    with then("neither is asked again, and no run starts"):
        assert [asked_back(scene, key, minutes) for key, minutes in (("GARDEN", (10,)), ("SHED", (15,)))] == [[], []]
        assert scene.due_folders() == []

    with when("GARDEN's shell ends, and the check runs"):
        own_job(scene, "GARDEN", "shell-garden", "shell", "water the beds", time.time(), state="done")
        scene.unset("GARDEN", ".jobs")
        scene.check(20)
    with then("the ask comes again in GARDEN's next turn, from its first time out, and SHED gets nothing"):
        assert len(restart_asks(scene, "GARDEN")) == 1
        record = restart_record(scene, "GARDEN")
        assert (record["route"], record["out_at"], record["attempt"]) == ("next_turn", START + 300, 2), record
        assert restart_asks(scene, "SHED") == []
    with and_("no copy comes at the next check, nor after GARDEN's next prompt, since its hold came before this ask"):
        assert len(asked_back(scene, "GARDEN", (25,))) == 1
        scene.prompt("GARDEN")
        assert asked_back(scene, "GARDEN", (30,)) == []

    with when("SHED's hold time passes, and the check runs"):
        change_record(scene, "SHED", lambda data: data.update(held_until=time.time() - 1))
        change_answer(scene, "SHED", lambda data: dict(data, until=time.time() - 1))
        scene.check(35)
    with then("SHED is asked once more, from its first time out, and not again at the next check"):
        assert len(restart_asks(scene, "SHED")) == 1
        assert restart_record(scene, "SHED")["out_at"] == START + 300
        assert len(asked_back(scene, "SHED", (40,))) == 1

    with when("GARDEN takes the ask and answers ready, and the check runs"):
        scene.prompt("GARDEN")
        scene.answer("GARDEN", "ready")
        scene.check(45, wait=True)
    with then("GARDEN restarts after that turn"):
        assert touched(scene, "GARDEN") == ["stop", "resume"]
        assert len(scene.due_folders()) == 1
        scene.check(50)
        assert restart_record(scene, "GARDEN")["state"] == "done"
        assert scene.home.errors() == ""


def test_a_ready_that_runs_out_while_another_run_holds_the_lock_brings_the_ask_back_once_and_the_alarm_counts_from_the_first_ask(  # noqa: E501
        scene):
    lock = os.path.join(scene.home.state, "restart", "lock")
    with given("DOCS and PORCH each run a shell, both had a prompt, and a newer Claude Code lands"):
        chats_with_shells(scene, ["DOCS", "PORCH"])
    with when("HUB's check runs"):
        scene.check(5)
    with then("each is asked once, in its next turn"):
        for key in ("DOCS", "PORCH"):
            assert len(restart_asks(scene, key)) == 1, key
            assert restart_record(scene, key)["out_at"] == START + 300

    os.makedirs(os.path.dirname(lock), exist_ok=True)
    holder = open(lock, "a")
    try:
        with when("DOCS takes the ask and answers ready while another run holds the restart lock, and the check "
                  "runs"):
            fcntl.flock(holder, fcntl.LOCK_EX)
            scene.prompt("DOCS")
            scene.answer("DOCS", "ready", "--jobs-may-stop")
            scene.check(10)
        with then("the check's run starts DOCS but ends with nothing done, and no new ask waits"):
            assert restart_record(scene, "DOCS")["route"] == "start"
            assert touched(scene, "DOCS") == [] and restart_asks(scene, "DOCS") == []

        with when("the ready is older than 15 minutes, and the check runs every 5 minutes for an hour"):
            change_answer(scene, "DOCS", lambda data: dict(data, time=time.time() - 16 * 60))
            asks = asked_back(scene, "DOCS", range(15, 66, 5))
        with then("the next turn carries the ask again once, from its first time out"):
            assert len(asks) == 1, asks
            assert restart_record(scene, "DOCS")["out_at"] == START + 300
    finally:
        holder.close()

    with when("30 minutes pass while DOCS has not taken that ask yet"):
        scene.keep_notices("DOCS")
        change_record(scene, "DOCS", lambda data: data.update(prompted=time.time() - 32 * 60))
        hand_out_earlier(scene, "DOCS", 31 * 60)
        scene.check(70)
    with then("no copy comes, since DOCS has not seen the ask"):
        assert len(restart_asks(scene, "DOCS")) == 1
    with when("DOCS takes it in its next turn and gives no answer for 30 minutes"):
        scene.prompt("DOCS")
        hand_out_earlier(scene, "DOCS", 31 * 60)
        scene.check(75)
    with then("it is asked once more, and not again at the next check"):
        assert len(restart_asks(scene, "DOCS")) == 1
        assert len(asked_back(scene, "DOCS", (80,))) == 1

    with when("PORCH answers ready in its next turn, and the user orders a restart of PORCH while it is busy"):
        scene.prompt("PORCH")
        scene.answer("PORCH", "ready")
        scene.set("PORCH", "busy")
        wait_for(lambda: scene.row("PORCH")["status"] == "busy", "PORCH to be busy")
        scene.restart_script("run", "--only", "PORCH", "--wait", "0.1")
        scene.settle()
        scene.set("PORCH", "idle")
        scene.check(85)
    with then("the run held PORCH and used its ready, so the ask comes again once, from its first time out"):
        assert (scene.record_file("PORCH").get("restart") or {}).get("outcome") == "HELD"
        assert len(restart_asks(scene, "PORCH")) == 1
        assert restart_record(scene, "PORCH")["out_at"] == START + 300
        assert len(asked_back(scene, "PORCH", (90,))) == 1

    with when("a day passes from the first ask"):
        scene.check(DAY + 4)
        before = alarm_rows(scene, "DOCS")
        scene.check(DAY + 5)
    with then("one alarm comes for each chat, a day after its first ask, not a day after the last copy"):
        assert before == []
        assert [len(alarm_rows(scene, key)) for key in ("DOCS", "PORCH")] == [1, 1], block(scene.home)["rows"]
        assert scene.home.errors() == ""


def write_run(scene, folder, stopped, results):
    """A restart run's folder with its stopped.json and result.json, as a run leaves them."""
    path = os.path.join(scene.home.state, "restart", folder)
    write_json(os.path.join(path, "stopped.json"), stopped)
    write_json(os.path.join(path, "result.json"), {"results": results})
    return path


def run_results(folder):
    return read_json(os.path.join(folder, "result.json"))["results"]


def drop_listing(scene):
    """Delete the cached chat listing, so the next check lists the chats again."""
    path = os.path.join(scene.home.state, "sessions", "listing.json")
    if os.path.exists(path):
        os.unlink(path)


def alarm_rows(scene, name):
    return [row for row in block(scene.home)["rows"] if name in row["text"]]


def down_lines(scene):
    return [line for line in restart_lines(scene) if "did not bring" in line]


def test_a_chat_the_check_left_not_back_raises_an_alarm_at_the_next_check_and_the_doctor_names_where_it_resumes(scene):
    key = f"restart {SESSIONS['PORCH']}"
    with given("hub 1.4.0 is installed, PORCH and SHED run, PORCH is busy, SHED is idle, both resumes will fail, and "
               "an old check's run left DOCS not back"):
        scene.home.env.update(HUB_RESTART_RESUME_WAIT="6", HUB_RESTART_RESUME_IDLE_WAIT="3",
                              HUB_RESTART_CLOSE_SETTLE="0.5")
        docs = f"cd /srv && claude --resume {SESSIONS['DOCS']} -n DOCS"
        old = write_run(scene, "20200101-000000-4242-due", {"DOCS": docs},
                        {"DOCS": f"NOT BACK, it did not come back. Resume it by hand: {docs}"})
        for chat in ("SHED", "PORCH"):
            scene.start(chat)
        scene.prompt("PORCH")
        scene.set("PORCH", "busy")
        wait_for(lambda: scene.row("PORCH")["status"] == "busy", "PORCH to be busy")
        for chat in ("SHED", "PORCH"):
            scene.set(chat, "", ".resume-fails")
        scene.install("1.4.0")
        land_claude(scene, "2.1.1")
    with when("the user orders a restart of SHED from HUB"):
        ordered = scene.restart_script("run", "--only=SHED", "--caller", SESSIONS["HUB"], "--leave-caller")
        scene.settle()
    with then("SHED did not come back, and that run is not one the check started"):
        stamp = "[0-9]" * 8 + "-" + "[0-9]" * 6 + "-*"
        [folder] = [path for path in glob.glob(os.path.join(scene.home.state, "restart", stamp)) if path != old]
        assert not folder.endswith("-due") and run_results(folder)["SHED"].startswith("NOT BACK"), ordered.stdout
    with when("HUB's check runs at 10:00"):
        scene.check(600)
    with then("PORCH is asked in its next turn"):
        assert len(restart_asks(scene, "PORCH")) == 1
        record = due_records(scene)[key]
        assert (record["route"], record["out_at"]) == ("next_turn", START + 600 * 60), record
    with when("PORCH goes idle and says ready, and the check runs at 10:10 without waiting for the run it starts"):
        scene.set("PORCH", "idle")
        scene.keep_notices("PORCH")
        write_answer(scene.home, SESSIONS["PORCH"], "ready")
        scene.check(610, wait=False)
    with then("while that run goes, the doctor says a restart runs now, with the report of the check's run"):
        wait_for(lambda: [line for line in restart_lines(scene) if "runs now" in line and "-due" in line],
                 "the doctor to name the check's run", 30)
    with and_("a check while the run has PORCH down keeps PORCH's first ask open"):
        wait_for(lambda: touched(scene, "PORCH") == ["stop"] and not scene.row("PORCH"), "PORCH to stop", 30)
        drop_listing(scene)
        scene.check(610, wait=False)
        assert scene.unfinished_runs(), "the run ended before the check, so the check did not see PORCH down"
        record = due_records(scene)[key]
        assert (record["state"], record["route"], record["out_at"]) == ("out", "start", START + 600 * 60), record
        scene.settle()
    with then("the run left PORCH not back in a check's run folder"):
        [due] = [path for path in scene.due_folders() if path != old]
        line = run_results(due)["PORCH"]
        assert line.startswith("NOT BACK"), line
        assert touched(scene, "PORCH") == ["stop"] and not scene.row("PORCH")
        notices = scene.notices("PORCH")
    with when("the check runs at 10:11"):
        scene.check(611)
    with then("PORCH's first ask is late now, with one alarm that says PORCH did not come back, and nothing was "
              "typed or started"):
        record = due_records(scene)[key]
        assert (record["state"], record["route"], record["out_at"], record["late_hours"]) == \
            ("late", "start", START + 600 * 60, 0.01), record
        assert record["values"]["wait"] is True and {"why", "jobs", "script"} <= record["values"].keys(), record
        assert "{" not in record["text"], record["text"]
        stopped = os.path.join(due, "stopped.json")
        command = read_json(stopped)["PORCH"]
        assert f"--resume {SESSIONS['PORCH']}" in command and f"by hand: {command}; its tab" in line, line
        assert record["result"] == fill(RESTART, "due_restart_not_back_result.md", name="PORCH", command=command)
        [row] = alarm_rows(scene, "PORCH")
        shown = row["text"][row["text"].index("⚠ ") + 2:]
        assert shown.split(", ", 1)[1].startswith("PORCH did not come back after a restart."), shown
        assert touched(scene, "PORCH") == ["stop"] and scene.due_folders() == [old, due], scene.due_folders()
        assert not scene.unfinished_runs() and scene.notices("PORCH") == notices
    with and_("an old check's run and an ordered run raise no alarm"):
        for chat in ("DOCS", "SHED"):
            assert f"restart {SESSIONS[chat]}" not in due_records(scene), chat
            assert alarm_rows(scene, chat) == [], chat
    with and_("the doctor names PORCH and the file that holds its resume command in full"):
        [down] = down_lines(scene)
        assert "stopped PORCH and" in down and "SHED" not in down and stopped in down, down
    with when("PORCH runs again and the check runs at 10:15"):
        scene.unset("PORCH", ".resume-fails")
        scene.start("PORCH")
        drop_listing(scene)
        scene.check(615)
    with then("PORCH's record is done, its alarm is gone, and the doctor no longer names it"):
        assert due_records(scene)[key]["state"] == "done", due_records(scene)[key]
        assert alarm_rows(scene, "PORCH") == []
        assert [line for line in down_lines(scene) if "PORCH" in line] == []
    with when("a later check's run brings back every chat it stopped"):
        later = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() + 2)) + "-4343-due"
        write_run(scene, later, {}, {"GARDEN": "back in its tmux pane"})
    with then("the doctor still reads the last run that left a chat not back"):
        lines = restart_lines(scene)
        assert [line for line in lines if os.path.join(due, "report.md") in line], lines
        assert [line for line in lines if later in line] == [], lines


def test_a_chat_that_exits_late_counts_as_restarted_and_one_left_not_back_after_a_late_exit_raises_the_alarm(scene):
    key = f"restart {SESSIONS['PORCH']}"
    with given("hub 1.4.0 is installed, a run waits 3 s for a chat to exit, GARDEN and PORCH each exit 4.5 s after "
               "/exit, GARDEN is idle with nothing to lose, PORCH is busy, and PORCH's resume will fail"):
        scene.home.env.update(HUB_RESTART_EXIT_WAIT="3", HUB_RESTART_RESUME_WAIT="6", HUB_RESTART_RESUME_IDLE_WAIT="3",
                              HUB_RESTART_CLOSE_SETTLE="0.5")
        for chat in ("GARDEN", "PORCH"):
            scene.start(chat)
            scene.prompt(chat)
            scene.set(chat, "4.5", ".exit-lag")
        scene.set("PORCH", "busy")
        wait_for(lambda: scene.row("PORCH")["status"] == "busy", "PORCH to be busy")
        scene.set("PORCH", "", ".resume-fails")
        scene.install("1.4.0")
    with when("Claude Code 2.1.1 lands, and the check runs at 9:05"):
        land_claude(scene, "2.1.1")
        scene.check(545)
    with then("the check's run brought GARDEN back after its late exit, recorded it as restarted, and kept its folder"):
        [garden_due] = scene.due_folders()
        assert run_results(garden_due)["GARDEN"].startswith("exited late, back"), run_results(garden_due)
        assert touched(scene, "GARDEN") == ["stop", "resume"]
        assert scene.record_file("GARDEN")["restart"]["outcome"] == "RESTARTED", scene.record_file("GARDEN")
    with when("PORCH goes idle and says ready, and the check runs at 9:10"):
        scene.set("PORCH", "idle")
        scene.keep_notices("PORCH")
        write_answer(scene.home, SESSIONS["PORCH"], "ready")
        scene.check(550)
    with then("that run left PORCH not back after its late exit, and kept its folder too"):
        [due] = [path for path in scene.due_folders() if path != garden_due]
        line = run_results(due)["PORCH"]
        assert "exited late, NOT BACK" in line, line
        assert touched(scene, "PORCH") == ["stop"] and not scene.row("PORCH")
    with when("the check runs at 9:11"):
        scene.check(551)
    with then("PORCH's ask is late, with one alarm that says PORCH did not come back"):
        record = due_records(scene)[key]
        stopped = os.path.join(due, "stopped.json")
        command = read_json(stopped)["PORCH"]
        assert (record["state"], record["result"]) == \
            ("late", fill(RESTART, "due_restart_not_back_result.md", name="PORCH", command=command)), record
        [row] = alarm_rows(scene, "PORCH")
        shown = row["text"][row["text"].index("⚠ ") + 2:]
        assert shown.split(", ", 1)[1].startswith("PORCH did not come back after a restart."), shown
    with and_("the doctor names PORCH and the file that holds its resume command"):
        [down] = down_lines(scene)
        assert "stopped PORCH and" in down and stopped in down, down

"""The release watch: a newer Claude Code on disk while older chats run, and brew_update's settings key.

Every scenario runs the real dispatcher hook, apply, the session records,
mail and the doctor. Only the outside seams are fakes: the `claude` on PATH
is a link into a temp Caskroom, Cellar or native versions folder (an upgrade
points it at a new version folder), `claude agents --json` answers from a
file the test writes, and osascript records the notification.
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import time

import pytest

from chats import FAKES, SESSIONS, Chats
from dialogs import prompt as prompt_in
from steps import and_, given, then, when
from test_restart import wait_for
from test_restart_extras import world  # noqa: F401 (world is a fixture)

CASK = "claude-code@latest"
KEY = "CLAUDE_CODE_PACKAGE_MANAGER_AUTO_UPDATE"
SHELL_SETTINGS = ("DISABLE_AUTOUPDATER", "DISABLE_UPDATES", KEY)
# GARDEN and SHED need session ids here, but other tests start them by name. So a test that runs them adds the ids
# to the shared table, and pytest takes them out after.
OWN_SESSIONS = {"GARDEN": "00000000-0000-4000-8000-0000000000b2", "SHED": "00000000-0000-4000-8000-0000000000b3"}
REFUSED = "If the restart is refused, tell the user in one line and do not try it another way."


@pytest.fixture
def garden_and_shed(monkeypatch):
    for name, session in OWN_SESSIONS.items():
        monkeypatch.setitem(SESSIONS, name, session)


# the install on disk

def cask_folder(home, version):
    return os.path.join(home.root, "opt", "homebrew", "Caskroom", CASK, version)


def formula_folder(home, version):
    return os.path.join(home.root, "opt", "homebrew", "Cellar", "claude-code", version, "bin")


def native_file(home, version):
    return os.path.join(home.root, ".local", "share", "claude", "versions", version)


def put_claude(home, binary):
    """Put a fake claude at binary and point the claude on PATH at it, as an upgrade re-points the link."""
    os.makedirs(os.path.dirname(binary), exist_ok=True)
    shutil.copy(os.path.join(FAKES, "claude_listing.py"), binary)
    os.chmod(binary, 0o755)
    link = os.path.join(home.root, "replay-bin", "claude")
    if os.path.lexists(link):
        os.unlink(link)
    os.symlink(binary, link)
    return binary


def install_cask(home, version):
    return put_claude(home, os.path.join(cask_folder(home, version), "claude"))


def no_claude(home):
    """No claude on PATH, as in the Desktop app or a CLI with a short PATH.

    The host's own claude goes too. Every PATH folder that holds one is dropped, so a host install cannot stand in."""
    replay = os.path.join(home.root, "replay-bin")
    os.unlink(os.path.join(replay, "claude"))
    home.env["PATH"] = os.pathsep.join(folder for folder in home.env["PATH"].split(os.pathsep)
                                       if folder == replay or not os.path.exists(os.path.join(folder, "claude")))
    assert shutil.which("claude", path=home.env["PATH"]) is None, home.env["PATH"]


# what the watch left behind

def release_state(home):
    path = os.path.join(home.state, "restart", "release.json")
    if not os.path.exists(path):
        return None
    with open(path) as handle:
        return json.load(handle)


def notes(home):
    folder = os.path.join(home.state, "mail")
    if not os.path.isdir(folder):
        return []
    found = []
    for name in sorted(os.listdir(folder)):
        if name.endswith(".json"):
            with open(os.path.join(folder, name)) as handle:
                found.append(json.load(handle))
    return found


def kept_notices(home, session):
    path = os.path.join(home.state, "chat_notices", session + ".jsonl")
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [json.loads(line) for line in handle if line.strip()]


def notifications(home):
    path = os.path.join(home.root, "fake-tools", "calls.jsonl")
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        calls = [json.loads(line) for line in handle if line.strip()]
    return [call for call in calls if call["tool"] == "osascript" and "display notification" in " ".join(call["args"])]


def restart_text(home, file_name, **values):
    with open(os.path.join(home.plugin, "parts", "restart", "text", file_name), encoding="utf-8") as handle:
        return " ".join(handle.read().split()).format(**values)


def prompt(chats, name, **extra):
    return chats.send(name, "UserPromptSubmit", prompt="go on", **extra)


def prompts_at_once(home, chats, names):
    """One prompt from each name, all started before any ends. Returns the processes, finished."""
    dispatch = os.path.join(home.plugin, "lib", "hub", "dispatch.py")
    started = []
    for name in names:
        process = subprocess.Popen([sys.executable, "-I", dispatch, "UserPromptSubmit"], cwd=home.work, env=home.env,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        started.append((process, json.dumps(chats.input(name, "UserPromptSubmit", prompt="go on"))))
    for process, data in started:  # every hook gets its input before any is waited on, so they race for the lock
        process.stdin.write(data)
        process.stdin.close()
    for process, _ in started:
        process.stdout.read()
        process.wait(timeout=60)
    return [process for process, _ in started]


def rows_started(chats, running, seconds_from_now):
    rows = []
    for name, chat in running.items():
        row = chats.row(name, pid=chat.pid)
        row["startedAt"] = int((time.time() + seconds_from_now) * 1000)
        rows.append(row)
    return rows


def watched_home(home):
    """hub installed, restart on with release_watch at its default, and Claude Code 2.1.345 from the cask."""
    home.install()
    home.step("on", "restart")
    install_cask(home, "2.1.345")


def name_as_installed(home):
    """installed_plugins.json names the test's own hub copy, as Claude Code does for a copy it installed."""
    with open(os.path.join(home.plugin, ".claude-plugin", "plugin.json"), encoding="utf-8") as handle:
        version = json.load(handle)["version"]
    folder = os.path.join(home.root, ".claude", "plugins")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "installed_plugins.json"), "w", encoding="utf-8") as handle:
        json.dump({"version": 2, "plugins": {"hub@hub": [{"scope": "user", "installPath": home.plugin,
                                                          "version": version}]}}, handle)


def coordinator_scene(home, chats, mail_on=True, installed=True):
    """restart and the coordinator on, LOBBY its name, 2.1.345 from the cask, and LOBBY, GARDEN and SHED running.

    With installed, Claude Code names this hub copy as installed, so the due check can move chats. Without it, the
    copy is like a --plugin-dir checkout, and the due check moves none."""
    watched_home(home)
    if installed:
        name_as_installed(home)
    home.step("on", "coordinator")
    home.step("set", "coordinator.name", "LOBBY")
    if not mail_on:
        home.step("off", "mail")
    running = {name: chats.start(name, title=name, live=True) for name in ("LOBBY", "GARDEN", "SHED")}
    chats.set_listing([chats.row(name, pid=chat.pid) for name, chat in running.items()])
    return running


@pytest.mark.parametrize("mail_on", [True, False], ids=["mail on", "mail off"])
def test_a_newer_claude_code_while_the_coordinator_runs_has_it_restart_only_itself_while_the_others_move_by_themselves(
        home, garden_and_shed, mail_on):
    chats = Chats(home)
    try:
        with given("restart is on, LOBBY is the coordinator, Claude Code 2.1.345 comes from the cask, and LOBBY, "
                   "GARDEN and SHED run"):
            coordinator_scene(home, chats, mail_on)
        with when("GARDEN takes a prompt"):
            first = prompt(chats, "GARDEN")
        with then("the first sight only records the version, with no note and no notification"):
            assert release_state(home)["seen"] == "2.1.345"
            assert not release_state(home).get("announced")
            assert notes(home) == [] and notifications(home) == []
            assert "Claude Code" not in first.context

        with when("brew puts 2.1.346 on disk, and ten prompts from GARDEN and SHED arrive at once"):
            install_cask(home, "2.1.346")
            finished = prompts_at_once(home, chats, ["GARDEN", "SHED"] * 5)
        with then("every prompt went through, and the dispatcher logged no error"):
            assert all(process.returncode == 0 for process in finished), [p.stderr.read() for p in finished]
            assert home.errors() == ""
        body = restart_text(home, "release_note_body_coordinator_many.md", version="2.1.346", count=3)
        if mail_on:
            with and_("one note for the user says hub restarts the three older chats, already read by the watch"):
                [note] = notes(home)
                assert (note["from"], note["to"], note["script"]) == ("release watch", "user", True)
                assert note["title"] == restart_text(home, "release_note_title.md", version="2.1.346")
                assert note["body"] == body
                assert note["read_at"] is not None and note["read_by"] == "release watch", note
        else:
            with and_("with mail off there is no note"):
                assert notes(home) == []
        with and_("LOBBY alone holds one notice, which has it restart only itself, and GARDEN and SHED hold none"):
            line = restart_text(home, "release_notice_coordinator_self.md", version="2.1.346")
            [notice] = kept_notices(home, SESSIONS["LOBBY"])
            assert notice["text"] == line
            assert "restart this chat alone with the restart skill" in line and "`--not-ordered`" in line
            assert REFUSED in line
            assert kept_notices(home, SESSIONS["GARDEN"]) == kept_notices(home, SESSIONS["SHED"]) == []
        with and_("the notice also goes out when LOBBY's reply ends while mail's at_stop runs, and not otherwise"):
            assert notice.get("mark") == ("at_stop" if mail_on else None), notice
        with and_("no note or notice asks the user to say restart all chats"):
            assert not [text for text in [notice["text"], *(note["body"] for note in notes(home))]
                        if 'Say "restart all chats"' in text]
        with and_("one desktop notification with the coordinator body went out, and the version is saved as "
                  "seen and announced"):
            if platform.system() == "Darwin":
                [shown] = notifications(home)
                assert body in " ".join(shown["args"]), shown
            assert (release_state(home)["seen"], release_state(home)["announced"]) == ("2.1.346", "2.1.346")

        with when("LOBBY takes its next prompt, and then another"):
            turn = prompt(chats, "LOBBY")
            again = prompt(chats, "LOBBY")
        with then("the first carries the line once, and the second carries nothing new"):
            assert turn.context.count(line) == 1, turn.context
            assert line not in again.context
            assert len(notes(home)) == (1 if mail_on else 0)
    finally:
        chats.close()


def test_while_the_check_moves_the_chats_a_coordinator_already_on_the_new_version_gets_no_line(home, garden_and_shed):
    chats = Chats(home)
    try:
        with given("restart is on, LOBBY is the coordinator, 2.1.345 comes from the cask, LOBBY, GARDEN and SHED run, "
                   "and the version is seen"):
            running = coordinator_scene(home, chats)
            prompt(chats, "GARDEN")
            assert release_state(home)["seen"] == "2.1.345"
        with when("2.1.346 lands, LOBBY started after it and GARDEN and SHED before it, and GARDEN takes a prompt"):
            install_cask(home, "2.1.346")
            lobby, garden, shed = rows_started(chats, running, 60)
            garden["startedAt"] = shed["startedAt"] = int((time.time() - 600) * 1000)
            chats.set_listing([lobby, garden, shed])
            turn = prompt(chats, "GARDEN")
        body = restart_text(home, "release_note_body_coordinator_many.md", version="2.1.346", count=2)
        with then("one note says hub restarts the two older chats, already read by the watch"):
            [note] = notes(home)
            assert note["body"] == body
            assert note["read_at"] is not None and note["read_by"] == "release watch", note
            assert release_state(home)["announced"] == "2.1.346"
        with and_("no chat holds a notice, and GARDEN's reply carries no release line"):
            assert [kept_notices(home, SESSIONS[name]) for name in ("LOBBY", "GARDEN", "SHED")] == [[], [], []]
            assert "Claude Code 2.1.346" not in turn.context
        with when("LOBBY takes a prompt"):
            lobby_turn = prompt(chats, "LOBBY")
        with then("its reply carries no release line either"):
            assert "Claude Code 2.1.346" not in lobby_turn.context
        with and_("one desktop notification with the coordinator body went out"):
            if platform.system() == "Darwin":
                [shown] = notifications(home)
                assert body in " ".join(shown["args"]), shown
    finally:
        chats.close()


def test_with_no_installed_hub_copy_the_coordinator_on_the_new_version_still_tells_the_user_to_say_restart_all_chats(
        home, garden_and_shed):
    chats = Chats(home)
    try:
        with given("restart.after_update and coordinator.upkeep are on, LOBBY is the coordinator, no installed hub "
                   "copy is named, as for a --plugin-dir checkout, LOBBY, GARDEN and SHED run, and 2.1.345 is seen"):
            running = coordinator_scene(home, chats, installed=False)
            prompt(chats, "GARDEN")
            assert release_state(home)["seen"] == "2.1.345"
        with when("2.1.346 lands, LOBBY started after it and GARDEN and SHED before it, and GARDEN takes a prompt"):
            install_cask(home, "2.1.346")
            lobby, garden, shed = rows_started(chats, running, 60)
            garden["startedAt"] = shed["startedAt"] = int((time.time() - 600) * 1000)
            chats.set_listing([lobby, garden, shed])
            prompt(chats, "GARDEN")
        with then("one note asks the user to say restart all chats to move the two older chats"):
            [note] = notes(home)
            assert note["body"] == restart_text(home, "release_note_body_many.md", version="2.1.346", count=2)
        with and_("LOBBY holds the plain line, though it already runs the new version, and GARDEN and SHED hold none"):
            line = restart_text(home, "release_notice_many.md", version="2.1.346", count=2)
            assert [notice["text"] for notice in kept_notices(home, SESSIONS["LOBBY"])] == [line]
            assert kept_notices(home, SESSIONS["GARDEN"]) == kept_notices(home, SESSIONS["SHED"]) == []
    finally:
        chats.close()


@pytest.mark.parametrize("switch", ["restart.after_update", "coordinator.upkeep"],
                         ids=["after_update off", "upkeep off"])
def test_while_nothing_moves_the_chats_by_itself_the_coordinator_alone_tells_the_user_to_say_restart_all_chats(
        home, garden_and_shed, switch):
    chats = Chats(home)
    try:
        with given(f"LOBBY is the coordinator, LOBBY, GARDEN and SHED run, {switch} is off, and 2.1.345 is seen"):
            coordinator_scene(home, chats)
            home.step("off", switch)
            prompt(chats, "GARDEN")
            assert release_state(home)["seen"] == "2.1.345"
        with when("2.1.346 lands while all three run, and GARDEN takes a prompt"):
            install_cask(home, "2.1.346")
            prompt(chats, "GARDEN")
        with then("one note asks the user to say restart all chats to move the three older chats"):
            [note] = notes(home)
            assert note["body"] == restart_text(home, "release_note_body_many.md", version="2.1.346", count=3)
            assert 'Say "restart all chats"' in note["body"]
        with and_("LOBBY alone holds the plain line, marked for the end of its reply, and GARDEN and SHED hold none"):
            line = restart_text(home, "release_notice_many.md", version="2.1.346", count=3)
            [notice] = kept_notices(home, SESSIONS["LOBBY"])
            assert (notice["text"], notice.get("mark")) == (line, "at_stop"), notice
            assert kept_notices(home, SESSIONS["GARDEN"]) == kept_notices(home, SESSIONS["SHED"]) == []
        with when("LOBBY takes its next prompt, and then another"):
            turn = prompt(chats, "LOBBY")
            again = prompt(chats, "LOBBY")
        with then("the first carries the line once, and the second carries nothing new"):
            assert turn.context.count(line) == 1, turn.context
            assert line not in again.context
    finally:
        chats.close()


def test_with_no_coordinator_every_live_chat_shows_the_line_once_and_a_second_prompt_adds_nothing(home):
    chats = Chats(home)
    try:
        with given("restart is on, 2.1.345 comes from the cask, and WEB, DOCS and API run with no coordinator chat"):
            watched_home(home)
            running = {name: chats.start(name, title=name, live=True) for name in ("WEB", "DOCS", "API")}
            chats.set_listing([chats.row(name, pid=chat.pid) for name, chat in running.items()])
            prompt(chats, "WEB")
            assert release_state(home)["seen"] == "2.1.345"
        with when("brew puts 2.1.346 on disk and WEB takes a prompt"):
            install_cask(home, "2.1.346")
            web = prompt(chats, "WEB")
        with then("WEB's own prompt carries the line at once"):
            line = restart_text(home, "release_notice_many.md", version="2.1.346", count=3)
            assert web.context.count(line) == 1, web.context
        with and_("DOCS and API each hold the same line once, so the first reader is not the only one to show it"):
            for name in ("DOCS", "API"):
                assert [notice["text"] for notice in kept_notices(home, SESSIONS[name])] == [line], name
        with and_("the note is kept for the record, already marked read, so mail's own notices stay quiet"):
            [note] = notes(home)
            assert note["read_at"] is not None and note["noticed_at"] is None
        with when("DOCS and API take a prompt, and then every chat takes another"):
            firsts = {name: prompt(chats, name) for name in ("DOCS", "API")}
            seconds = {name: prompt(chats, name) for name in ("WEB", "DOCS", "API")}
        with then("DOCS and API show the line once each, and the second prompts show nothing new"):
            for name, turn in firsts.items():
                assert turn.context.count(line) == 1, (name, turn.context)
            for name, turn in seconds.items():
                assert line not in turn.context, name
            assert len(notes(home)) == 1
            if platform.system() == "Darwin":
                assert len(notifications(home)) == 1
    finally:
        chats.close()


def test_an_error_after_the_note_is_made_still_leaves_one_note_and_later_prompts_make_no_second_one(home):
    chats = Chats(home)
    try:
        with given("restart is on, 2.1.345 comes from the cask, HUB and WEB run, and WEB's prompt saw 2.1.345"):
            watched_home(home)
            running = {name: chats.start(name, title=name, live=True) for name in ("HUB", "WEB")}
            chats.set_listing([chats.row(name, pid=chat.pid) for name, chat in running.items()])
            prompt(chats, "WEB")
            assert release_state(home)["seen"] == "2.1.345"
        with and_("HUB's notice cannot be written, because a folder sits where its notice file goes"):
            blocker = os.path.join(home.state, "chat_notices", SESSIONS["HUB"] + ".jsonl")
            os.makedirs(blocker)
        with when("brew puts 2.1.346 on disk and WEB takes a prompt"):
            install_cask(home, "2.1.346")
            first = prompt(chats, "WEB")
        with then("the prompt still goes through, the note is made, and the version is saved as announced"):
            assert "Claude Code 2.1.346" not in first.context
            assert len(notes(home)) == 1
            assert (release_state(home)["seen"], release_state(home)["announced"]) == ("2.1.346", "2.1.346")
        with and_("the desktop notification still went out"):
            if platform.system() == "Darwin":
                assert len(notifications(home)) == 1, notifications(home)
        with when("WEB takes three more prompts"):
            for _ in range(3):
                prompt(chats, "WEB")
        with then("there is still one note and one notification, so a failed notice never repeats at every prompt"):
            assert len(notes(home)) == 1, notes(home)
            if platform.system() == "Darwin":
                assert len(notifications(home)) == 1, notifications(home)
    finally:
        chats.close()


def test_with_no_coordinator_one_chat_whose_notice_cannot_be_written_does_not_cost_the_others_their_line(home):
    chats = Chats(home)
    try:
        with given("restart is on, 2.1.345 comes from the cask, WEB, DOCS and API run with no coordinator chat, and "
                   "the version is seen"):
            watched_home(home)
            running = {name: chats.start(name, title=name, live=True) for name in ("WEB", "DOCS", "API")}
            chats.set_listing([chats.row(name, pid=chat.pid) for name, chat in running.items()])
            prompt(chats, "DOCS")
            assert release_state(home)["seen"] == "2.1.345"
        with and_("WEB's notice cannot be written, because a folder sits where its notice file goes"):
            os.makedirs(os.path.join(home.state, "chat_notices", SESSIONS["WEB"] + ".jsonl"))
        with when("brew puts 2.1.346 on disk, and DOCS takes a prompt and then another"):
            install_cask(home, "2.1.346")
            turns = [prompt(chats, "DOCS"), prompt(chats, "DOCS")]
        with then("API holds the line, and DOCS shows it once over its two prompts"):
            line = restart_text(home, "release_notice_many.md", version="2.1.346", count=3)
            assert [notice["text"] for notice in kept_notices(home, SESSIONS["API"])] == [line]
            assert sum(turn.context.count(line) for turn in turns) == 1, [turn.context for turn in turns]
        with and_("one note, one desktop notification, and the version saved as announced"):
            assert len(notes(home)) == 1, notes(home)
            if platform.system() == "Darwin":
                assert len(notifications(home)) == 1, notifications(home)
            assert (release_state(home)["seen"], release_state(home)["announced"]) == ("2.1.346", "2.1.346")
    finally:
        chats.close()


def test_chats_on_the_new_version_raise_nothing_a_compacted_old_chat_counts_and_a_second_release_gives_a_second_note(
        home):
    chats = Chats(home)
    try:
        with given("restart is on, 2.1.345 comes from the cask, WEB and DOCS run, and the version is seen"):
            watched_home(home)
            running = {name: chats.start(name, title=name, live=True) for name in ("WEB", "DOCS")}
            chats.set_listing([chats.row(name, pid=chat.pid) for name, chat in running.items()])
            prompt(chats, "WEB")
        with when("2.1.346 lands and both chats started after it, as after a restart round"):
            install_cask(home, "2.1.346")
            chats.set_listing(rows_started(chats, running, 60))
            prompt(chats, "WEB")
        with then("the new version is seen, and nothing is announced"):
            assert release_state(home)["seen"] == "2.1.346" and not release_state(home).get("announced")
            assert notes(home) == []

        with when("2.1.347 lands, WEB's process is older than it, and WEB compacts, which starts a session in the old "
                  "process"):
            install_cask(home, "2.1.347")
            web_row, docs_row = rows_started(chats, running, 60)
            web_row["startedAt"] = int((time.time() - 600) * 1000)
            chats.set_listing([web_row, docs_row])
            compacted = chats.send("WEB", "SessionStart", source="compact")
        with then("the compact counts as an old chat: one note, for one older chat"):
            [note] = notes(home)
            assert note["title"] == restart_text(home, "release_note_title.md", version="2.1.347")
            assert note["body"] == restart_text(home, "release_note_body_one.md", version="2.1.347", count=1)
            assert restart_text(home, "release_notice_one.md", version="2.1.347", count=1) in compacted.context

        with when("2.1.348 lands and DOCS takes a prompt, then takes another"):
            install_cask(home, "2.1.348")
            prompt(chats, "DOCS")
            prompt(chats, "DOCS")
        with then("a second note names 2.1.348, and the repeat prompt adds none"):
            assert sorted(note["title"] for note in notes(home)) == [
                restart_text(home, "release_note_title.md", version=version) for version in ("2.1.347", "2.1.348")]
            assert release_state(home)["announced"] == "2.1.348"
    finally:
        chats.close()


def test_each_install_shape_is_read_and_one_without_a_version_stays_quiet_with_a_doctor_line(home):
    chats = Chats(home)
    watch = os.path.join(home.plugin, "parts", "restart", "release_watch.py")

    def status():
        return home.run([sys.executable, "-I", watch, "status"]).stdout.strip()

    def restart_doctor():
        lines = home.step("doctor").stdout.splitlines()
        return [line for line in lines if line.split(": ", 2)[1:2] == ["restart"]]

    try:
        with given("restart is on, and no chat has run yet"):
            watched_home(home)
        with then("the doctor names the install and says the watch has not seen a version yet"):
            assert any(line.endswith("The release watch has not seen a version yet.") and "2.1.345" in line
                       for line in restart_doctor()), restart_doctor()
        with given("WEB runs"):
            web = chats.start("WEB", title="WEB", live=True)
            chats.set_listing([chats.row("WEB", pid=web.pid)])
        for shape, binary, version, name in (
                ("cask", os.path.join(cask_folder(home, "2.1.345"), "claude"), "2.1.345", CASK),
                ("formula", os.path.join(formula_folder(home, "2.1.346"), "claude"), "2.1.346", "claude-code"),
                ("native", native_file(home, "2.1.347"), "2.1.347", "claude")):
            with when(f"claude resolves into a {shape} install of {version} and WEB takes a prompt"):
                put_claude(home, binary)
                prompt(chats, "WEB")
            with then(f"the {shape} install is read, its version is seen, and status and the doctor name it"):
                assert release_state(home)["seen"] == version
                assert status().split() == [shape, name, version], status()
                assert any(version in line for line in restart_doctor()), restart_doctor()

        with when("claude is a custom launcher outside any known install, and WEB takes a prompt"):
            seen_before = release_state(home)
            put_claude(home, os.path.join(home.root, "tools", "claude-launcher"))
            prompt(chats, "WEB")
        with then("the watch stays quiet, saves nothing, and the doctor and status say why"):
            assert release_state(home) == seen_before
            assert status().split()[0] == "none", status()
            assert any("stays off" in line for line in restart_doctor()), restart_doctor()
        with and_("no prompt failed on it"):
            assert home.errors() == ""
    finally:
        chats.close()


def test_a_failed_chat_listing_falls_back_to_live_session_records_and_never_saves_without_a_chat_set(home):
    chats = Chats(home)
    try:
        with given("restart is on, 2.1.345 comes from the cask, WEB and DOCS run, and the version is seen"):
            watched_home(home)
            running = {name: chats.start(name, title=name, live=True) for name in ("WEB", "DOCS")}
            chats.set_listing([chats.row(name, pid=chat.pid) for name, chat in running.items()])
            prompt(chats, "WEB")
            assert release_state(home)["seen"] == "2.1.345"
        with when("2.1.346 lands, the chat listing fails, both chats end, and a prompt with no session arrives"):
            install_cask(home, "2.1.346")
            chats.set_listing([], exit_code=3)
            for chat in running.values():
                chat.end()
            no_session = chats.input("WEB", "UserPromptSubmit", prompt="go on")
            no_session.pop("session_id")
            home.send("claude_code", "UserPromptSubmit", no_session)
        with then("no chat set could be read, so neither seen nor announced is saved"):
            assert release_state(home) == {"seen": "2.1.345"}
            assert notes(home) == []

        with when("API starts while the listing still fails, which starts it on the version on disk"):
            api = chats.start("API", title="API", live=True)
        with then("API's own record shows it new, so the version is seen and nothing is announced"):
            assert release_state(home)["seen"] == "2.1.346" and not release_state(home).get("announced")
        with when("2.1.347 lands, so API's process is now the older one, and a prompt with no session arrives"):
            time.sleep(1.1)  # a record's start time and a file's change time can share a second
            install_cask(home, "2.1.347")
            home.send("claude_code", "UserPromptSubmit", no_session)
        with then("the live record stands in for the listing: one note, and API holds the line"):
            [note] = notes(home)
            assert note["title"] == restart_text(home, "release_note_title.md", version="2.1.347")
            line = restart_text(home, "release_notice_one.md", version="2.1.347", count=1)
            assert [notice["text"] for notice in kept_notices(home, SESSIONS["API"])] == [line]
            assert release_state(home)["announced"] == "2.1.347"
        api.end()
    finally:
        chats.close()


def test_an_empty_chat_listing_that_was_read_saves_the_version_so_later_hooks_stay_on_the_quick_path(home):
    chats = Chats(home)
    try:
        with given("restart is on, 2.1.345 comes from the cask, WEB runs, and the version is seen"):
            watched_home(home)
            web = chats.start("WEB", title="WEB", live=True)
            chats.set_listing([chats.row("WEB", pid=web.pid)])
            prompt(chats, "WEB")
            assert release_state(home)["seen"] == "2.1.345"
        with when("2.1.346 lands, WEB ends, the chat listing answers with no chats, and a prompt with no session "
                  "arrives"):
            install_cask(home, "2.1.346")
            web.end()
            chats.set_listing([])
            no_session = chats.input("WEB", "UserPromptSubmit", prompt="go on")
            no_session.pop("session_id")
            home.send("claude_code", "UserPromptSubmit", no_session)
        with then("the listing was read, so 2.1.346 is saved as seen, with nothing announced and no note"):
            assert release_state(home) == {"seen": "2.1.346"}, release_state(home)
            assert notes(home) == [] and notifications(home) == []
            assert home.errors() == ""
    finally:
        chats.close()


def test_a_brew_user_gets_claude_codes_own_upgrade_turned_on_and_every_way_out_puts_their_settings_back(home):
    settings_path = os.path.join(home.root, ".claude", "settings.json")

    def settings():
        with open(settings_path) as handle:
            return json.load(handle)

    def write_settings(data):
        with open(settings_path, "w") as handle:
            json.dump(data, handle, indent=2)

    def apply():
        return home.step("apply").stdout

    def drop_user_entry(part):
        data = home.settings()
        data["flags"].pop(part, None)
        home.write_json(home.user_file, data)

    for name in SHELL_SETTINGS:
        home.env.pop(name, None)
    with given("hub is installed while claude is not a brew install, and settings.json holds keys in its own order"):
        home.install()
        home.switch_on()  # hub.json exists, as after setup, so apply may turn a part off
        before = settings()
        write_settings(dict({"zeta": 1}, **before, alpha=2))
        assert "env" not in settings()
    with when("claude resolves into the cask, but the shell already sets the key to 0"):
        install_cask(home, "2.1.345")
        home.env[KEY] = "0"
        stood_down = apply()
    with then("brew_update goes off with one line, and settings.json gains nothing"):
        assert "brew_update is now off" in stood_down, stood_down
        assert "env" not in settings()
    with when("the user's choice is cleared, and DISABLE_AUTOUPDATER is set instead"):
        home.env.pop(KEY)
        drop_user_entry("brew_update")
        home.env["DISABLE_AUTOUPDATER"] = "1"
        stood_down = apply()
    with then("brew_update goes off again with the line that names DISABLE_AUTOUPDATER"):
        assert "DISABLE_AUTOUPDATER is set, so brew_update is now off" in stood_down, stood_down
        assert "env" not in settings()

    with when("the user's choice is cleared again, the variable is unset, and apply runs"):
        home.env.pop("DISABLE_AUTOUPDATER")
        drop_user_entry("brew_update")
        written = apply()
    with then("the key is written at the end of settings.json, with the opt-out line and an update-summary entry"):
        assert settings()["env"] == {KEY: "1"}
        assert list(settings()) == ["zeta", *before, "alpha", "env"]
        assert 'turn off brew_update' in written, written
        summary = home.state_file("update-summary.json")["changes"]
        assert [change["id"] for change in summary].count("brew_update") == 1
    with and_("a second apply writes nothing new and prints no second opt-out line"):
        assert "turn off brew_update" not in apply()
        assert settings()["env"] == {KEY: "1"}

    with when("claude moves to a native install"):
        put_claude(home, native_file(home, "2.1.345"))
        apply()
    with then("the key goes, and so does the env object hub made"):
        assert "env" not in settings()
    with when("claude is back on the cask, and then is not on PATH at all"):
        install_cask(home, "2.1.345")
        apply()
        assert settings()["env"] == {KEY: "1"}
        no_claude(home)
        apply()
    with then("a missing claude changes nothing, so the key does not flap"):
        assert settings()["env"] == {KEY: "1"}

    with when("the user says turn off brew_update"):
        install_cask(home, "2.1.345")
        home.step("off", "brew_update")
    with then("the key and the env object go"):
        assert "env" not in settings()
    with when("the user turns it on again"):
        home.step("on", "brew_update")
    with then("the key is back"):
        assert settings()["env"] == {KEY: "1"}

    with when("the user sets the key to 0 by hand, and apply runs"):
        data = settings()
        data["env"][KEY] = "0"
        write_settings(data)
        pinned = apply()
    with then("brew_update goes off, pinned, and the user's 0 stays"):
        assert "brew_update is now off" in pinned, pinned
        assert settings()["env"] == {KEY: "0"}
        assert home.settings()["flags"]["brew_update"]["value"] == "off"

    with when("the user turns it on again over their 0"):
        home.step("on", "brew_update")
        assert settings()["env"] == {KEY: "1"}
    with and_("settings.json stops parsing, and apply runs"):
        with open(settings_path) as handle:
            good = handle.read()
        with open(settings_path, "w") as handle:
            handle.write("{ not json")
        unreadable = apply()
    with then("the file stays as it is, with one line for the brew key that names it"):
        with open(settings_path) as handle:
            assert handle.read() == "{ not json"
        brew_lines = [line for line in unreadable.splitlines() if f"env.{KEY}" in line]
        assert len(brew_lines) == 1 and settings_path in brew_lines[0], unreadable
    with when("the file parses again, and hub is uninstalled"):
        with open(settings_path, "w") as handle:
            handle.write(good)
        home.step("uninstall")
    with then("the user's earlier 0 is back"):
        assert settings()["env"] == {KEY: "0"}


def test_a_restart_that_leaves_or_holds_a_chat_on_the_old_version_still_gets_a_notice_after_the_round(world):  # noqa: F811
    home = world.home
    link = os.path.join(home.root, "replay-bin", "claude")

    def install_native(version):
        """Claude Code at version from the native installer, with the claude on PATH pointed at it."""
        binary = native_file(home, version)
        os.makedirs(os.path.dirname(binary), exist_ok=True)
        shutil.copy(os.path.join(FAKES, "claude_restart.py"), binary)
        os.chmod(binary, 0o755)
        os.unlink(link)
        os.symlink(binary, link)

    hang = os.path.join(world.chats, "update-hangs")
    with given("Claude Code 2.1.319 runs WEB, API and DOCS. WEB gave no answer, API and DOCS answered ready, and API "
               "has an open question, and every chat is asked first"):
        home.step("set", "restart.idle_without_answer", "never")
        install_native("2.1.319")
        for name in ("WEB", "API", "DOCS"):
            world.start(name, "tmux")
        for name in ("API", "DOCS"):
            world.answer(name, "ready")
        world.status("API", "waiting")
        assert release_state(home)["seen"] == "2.1.319"
    with when("a restart round upgrades to 2.1.320 and brings DOCS back"):
        open(hang, "w").close()
        begun = world.begin("--upgrade", "--wait", "0.1")
        wait_for(lambda: [line for line in world.events() if line["event"] == "upgrade"], "the upgrade")
        install_native("2.1.320")
        os.unlink(hang)
        _started, report, results = world.finish(begun)
    with then("DOCS is back on the new version, WEB was left and API was held, and nothing was announced on the way"):
        assert "Claude Code upgrade: 2.1.319 -> 2.1.320" in report, report
        assert results["DOCS"] == "back" and results["API"].startswith("HELD"), results
        assert results["WEB"] == "it did not answer ready", results
        assert notes(home) == []
    with when("DOCS takes its next prompt, and one more"):
        wait_for(lambda: world.record("DOCS"), "DOCS's new record")
        first = prompt_in(home, "Go on.", session=SESSIONS["DOCS"]).context
        second = prompt_in(home, "Go on.", session=SESSIONS["DOCS"]).context
    with then("it says once that the two chats still run an older version, and the version counts as seen"):
        line = restart_text(home, "release_notice_many.md", version="2.1.320", count=2)
        assert line in first, (first, release_state(home))
        assert line not in second
        assert (release_state(home)["seen"], release_state(home)["announced"]) == ("2.1.320", "2.1.320")

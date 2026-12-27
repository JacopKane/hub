"""A new chat starts in a folder Claude Code already trusts, so no trust window comes up for anyone to press.

SHED coordinates. Claude Code's trust record is a fake .claude.json in the
test home, written the way Claude Code writes it, with made-up folders. hub
only reads it. `chats folder` names the first folder of the ones it tries
that the record trusts. Given folders, it tries only those. Given none, it
tries the calling chat's start folder, then the start folders of the other
live chats.
"""
import json
import os
import re

import pytest

from chats import Chats
from conftest import DASH, PLUGIN
from steps import and_, given, then, when

SHED = "00000000-0000-4000-8000-0000000000d1"
SENSOR = "00000000-0000-4000-8000-0000000000d2"
SKILL = os.path.join(PLUGIN, "parts", "coordinator", "skill", "SKILL.md")


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def folder_of(home, *names):
    path = os.path.realpath(os.path.join(home.root, "work", *names))
    os.makedirs(path, exist_ok=True)
    return path


def git_repo(home, *names):
    path = folder_of(home, *names)
    home.git("init", "-q", path)
    home.git("-C", path, "commit", "-q", "--allow-empty", "-m", "Start")
    return path


def trust(home, *folders):
    """Claude Code's record of trusted folders, as it writes it in .claude.json."""
    path = os.path.join(home.root, ".claude.json")
    data = {}
    if os.path.exists(path):
        with open(path) as handle:
            data = json.load(handle)
    projects = data.setdefault("projects", {})
    for folder in folders:
        projects.setdefault(folder, {})["hasTrustDialogAccepted"] = True
    with open(path, "w") as handle:
        json.dump(data, handle, indent=2)
    with open(path, "rb") as handle:
        return handle.read()


def record_bytes(home):
    with open(os.path.join(home.root, ".claude.json"), "rb") as handle:
        return handle.read()


def started_in(home, folder, session):
    """A transcript that says the chat started in folder, filed the way Claude Code files it."""
    projects = os.path.join(home.root, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", folder))
    os.makedirs(projects, exist_ok=True)
    with open(os.path.join(projects, session + ".jsonl"), "w") as handle:
        handle.write(json.dumps({"type": "user", "sessionId": session, "cwd": folder,
                                 "message": {"role": "user", "content": "hello"}}) + "\n")


def chat_folder(home, *folders, session=None, cwd=None):
    if session:
        home.env["CLAUDE_CODE_SESSION_ID"] = session
    try:
        return home.step("chats", "folder", *folders, cwd=cwd, check=False)
    finally:
        home.env.pop("CLAUDE_CODE_SESSION_ID", None)


def test_a_new_chat_starts_only_in_a_folder_claude_code_trusts(home, chats):
    with given("SHED coordinates, the shop repo and the garden folder are trusted, and a scratch folder is not"):
        home.install()
        home.step("set", "coordinator.name", "SHED")
        shop = git_repo(home, "shop")
        garden = folder_of(home, "garden")
        scratch = folder_of(home, "scratch")
        sensor = folder_of(home, "garden", "sensor")
        nested = git_repo(home, "garden", "sensor-firmware")
        worktree = os.path.realpath(os.path.join(home.root, "work", "shop-fix"))
        home.git("-C", shop, "worktree", "add", "-q", worktree)
        record = trust(home, shop, garden, home.root)
    with when("SHED asks for a folder and gives the scratch folder, then a folder inside the shop repo"):
        inside = folder_of(home, "shop", "src")
        found = chat_folder(home, scratch, inside)
    with then("it prints the folder inside the shop repo, since trusting a repo covers all of it"):
        assert found.returncode == 0 and found.stdout == inside + "\n"
    with when("SHED gives a worktree of the shop repo"):
        found = chat_folder(home, worktree)
    with then("it prints the worktree, since Claude Code keys a worktree by its main checkout"):
        assert found.returncode == 0 and found.stdout == worktree + "\n"
    with when("SHED gives the home folder, a git repo inside the trusted garden folder, then a plain folder in it"):
        found = chat_folder(home, home.root, nested, sensor)
    with then("it skips home and the nested repo, since hub counts only a repo's own root, and prints the plain one"):
        assert found.returncode == 0 and found.stdout == sensor + "\n"
    with when("SHED gives no folder and started in the garden folder"):
        started_in(home, garden, SHED)
        found = chat_folder(home, session=SHED)
    with then("it prints the garden folder"):
        assert found.returncode == 0 and found.stdout == garden + "\n"
    with when("SHED runs in the home folder, and the garden sensor job's chat runs live in the shop repo"):
        started_in(home, home.root, SHED)
        os.remove(os.path.join(home.root, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", garden),
                               SHED + ".jsonl"))
        started_in(home, shop, SENSOR)
        chats.set_listing([chats.row("SENSOR", pid=os.getpid(), session=SENSOR)])
        found = chat_folder(home, scratch, session=SHED)
    with then("it tries only the scratch folder SHED named, so it prints nothing, says so in one line and fails"):
        assert found.returncode != 0 and found.stdout == ""
        line = found.stderr
        assert line.endswith("\n") and "\n" not in line[:-1] and "trust" in line
    with when("SHED gives an empty folder name, as an unset variable would, while it runs in the shop repo"):
        found = chat_folder(home, "", session=SHED, cwd=shop)
    with then("it does not read the empty name as the folder it runs in, so it prints nothing and fails"):
        assert found.returncode != 0 and found.stdout == ""
    with when("SHED gives no folder"):
        found = chat_folder(home, session=SHED)
    with then("it passes home, where SHED started, and prints the shop repo the live chat started in"):
        assert found.returncode == 0 and found.stdout == shop + "\n"
    with when("SHED gives no folder and no live chat runs in a trusted folder"):
        chats.set_listing([])
        found = chat_folder(home, session=SHED)
    with then("it prints nothing to cd into, says so in one line and fails"):
        assert found.returncode != 0 and found.stdout == ""
        line = found.stderr
        assert line.endswith("\n") and "\n" not in line[:-1] and "trust" in line
    with and_("Claude Code's trust record is never written"):
        assert record_bytes(home) == record


def test_with_no_folder_given_only_a_live_chat_counts_even_when_the_listing_fails(home, chats):
    with given("SHED coordinates from the home folder, and only the shop repo is trusted"):
        home.install()
        home.step("set", "coordinator.name", "SHED")
        shop = git_repo(home, "shop")
        record = trust(home, shop)
        started_in(home, home.root, SHED)
    with when("the garden sensor job ran as a background chat in the shop repo and ended, and SHED gives no folder"):
        started_in(home, shop, SENSOR)
        chats.set_listing([chats.row("SENSOR", kind="background", session=SENSOR)])
        found = chat_folder(home, session=SHED)
    with then("it skips the ended chat, whose row has no pid, so it prints nothing, says so in one line and fails"):
        assert found.returncode != 0 and found.stdout == ""
        line = found.stderr
        assert line.endswith("\n") and "\n" not in line[:-1] and "trust" in line
    with when("the pump job runs live as a background chat started in the shop repo"):
        pump = chats.start("PUMP", live=True)
        started_in(home, shop, pump.session)
        chats.set_listing([chats.row("PUMP", pid=pump.pid, kind="background", session=pump.session)])
        found = chat_folder(home, session=SHED)
    with then("it prints the shop repo"):
        assert found.returncode == 0 and found.stdout == shop + "\n"
    with when("the pump job's process stops, GARDEN runs live from the shop repo, and the chat listing fails"):
        pump.end()
        garden = chats.start("GARDEN", live=True)
        started_in(home, shop, garden.session)
        chats.set_listing([], exit_code=1)
        found = chat_folder(home, session=SHED)
    with then("it prints the shop repo from hub's own record of GARDEN"):
        assert found.returncode == 0 and found.stdout == shop + "\n"
    with when("GARDEN's process stops too, so hub's records of both chats name a process that no longer runs"):
        garden.end()
        found = chat_folder(home, session=SHED)
    with then("no live chat is left in a trusted folder, so it prints nothing, says so in one line and fails"):
        assert found.returncode != 0 and found.stdout == ""
        line = found.stderr
        assert line.endswith("\n") and "\n" not in line[:-1] and "trust" in line
    with and_("Claude Code's trust record is never written"):
        assert record_bytes(home) == record


def test_the_coordinator_starts_a_new_topic_chat_in_a_trusted_folder():
    with when("the coordinator's rule for a long new topic is read"):
        with open(SKILL, encoding="utf-8") as handle:
            line = next(text for text in handle if "A long new topic gets its own chat" in text)
    with then("the coordinator runs chats folder in its own Bash call first, so it sees when the step fails"):
        assert "first run `{{step}} chats folder <project folder>` in the coordinator's own Bash call" in line
    with and_("only then starts the chat in a new tab or pane, in the folder the step printed"):
        assert "start the chat in a new tab or pane with `cd '<printed folder>' && claude -n <NAME>`" in line
    with and_("it passes the project folder for a project topic, and no folder for a topic with no project"):
        assert "Pass the project folder when the topic belongs to a project." in line
        assert "For a topic with no project, give no folder, and the step uses a trusted folder that a" in line
    with and_("it says never to start one in a scratch or temp folder, and why"):
        assert "Never start it in a new scratch or temp folder" in line and "trust window" in line
    with and_("it has no em dash"):
        assert DASH not in line

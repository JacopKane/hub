"""Two Claude Code settings folders share one hub, and an apply in one keeps the other's links.

LOBBY's chats use ~/.claude. GARDEN's chats use a second folder through
CLAUDE_CONFIG_DIR, with their own plugin copy, as Claude Code keeps one per
settings folder. hub's settings, state and link record are shared. An apply
makes and removes links only in the folder of the chat that runs it, and
keeps the other folder's links and their record. A link of the other folder
drops out of the record, quietly, only when that whole folder is gone.
"""
import contextlib
import json
import os
import shutil

from steps import and_, given, then, when
from test_start_text_and_links import agent_link, applies, read, session_start


# helpers

def garden(home):
    """GARDEN's settings folder and its own plugin copy, made from LOBBY's."""
    folder = os.path.join(home.root, "garden-claude")
    plugin = os.path.join(home.root, "garden-plugin-copy", "hub")
    os.makedirs(folder)
    shutil.copytree(home.plugin, plugin, ignore=shutil.ignore_patterns("__pycache__"))
    return folder, plugin


@contextlib.contextmanager
def in_garden(home, folder, plugin, named=None):
    """Run the steps inside as a GARDEN chat does: its settings folder, named as given, and its plugin copy."""
    lobby_plugin = home.plugin
    home.env["CLAUDE_CONFIG_DIR"], home.plugin = named or folder, plugin
    try:
        yield
    finally:
        del home.env["CLAUDE_CONFIG_DIR"]
        home.plugin = lobby_plugin


def garden_agent(folder, part):
    return os.path.join(folder, "agents", f"hub-{part}.md")


def recorded(home):
    return {entry["path"]: entry for entry in home.state_file("links.json")["links"]}


def folder_links(home, folder):
    """{path: target} of every recorded link in one settings folder."""
    return {path: entry["target"] for path, entry in recorded(home).items()
            if path.startswith(folder + os.sep)}


def set_up_in_lobby(home):
    """hub set up in LOBBY, with builder on and one of its rules off, so builder's link points at a built copy."""
    home.switch_on("builder")
    home.install()
    home.step("off", "builder.instructions.test_first")
    lobby = os.path.join(home.root, ".claude")
    links = folder_links(home, lobby)
    assert agent_link(home, "scout") in links and agent_link(home, "builder") in links
    assert links[agent_link(home, "builder")].startswith(home.state + os.sep)
    return links


# scenarios

def test_an_apply_in_a_second_settings_folder_keeps_the_first_folders_links_and_each_folders_hooks_stay_quiet(home):
    with given("hub set up in LOBBY, and a GARDEN settings folder with its own plugin copy"):
        lobby = set_up_in_lobby(home)
        folder, plugin = garden(home)
    with when("a GARDEN chat runs an apply"):
        with in_garden(home, folder, plugin):
            home.step("apply")
    with then("LOBBY's links are still there as hub made them, with their record, and GARDEN has its own"):
        for path, target in lobby.items():
            assert os.readlink(path) == target, path
        assert folder_links(home, os.path.join(home.root, ".claude")) == lobby
        assert os.readlink(garden_agent(folder, "scout")).startswith(plugin + os.sep)
        assert garden_agent(folder, "scout") in recorded(home)
    with when("the user turns builder off in a GARDEN chat"):
        with in_garden(home, folder, plugin):
            home.step("off", "builder")
    with then("GARDEN's builder link is gone, and LOBBY's still opens its built copy"):
        assert not os.path.lexists(garden_agent(folder, "builder"))
        assert os.path.exists(agent_link(home, "builder"))
        assert read(agent_link(home, "builder"))
    with when("two chats start in LOBBY, and then two in GARDEN"):
        before_lobby = applies(home)
        session_start(home)
        first_lobby = applies(home)
        session_start(home)
        second_lobby = applies(home)
        with in_garden(home, folder, plugin):
            session_start(home)
            first_garden = applies(home)
            session_start(home)
            second_garden = applies(home)
    with then("the first chat in each folder applies once, LOBBY's builder link is gone, and the second applies nothing"):
        assert first_lobby - before_lobby == 1 and first_garden - second_lobby == 1
        assert not os.path.lexists(agent_link(home, "builder"))
        assert second_lobby == first_lobby
        assert second_garden == first_garden
    with when("GARDEN's scout link breaks, and the user runs hub doctor in LOBBY"):
        os.unlink(garden_agent(folder, "scout"))
        os.symlink(os.path.join(home.root, "gone.md"), garden_agent(folder, "scout"))
        report = json.loads(home.step("doctor", "--json").stdout)
    with then("the doctor names the link and says to apply hub's settings from a GARDEN chat"):
        [line] = [problem["text"] for problem in report["problems"]
                  if problem["kind"] == "broken_link" and garden_agent(folder, "scout") in problem["text"]]
        assert f"In a chat that uses {folder}, say \"apply hub's settings\"" in line, line


def test_deleting_the_settings_folder_that_applied_last_turns_no_part_off(home):
    with given("hub set up in LOBBY, and an apply in a GARDEN settings folder with its own plugin copy"):
        lobby = set_up_in_lobby(home)
        folder, plugin = garden(home)
        with in_garden(home, folder, plugin):
            home.step("apply")
        assert folder_links(home, folder)
        settings_before, history_before = read(home.user_file), len(home.history())
    with when("the user deletes the GARDEN folder, and a LOBBY chat runs an apply"):
        shutil.rmtree(folder)
        printed = home.step("apply").stdout
    with then("hub's settings are as they were, and no line says a link was deleted"):
        assert read(home.user_file) == settings_before
        assert len(home.history()) == history_before
        assert "was deleted" not in printed, printed
    with and_("the record names no GARDEN path, and LOBBY's links are still there"):
        assert not folder_links(home, folder)
        for path, target in lobby.items():
            assert os.readlink(path) == target, path


def test_a_folder_named_with_a_trailing_slash_owns_its_links_and_a_link_deleted_there_waits_for_its_own_apply(home):
    with given("hub set up in LOBBY, and GARDEN named with a trailing slash, with its own plugin copy"):
        set_up_in_lobby(home)
        folder, plugin = garden(home)
        named = folder + os.sep
        with in_garden(home, folder, plugin, named):
            home.step("apply")
        assert os.path.islink(garden_agent(folder, "scout")) and os.path.islink(garden_agent(folder, "builder"))
    with when("the user turns scout off in that GARDEN chat"):
        with in_garden(home, folder, plugin, named):
            home.step("off", "scout")
    with then("GARDEN's scout link is gone, and so is its record"):
        assert not os.path.lexists(garden_agent(folder, "scout"))
        assert garden_agent(folder, "scout") not in recorded(home)
    with when("the user deletes GARDEN's builder link, and a LOBBY chat runs an apply"):
        os.unlink(garden_agent(folder, "builder"))
        printed = home.step("apply").stdout
    with then("LOBBY says nothing about it and turns nothing off, and the record keeps the link"):
        assert garden_agent(folder, "builder") not in printed, printed
        assert home.settings()["flags"]["builder"] == {"by": "user", "value": "on"}
        assert garden_agent(folder, "builder") in recorded(home)
    with when("a GARDEN chat runs an apply"):
        with in_garden(home, folder, plugin, named):
            printed = home.step("apply").stdout
    with then("builder is off, pinned as the user's choice, with one line that names the link"):
        assert home.settings()["flags"]["builder"] == {"by": "user", "value": "off"}
        assert any(garden_agent(folder, "builder") in line and 'Say "turn on builder"' in line
                   for line in printed.splitlines()), printed
        assert not os.path.lexists(garden_agent(folder, "builder"))
        assert json.dumps(recorded(home)).count(garden_agent(folder, "builder")) == 0

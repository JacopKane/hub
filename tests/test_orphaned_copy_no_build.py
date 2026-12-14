"""A chat that still runs an old plugin copy never builds over the files.

After a plugin update, Claude Code leaves the old copy in its cache and writes
.orphaned_at into it, while chats started before the update keep running its
hooks. Every scenario runs the real step and hooks as processes in a temporary
HOME, with two copies in the cache layout Claude Code uses.

Nor does a chat on any copy that was installed before hub's uninstall bring hub
back. A reinstall does, and Claude Code writes every file of the copy anew for it,
also when the version is the same.
"""
import json
import os
import shutil
import sys

from conftest import PLUGIN, load_fixture
from steps import and_, given, then, when

OLD_VERSION = "0.20.65"
OLD_LINE = "A line only the old copy has."


# helpers

def cache_copy(home, version):
    return os.path.join(home.root, ".claude", "plugins", "cache", "hub", "hub", version)


def new_version():
    with open(os.path.join(PLUGIN, ".claude-plugin", "plugin.json")) as handle:
        return json.load(handle)["version"]


def put_old_copy(home):
    """Copy the plugin as an older version whose skill and agent texts carry one extra line."""
    old = cache_copy(home, OLD_VERSION)
    shutil.copytree(PLUGIN, old, ignore=shutil.ignore_patterns("__pycache__"))
    manifest = os.path.join(old, ".claude-plugin", "plugin.json")
    with open(manifest) as handle:
        data = json.load(handle)
    home.write_json(manifest, dict(data, version=OLD_VERSION))
    for part in os.listdir(os.path.join(old, "parts")):
        for name in (os.path.join("skill", "SKILL.md"), "agent.md"):
            path = os.path.join(old, "parts", part, name)
            if os.path.isfile(path):
                with open(path, "a") as handle:
                    handle.write("\n" + OLD_LINE + "\n")
    return old


def put_new_copy(home, version=None):
    new = cache_copy(home, version or new_version())
    shutil.copytree(PLUGIN, new, ignore=shutil.ignore_patterns("__pycache__"))
    return new


def mark_orphaned(copy):
    """What Claude Code writes into the old copy when an update replaces it."""
    with open(os.path.join(copy, ".orphaned_at"), "w") as handle:
        handle.write("1765370777000")


def from_copy(home, copy):
    home.plugin = copy
    return home


def tool_call_and_session_start(home):
    """One tool call and one session start in a chat that runs home.plugin's hooks."""
    tool_call = home.hook("claude_code", "PreToolUse", "ls")
    start = load_fixture("claude_code", "SessionStart.json")
    start["cwd"] = home.work
    home.send("claude_code", "SessionStart", start)
    return tool_call


def linked_and_built(home):
    """Every hub link in ~/.claude with its target, and every built file with its text."""
    found = {}
    folders = [os.path.join(home.root, ".claude", name) for name in ("skills", "agents", "output-styles")]
    folders.append(os.path.join(home.state, "built"))
    for folder in folders:
        for root, folder_names, file_names in os.walk(folder):
            for name in folder_names + file_names:
                path = os.path.join(root, name)
                if os.path.islink(path):
                    found[path] = ("link", os.readlink(path))
                elif os.path.isfile(path):
                    with open(path) as handle:
                        found[path] = ("file", handle.read())
    return found


def texts_of(found):
    return "".join(value for kind, value in found.values() if kind == "file")


def after_uninstall(home):
    """What hub could bring back: its links and built files, the user's Claude Code settings and hub's state."""
    with open(os.path.join(home.root, ".claude", "settings.json")) as handle:
        return linked_and_built(home), json.load(handle), sorted(os.listdir(home.state))


def is_out_when_the_mark_goes_after_the_read(home, copy):
    """What a hook of the copy finds while another hook that started with it removes the uninstall mark."""
    code = ("import os, sys; sys.path.insert(0, sys.argv[1]); from hub import files, uninstall\n"
            "mark, read = files.state_path(uninstall.MARK), files.read_json\n"
            "def read_then_lose(path, missing=None):\n"
            "    data = read(path, missing)\n"
            "    if path == mark:\n"
            "        os.rename(mark, mark + '.aside')\n"
            "    return data\n"
            "files.read_json = read_then_lose\n"
            "print(uninstall.is_out())\n"
            "os.rename(mark + '.aside', mark)\n")
    return home.run([sys.executable, "-I", "-c", code, os.path.join(copy, "lib")]).stdout.strip()


def builder_agent(home):
    return os.path.join(home.root, ".claude", "agents", "hub-builder.md")


# scenarios

def test_an_orphaned_copy_leaves_the_links_and_built_files_as_they_are_and_its_hooks_still_work(home):
    with given("a chat that runs an old plugin copy, which built every link and copy, with builder off"):
        old = put_old_copy(home)
        from_copy(home, old).step("off", "builder")
        old_built = linked_and_built(home)
        assert OLD_LINE in texts_of(old_built)
    with and_("an update put a new copy next to it, and Claude Code marked the old one orphaned"):
        new = put_new_copy(home)
        mark_orphaned(old)
    with when("the user turns builder on by hand, and the old copy's chat makes a tool call and starts a session first"):
        home.switch_on("builder")
        tool_call = tool_call_and_session_start(from_copy(home, old))
    with then("its hooks still run, and the files stay as they were, since no live copy has built yet"):
        assert tool_call.ran
        assert linked_and_built(home) == old_built
        assert not os.path.lexists(builder_agent(home))
    with when("a chat on the new copy makes a tool call"):
        tool_call_and_session_start(from_copy(home, new))
        new_built = linked_and_built(home)
    with then("the new copy builds every link and copy from its own files, with builder on"):
        assert OLD_LINE not in texts_of(new_built)
        assert os.path.lexists(builder_agent(home))
        for path, (kind, target) in new_built.items():
            if kind == "link" and not target.startswith(home.state + os.sep):
                assert target.startswith(new + os.sep), (path, target)
    with when("the old copy's chat makes more tool calls and starts more sessions"):
        for _ in range(3):
            tool_call = tool_call_and_session_start(from_copy(home, old))
    with then("every link and built file is still exactly as the new copy left it"):
        assert tool_call.ran
        assert linked_and_built(home) == new_built
    with when("the old copy's step runs apply"):
        from_copy(home, old).step("apply")
    with then("it changes nothing, and the new copy's next tool call finds nothing to rebuild"):
        assert linked_and_built(home) == new_built
        tool_call_and_session_start(from_copy(home, new))
        assert linked_and_built(home) == new_built


def test_after_an_uninstall_no_chat_on_an_earlier_copy_brings_hub_back_and_a_reinstall_does(home):
    users_settings = {"outputStyle": "Explanatory"}
    out = ({}, users_settings, ["uninstalled.json"])
    with given("chats on an old and on the current copy, after an update, with hub built by the current one"):
        home.write_json(os.path.join(home.root, ".claude", "settings.json"), users_settings)
        home.write_json(home.user_file, {"version": 1, "flags": {}})
        old, current = put_old_copy(home), put_new_copy(home)
        mark_orphaned(old)
        tool_call_and_session_start(from_copy(home, current))
        links, settings, _state = after_uninstall(home)
        assert links and settings["remoteControlAtStartup"] is True
    with when("the user asks the chat on the old copy to uninstall hub"):
        from_copy(home, old).step("uninstall")
        assert after_uninstall(home) == out
    with then("tool calls, starts and an apply in both chats bring nothing back and write no state"):
        for copy in (current, old):
            tool_call_and_session_start(from_copy(home, copy))
            slot = json.dumps({"session_id": "s1", "cwd": home.work})
            home.run([sys.executable, "-I", os.path.join(copy, "lib", "hub", "slot_hook.py"), "1"], stdin=slot)
            assert "uninstalled" in home.step("apply").stdout
            assert after_uninstall(home) == out, copy
    with when("the user installs the same version again, so its folder is written anew"):
        shutil.rmtree(current)
        put_new_copy(home)
    with then("a hook that read the mark just before another hook removed it does not take hub for uninstalled"):
        assert is_out_when_the_mark_goes_after_the_read(home, current) == "False"
        tool_call_and_session_start(from_copy(home, current))
    with and_("hub is back, and the uninstall mark is gone"):
        links, settings, state = after_uninstall(home)
        assert links and settings["remoteControlAtStartup"] is True
        assert "uninstalled.json" not in state
    with when("the user uninstalls in the chat on the current copy"):
        from_copy(home, current).step("uninstall")
        mark_orphaned(current)
    with then("the chat on the old copy brings nothing back either"):
        tool_call_and_session_start(from_copy(home, old))
        assert after_uninstall(home) == out
    with when("the user installs a newer version"):
        newer = put_new_copy(home, "99.0.0")
        tool_call_and_session_start(from_copy(home, newer))
    with then("hub is back, and its links point into the newer copy"):
        links, _settings, state = after_uninstall(home)
        assert [target for kind, target in links.values() if kind == "link" and target.startswith(newer + os.sep)]
        assert "uninstalled.json" not in state


def test_a_checkout_outside_the_plugin_cache_still_runs_after_an_uninstall_of_the_installed_hub(home):
    with given("an installed hub, and an older checkout that a chat loads with --plugin-dir"):
        checkout = os.path.join(home.root, "work", "hub-checkout")
        shutil.copytree(PLUGIN, checkout, ignore=shutil.ignore_patterns("__pycache__"))
        installed = put_new_copy(home)
        tool_call_and_session_start(from_copy(home, installed))
    with when("the user uninstalls hub, and then starts a chat on the checkout"):
        home.step("uninstall")
        tool_call_and_session_start(from_copy(home, checkout))
    with then("hub runs from the checkout, since no reinstall would ever write it anew"):
        assert "uninstalled.json" not in os.listdir(home.state)
        assert [target for kind, target in linked_and_built(home).values()
                if kind == "link" and target.startswith(checkout + os.sep)]

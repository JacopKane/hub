"""Slice 2: an apply that stops partway leaves a record that the next apply and uninstall follow.

The stop is real. The process ends where hub makes the folder for its first
skill link, after it made its agent links. A folder hub can only not write to
is no stop. hub then goes on without the links in it.
"""
import hashlib
import json
import os
import shutil

from conftest import PLUGIN
from steps import and_, given, then, when
from test_start_text_and_links import agent_link, hub_entries, read

USER_TEXT = "my notes, not a folder\n"
OLD_TEXT = "a file an older hub wrote\n"


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def skills_folder(home):
    return os.path.join(home.root, ".claude", "skills")


def first_skill(home):
    """The coordinator skill's link, the first skill in tree order that a new user has on."""
    return os.path.join(skills_folder(home), "hub-coordinator")


def install_with_a_blocked_skills_folder(home):
    """Install while ~/.claude/skills is the user's plain file, and the apply ends there. Returns the ended apply."""
    blocker = skills_folder(home)
    os.makedirs(os.path.dirname(blocker))
    with open(blocker, "w") as handle:
        handle.write(USER_TEXT)
    os.makedirs(home.config)
    # The tuner is the first agent part in tree order. With it off and builder on, which a new user has off,
    # builder is the first link apply makes.
    home.write_json(home.user_file, {"version": 1, "flags": {"tuner": {"value": "off", "by": "user"},
                                                            "builder": {"value": "on", "by": "user"}}})
    shutil.copytree(PLUGIN, home.plugin, ignore=shutil.ignore_patterns("__pycache__"))
    stop = os.path.join(home.root, "stop-at-skills")
    os.makedirs(stop)
    with open(os.path.join(stop, "sitecustomize.py"), "w") as handle:
        handle.write(
            "import os\n"
            "real_makedirs = os.makedirs\n"
            "def makedirs(path, *args, **kwargs):\n"
            f"    if str(path) == {blocker!r}:\n"
            "        os._exit(1)\n"
            "    return real_makedirs(path, *args, **kwargs)\n"
            "os.makedirs = makedirs\n")
    home.env["PYTHONPATH"] = stop
    try:
        return home.step("apply", check=False)
    finally:
        del home.env["PYTHONPATH"]


def recorded(home):
    path = os.path.join(home.state, "links.json")
    return [entry["path"] for entry in home.state_file("links.json")["links"]] if os.path.exists(path) else []


def test_apply_that_stops_between_two_links_is_finished_by_the_next_apply(home):
    blocker = skills_folder(home)
    with given("apply stopped after it made the agent links and before it made the first skill link"):
        failed = install_with_a_blocked_skills_folder(home)
        assert failed.returncode != 0
        assert os.path.islink(agent_link(home, "builder")) and os.path.islink(agent_link(home, "scout"))
        assert not os.path.lexists(first_skill(home))
    with then("every link apply made is in the record"):
        assert {agent_link(home, "builder"), agent_link(home, "scout")} <= set(recorded(home))
    with when("the user moves the plain file away and apply runs again"):
        moved = os.path.join(home.root, "my-notes.txt")
        os.rename(blocker, moved)
        result = home.step("apply")
    with then("apply finishes every link, and says no path is in its way"):
        assert "is not a file hub made" not in result.stdout
        assert "changed since hub made it" not in result.stdout
        for path in (agent_link(home, "builder"), agent_link(home, "scout")):
            assert os.readlink(path).startswith(home.plugin + os.sep)
        # The coordinator skill names hub's step command, so its link points at hub's built copy.
        assert os.readlink(first_skill(home)) == os.path.join(home.state, "built", "skills", "hub-coordinator")
        assert set(hub_entries(home)) <= set(recorded(home))
    with and_("the record holds no step left half done"):
        assert not [entry for entry in home.state_file("links.json")["links"] if "state" in entry]
        assert read(moved) == USER_TEXT
    with when('the user runs "hub uninstall"'):
        home.step("uninstall")
    with then("every hub link and copy is gone"):
        assert hub_entries(home) == []


def test_uninstall_right_after_a_stopped_apply_removes_the_link_hub_made(home):
    blocker = skills_folder(home)
    with given("apply stopped after it made the builder link"):
        assert install_with_a_blocked_skills_folder(home).returncode != 0
        assert os.path.islink(agent_link(home, "builder"))
    with when('the user runs "hub uninstall"'):
        home.step("uninstall")
    with then("the builder link is gone, and the user's plain file is unchanged"):
        assert not os.path.lexists(agent_link(home, "builder"))
        assert hub_entries(home) == []
        assert read(blocker) == USER_TEXT


def test_a_users_file_or_link_at_a_path_a_stopped_apply_planned_is_never_touched(home):
    blocker = skills_folder(home)
    mine = os.path.join(home.root, "my-agents", "builder.md")
    their_skill = os.path.join(first_skill(home), "SKILL.md")
    with given("apply stopped after it made the builder link, before it made the coordinator skill link"):
        assert install_with_a_blocked_skills_folder(home).returncode != 0
        assert os.path.islink(agent_link(home, "builder"))
    with and_("the user puts a skills folder with their own hub-coordinator skill where hub's link was planned"):
        os.unlink(blocker)
        os.makedirs(first_skill(home))
        with open(their_skill, "w") as handle:
            handle.write(USER_TEXT)
    with and_("the user replaces the builder link hub made with a link of their own"):
        os.makedirs(os.path.dirname(mine))
        with open(mine, "w") as handle:
            handle.write("---\nname: builder\ndescription: mine\n---\n\nMine.\n")
        os.unlink(agent_link(home, "builder"))
        os.symlink(mine, agent_link(home, "builder"))
    with when("apply runs again"):
        result = home.step("apply")
    with then("hub finishes its other links and leaves both of the user's paths, one line for each"):
        assert os.readlink(agent_link(home, "scout")).startswith(home.plugin + os.sep)
        for path in (agent_link(home, "builder"), first_skill(home)):
            assert len([line for line in result.stdout.splitlines() if path in line]) == 1
            assert path not in recorded(home)
        assert os.readlink(agent_link(home, "builder")) == mine
        assert not os.path.islink(first_skill(home)) and read(their_skill) == USER_TEXT
    with when('the user runs "hub uninstall"'):
        home.step("uninstall")
    with then("hub's own links are gone, and the user's link and skill are unchanged"):
        assert not os.path.lexists(agent_link(home, "scout"))
        assert os.readlink(agent_link(home, "builder")) == mine
        assert read(their_skill) == USER_TEXT


def test_a_link_of_the_users_in_a_folder_an_older_hub_made_is_never_written_through_or_removed(home):
    # hub 0.20.7 and older recorded a whole folder it made, the Cursor plugin folder. The next apply removes
    # only the recorded files that are still hub's, so a link the user put there must stop it.
    old_folder = os.path.join(home.root, ".cursor", "plugins", "local", "hub")
    hooks_link = os.path.join(old_folder, "cursor", "hooks.json")
    manifest_link = os.path.join(old_folder, ".cursor-plugin")
    theirs = os.path.join(home.root, "my-plugin", "hooks.json")
    their_folder = os.path.join(home.root, "my-plugin", "plugin-folder")
    with given("hub is installed, and its record holds a folder an older hub made with two files in it"):
        home.install()
        record = home.state_file("links.json")
        home.write_json(os.path.join(home.state, "links.json"), dict(record, links=record["links"] + [
            {"path": old_folder, "part": "cursor_link", "kind": "cursor_plugin", "type": "folder",
             "files": {os.path.join("cursor", "hooks.json"): sha(OLD_TEXT),
                       os.path.join(".cursor-plugin", "plugin.json"): sha(OLD_TEXT)}}]))
    with and_("the user put a link to their file where hooks.json was, and a link to their empty folder where "
              "the manifest folder was"):
        os.makedirs(os.path.join(old_folder, "cursor"))
        os.makedirs(their_folder)
        with open(theirs, "w") as handle:
            handle.write(USER_TEXT)
        os.symlink(theirs, hooks_link)
        os.symlink(their_folder, manifest_link)
    with when("apply runs twice"):
        first = home.step("apply")
        second = home.step("apply")
    with then("the user's files are unchanged and both links still point where they did"):
        assert read(theirs) == USER_TEXT
        assert os.listdir(their_folder) == []
        assert os.readlink(hooks_link) == theirs
        assert os.readlink(manifest_link) == their_folder
    with and_("the first apply names the folder it left in one line, and drops it from the record"):
        assert len([line for line in first.stdout.splitlines() if "hub left" in line and old_folder in line]) == 1
        assert old_folder not in recorded(home)
        assert old_folder not in second.stdout
    with when('the user runs "hub uninstall"'):
        home.step("uninstall")
    with then("the user's links and files are still unchanged"):
        assert read(theirs) == USER_TEXT
        assert os.readlink(hooks_link) == theirs
        assert os.readlink(manifest_link) == their_folder
        assert os.listdir(their_folder) == []


def test_the_record_marks_a_step_before_a_stop_can_leave_it_half_done(home):
    side = os.path.join(home.root, "record-at-the-stop.json")
    crash = os.path.join(home.root, "crash")
    with given("apply stopped while it made the coordinator skill link"):
        assert install_with_a_blocked_skills_folder(home).returncode != 0
    with then("the record held the planned mark for that link at the stop"):
        entries = {entry["path"]: entry for entry in home.state_file("links.json")["links"]}
        assert entries[first_skill(home)].get("state") == "planned"
    with given("hub is installed with scout on, in a home where removing scout's link stops"):
        os.unlink(skills_folder(home))
        home.step("apply")
        assert os.path.islink(agent_link(home, "scout"))
        os.makedirs(crash)
        with open(os.path.join(crash, "sitecustomize.py"), "w") as handle:
            handle.write(
                "import os, shutil\n"
                "real_unlink = os.unlink\n"
                "def unlink(path, *args, **kwargs):\n"
                f"    if str(path).endswith('hub-scout.md') and os.path.islink(path):\n"
                f"        shutil.copy({os.path.join(home.state, 'links.json')!r}, {side!r})\n"
                "        os._exit(1)\n"
                "    return real_unlink(path, *args, **kwargs)\n"
                "os.unlink = unlink\n")
        home.env["PYTHONPATH"] = crash
    with when("the user turns scout off and the removal stops"):
        assert home.step("off", "scout", check=False).returncode != 0
    with then("the record held the removing mark for scout's link at the stop"):
        with open(side) as handle:
            held = {entry["path"]: entry for entry in json.load(handle)["links"]}
        assert held[agent_link(home, "scout")].get("state") == "removing"
    with when("apply runs again without the stop"):
        del home.env["PYTHONPATH"]
        home.step("apply")
    with then("scout's link is gone and the record holds no half done step"):
        assert not os.path.lexists(agent_link(home, "scout"))
        assert not [entry for entry in home.state_file("links.json")["links"] if "state" in entry]


def test_a_folder_hub_can_not_write_to_stops_only_the_links_in_it(home):
    folder = skills_folder(home)

    def two_calls():
        """Send two calls, and return whether the guard refused both and how many applies they started."""
        applies = os.path.join(home.state, "applies.jsonl")
        before = len(read(applies).splitlines()) if os.path.exists(applies) else 0
        refused = [home.hook("claude_code", "PreToolUse", "echo REFUSE_ME").refused for _call in range(2)]
        return refused, len(read(applies).splitlines()) - before

    def doctor_lines(path):
        return [problem["text"] for problem in json.loads(home.step("doctor", "--json").stdout)["problems"]
                if path in problem["text"]]

    with given("a ~/.claude/skills that hub can not write to, and the user's settings from before"):
        os.makedirs(folder)
        os.chmod(folder, 0o555)
        home.write_json(home.user_file, {"version": 1, "flags": {}})
    try:
        with when("hub installs"):
            home.install(demo_refusal=True)
        with then("the agents are there, the guard refuses, and no later call applies again"):
            assert os.path.islink(agent_link(home, "scout"))
            assert two_calls() == ([True, True], 0)
            assert first_skill(home) not in recorded(home)
        with and_("the doctor and an apply name the link hub could not make, and what to do"):
            for lines in (doctor_lines(first_skill(home)),
                          [line for line in home.step("apply").stdout.splitlines() if first_skill(home) in line]):
                assert len(lines) == 1 and "could not write" in lines[0] and "apply hub's settings" in lines[0], lines
        with when("the folder is fixed and hub applies"):
            os.chmod(folder, 0o755)
            home.step("apply")
        with then("the skill links are there and the doctor no longer names them"):
            assert os.path.islink(first_skill(home)) and doctor_lines(first_skill(home)) == []
        with when("the folder is read-only again, and an update moves the plugin"):
            plain = next(path for path in hub_entries(home) if os.path.dirname(path) == folder
                         and os.readlink(path).startswith(home.plugin + os.sep))
            old_target = os.readlink(plain)
            os.chmod(folder, 0o555)
            updated = os.path.join(home.root, "plugin-copy", "hub-updated")
            os.rename(home.plugin, updated)
            home.plugin = updated
        with then("the first call applies once, the guard still refuses, and the old link stays in the record"):
            assert two_calls() == ([True, True], 1)
            assert os.readlink(plain) == old_target and plain in recorded(home)
            assert os.readlink(agent_link(home, "scout")).startswith(updated + os.sep)
            assert len([line for line in doctor_lines(plain) if "could not write" in line]) == 1
        with when("the user turns the coordinator off there"):
            printed = home.step("off", "coordinator").stdout
        with then("the answer says which link stays, and no later call applies again"):
            assert f"could not remove {first_skill(home)}" in printed, printed
            assert os.path.islink(first_skill(home)) and two_calls() == ([True, True], 0)
        with when("the folder is fixed and hub applies"):
            os.chmod(folder, 0o755)
            home.step("apply")
        with then("the coordinator's link is gone, and the others point at the new copy"):
            assert not os.path.lexists(first_skill(home))
            assert os.readlink(plain).startswith(updated + os.sep)
            assert not [entry for entry in home.state_file("links.json")["links"] if "not_written_by" in entry]
        with when("the folder is read-only once more, and the user uninstalls hub"):
            os.chmod(folder, 0o555)
            printed = home.step("uninstall").stdout
        with then("the uninstall goes through and names each link that stays"):
            assert not os.path.lexists(agent_link(home, "scout"))
            left = hub_entries(home)
            assert plain in left and all(f"hub could not remove {path}" in printed for path in left), printed
            assert os.listdir(home.state) == ["uninstalled.json"]
    finally:
        os.chmod(folder, 0o755)

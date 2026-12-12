"""Every part starts on, also in a hub that updates, unless its manifest says why not.

A part or a switch that starts off names the reason in off_because. A part
that starts on runs for every user who did not turn it off, so an update
never leaves it waiting in an offer.
"""
import json
import os
import re
import shutil
import sys

from chats import Chats
from conftest import PLUGIN, REPO, TOOL_CALL_MARKERS, Home
from steps import and_, given, then, when
from test_never_offered import offered_ids

PART = "state_files"
AGENTS = ("builder", "critic", "planner", "researcher", "reviewer", "worker")
OFF = {"by": "user", "value": "off"}
DEFAULTS = "import sys; sys.path.insert(0, sys.argv[1]); from hub import tree; " \
           "import json; print(json.dumps([[node.id, node.data] for node in tree.load(sys.argv[2]).nodes.values() " \
           "if node.type in ('switch', 'mode') and node.kind != 'group']))"


def switches(home):
    """(id, manifest data) of every part and switch that ships."""
    arguments = [os.path.join(PLUGIN, "lib"), os.path.join(PLUGIN, "parts")]
    return json.loads(home.run([sys.executable, "-I", "-c", DEFAULTS, *arguments]).stdout)


def without_a_reason(nodes):
    return [flag_id for flag_id, data in nodes
            if data.get("default", "on" if "." in flag_id else "off") != "on" and not data.get("off_because", "").strip()]


def test_a_part_or_switch_that_starts_off_names_its_reason(home):
    with given("every part and switch that ships"):
        nodes = switches(home)
    with then("each one that starts off says why in off_because"):
        assert without_a_reason(nodes) == []
    with and_("no part that starts on still holds a reason"):
        assert [flag_id for flag_id, data in nodes
                if data.get("default", "on") == "on" and "off_because" in data] == []
    with and_("the check finds a new part that starts off, or names no default, with no reason"):
        assert without_a_reason([["new_part", {"default": "off"}], ["other_part", {}],
                                 ["new_part.child", {"default": "off", "off_because": " "}]]) \
            == ["new_part", "other_part", "new_part.child"]
    with and_("the README says the same as the manifest about how each part starts"):
        with open(os.path.join(REPO, "README.md"), encoding="utf-8") as handle:
            rows = dict(re.findall(r"^\| (\w+) \|.*\| (on|off) \| [^|]+ \|$", handle.read(), re.MULTILINE))
        starts = {flag_id: data.get("default", "off") for flag_id, data in nodes if "." not in flag_id}
        assert {part: rows.get(part) for part in starts} == starts


def write_findings(home):
    """A chat writes a new findings file into the project's Claude folder."""
    chats = Chats(home)
    try:
        chats.start("WEB")
        folder = os.path.dirname(chats.input("WEB", "PreToolUse")["transcript_path"])
        return chats.tool("WEB", "Write", {"file_path": os.path.join(folder, "findings.md"), "content": "x\n"})
    finally:
        chats.close()


def starts_off(part):
    part["default"] = "off"


def make_new(home):
    """seen.json as an apply before the part shipped left it."""
    seen = home.state_file("seen.json")
    home.write_json(os.path.join(home.state, "seen.json"), {
        "parts": [part for part in seen["parts"] if part != PART],
        "nodes": [node for node in seen["nodes"] if not node.startswith(f"{PART}.")]})


def ship_this_version(home, part=PART):
    shutil.copy(os.path.join(PLUGIN, "parts", part, "part.json"), os.path.join(home.plugin, "parts", part, "part.json"))


def test_an_update_turns_the_part_on_for_everyone_who_did_not_turn_it_off(tmp_path):
    with given("five hubs. One never had the part, one has it waiting in an offer, one has it off by the old "
               "default, one said no to the offer, and one turned it off after using it"):
        homes = {name: Home(tmp_path / name) for name in ("never_had", "offered", "never_chose", "said_no", "turned_off")}
        for name, home in homes.items():
            home.install()
            home.edit_manifest(PART, starts_off)
            if name != "never_chose":
                make_new(home)
            if name != "never_had":
                home.step("apply")
        assert offered_ids(homes["offered"]) == [PART] and offered_ids(homes["never_chose"]) == []
        homes["said_no"].step_from_mod("no", PART)
        homes["turned_off"].step_from_mod("on", PART)
        homes["turned_off"].step_from_mod("off", PART)
        for name in ("said_no", "turned_off"):
            assert homes[name].settings()["flags"][PART] == OFF
    with when("each hub updates to this version, and a chat writes a findings file with no other step"):
        for home in homes.values():
            ship_this_version(home)
        calls = {name: write_findings(home) for name, home in homes.items()}
    with then("the part runs by its default and refuses the file in the first three"):
        for name in ("never_had", "offered", "never_chose"):
            record = homes[name].show()["flags"][PART]
            assert calls[name].refused and record["runs"] and record["by"] == "default", name
    with and_("the two users who turned it off keep it off, and their file is written"):
        for name in ("said_no", "turned_off"):
            assert calls[name].ran and not homes[name].show()["flags"][PART]["runs"], name
            assert homes[name].settings()["flags"][PART] == OFF, name
    with and_("no hub offers it"):
        assert [name for name, home in homes.items() if offered_ids(home)] == []


def step_in_tool_call(home, *args, cwd=None):
    """The step as Claude runs it when the user asks in plain words, so hub notes the change as the model's."""
    marker = dict.fromkeys(TOOL_CALL_MARKERS, "claude_code_agent")
    home.env.update(marker)
    try:
        return home.step(*args, cwd=cwd)
    finally:
        for name in marker:
            del home.env[name]


def as_an_earlier_hub_left_it(home, part, path=None):
    """An earlier hub stored no "off" that equalled the default, so only its history held it."""
    path = path or home.user_file
    with open(path) as handle:
        data = json.load(handle)
    data["flags"].pop(part, None)
    home.write_json(path, data)
    home.step("apply")
    if path == home.user_file:
        record = home.show("--all")["flags"][part]
        assert (record["by"], record["set"] if "set" in record else record["value"]) == ("default", "off")


def test_an_off_that_an_earlier_hub_kept_only_in_its_history_stays_off_after_the_update(tmp_path):
    part = "knowledge_only"
    with given("five hubs where the part started off. Claude switched it off, undid an on, the tuner switched it "
               "off, Claude switched it off and then on again, and nobody touched it"):
        names = ("asked_claude", "undid_an_on", "tuner", "on_again", "never_chose")
        homes = {name: Home(tmp_path / name) for name in names}
        for home in homes.values():
            home.install()
            home.edit_manifest(part, starts_off)
            home.step("apply")
        for name in ("asked_claude", "undid_an_on", "on_again"):
            step_in_tool_call(homes[name], "on", part)
        for name in ("asked_claude", "on_again"):
            step_in_tool_call(homes[name], "off", part)
        step_in_tool_call(homes["undid_an_on"], "undo")
        homes["tuner"].set_by("model", part, "on")
        homes["tuner"].set_by("tuner", part, "off")
        for name in ("asked_claude", "undid_an_on", "tuner"):
            as_an_earlier_hub_left_it(homes[name], part)
        step_in_tool_call(homes["on_again"], "on", part)
    with when("each hub updates to the version where the part starts on"):
        for home in homes.values():
            ship_this_version(home, part)
            home.step("apply")
    with then("it stays off in the first three, stored with who switched it off"):
        for name, by in (("asked_claude", "model"), ("undid_an_on", "model"), ("tuner", "tuner")):
            assert not homes[name].show("--all")["flags"][part]["runs"], name
            assert homes[name].settings()["flags"][part] == {"by": by, "value": "off"}, name
    with and_("it runs where the newest change is an on, and where nobody switched it"):
        for name in ("on_again", "never_chose"):
            assert homes[name].show("--all")["flags"][part]["runs"], name
    with when("the user takes the off out of the settings file, and apply runs twice"):
        home = homes["asked_claude"]
        data = home.settings()
        del data["flags"][part]
        home.write_json(home.user_file, data)
        home.step("apply")
        home.step("apply")
    with then("hub does not put it back"):
        assert part not in home.settings()["flags"] and home.show("--all")["flags"][part]["runs"]


def off_in_two_repos(home, part):
    """A hub where the part started off, and Claude switched it off in two repos. Returns {repo: settings file}."""
    home.install()
    home.edit_manifest(part, starts_off)
    home.step("apply")
    paths = {}
    for scope, name in (("project", "hub.json"), ("local", "hub.local.json")):
        repo = os.path.join(home.root, scope + "-repo")
        os.makedirs(repo)
        home.git("init", "-q", cwd=repo)
        step_in_tool_call(home, "off", part, "--scope", scope, cwd=repo)
        paths[repo] = os.path.join(repo, ".hub", name)
        as_an_earlier_hub_left_it(home, part, paths[repo])
    return paths


def test_an_off_for_one_repo_stays_off_there_after_the_update(home):
    part = "knowledge_only"
    with given("a hub where the part started off, and Claude switched it off for one repo in its project file and "
               "for another in its local file"):
        paths = off_in_two_repos(home, part)
    with when("the hub updates to the version where the part starts on"):
        ship_this_version(home, part)
        home.step("apply")
    with then("the part stays off in both repos, and runs elsewhere"):
        for repo, path in paths.items():
            shown = json.loads(home.step("show", "--json", "--all", cwd=repo).stdout)
            with open(path) as handle:
                assert json.load(handle)["flags"][part] == {"by": "model", "value": "off"}, repo
            assert not shown["flags"][part]["runs"], repo
        assert home.show("--all")["flags"][part]["runs"]


def test_an_off_for_a_repo_that_is_missing_or_broken_at_the_update_is_stored_once_the_repo_is_back(home):
    part = "knowledge_only"
    with given("a hub where the part started off and Claude switched it off for two repos. Then one repo sits on a "
               "drive that is not there, and the file of the other is gone or broken"):
        paths = off_in_two_repos(home, part)
        (gone, _), (broken, broken_file) = paths.items()
        away = gone + "-away"
        os.rename(gone, away)
        with open(broken_file) as handle:
            whole = handle.read()
    with when("the hub updates to the version where the part starts on, and applies with that file gone, as on "
              "another branch, and then broken in several ways"):
        ship_this_version(home, part)
        os.remove(broken_file)
        home.step("apply")
        left = [not os.path.exists(broken_file)]
        for text in ("{", '{"flags": null}', '{"version": "one"}',
                     json.dumps({"flags": {part: {"by": ["model"], "value": "off"}}})):
            with open(broken_file, "w") as handle:
                handle.write(text)
            home.step("apply")
            with open(broken_file) as handle:
                left.append(handle.read() == text)
    with then("hub runs each time, and leaves the file as it is"):
        assert home.show("--all")["flags"][part]["runs"]
        assert left == [True] * 5
    with when("both repos are back as they were, and hub applies"):
        os.rename(away, gone)
        with open(broken_file, "w") as handle:
            handle.write(whole)
        home.step("apply")
    with then("the part is off in both"):
        assert [holds(path, part) for path in paths.values()] == [{"by": "model", "value": "off"}] * 2
    with when("the user takes both entries out by hand, and hub applies"):
        for path in paths.values():
            take_out(home, path, part)
        home.step("apply")
    with then("hub puts neither back"):
        assert [holds(path, part) for path in paths.values()] == [None, None]


def at(home, clock):
    """Set hub's clock to a time on one fixed day."""
    home.env["HUB_TEST_NOW"] = f"2026-01-05T{clock}Z"


def off_in_a_chat_on_the_earlier_copy(home, part, path=None, repo=None, stored=False):
    """What a chat that still runs the earlier hub leaves when Claude turns a part off there.

    That hub leaves out an "off" that equals its own default. It builds nothing, and clears the signature."""
    path = path or home.user_file
    data = {"flags": {}}
    if os.path.exists(path):
        with open(path) as handle:
            data = json.load(handle)
    data["flags"].pop(part, None)
    if stored:
        data["flags"][part] = {"by": "model", "value": "off"}
    home.write_json(path, data)
    line = {"id": os.urandom(6).hex(), "time": home.env["HUB_TEST_NOW"], "flag": part, "old": "on", "new": "off",
            "scope": "local" if repo else "user", "by": "model", "door": "step", "reason": ""}
    with open(os.path.join(home.state, "history.jsonl"), "a") as handle:
        handle.write(json.dumps({**line, "repo": repo} if repo else line) + "\n")
    home.write_json(os.path.join(home.state, "resolved.json"), dict(home.state_file("resolved.json"), signature=None))


def take_out(home, path, part):
    """The user takes a part's entry out of a settings file by hand."""
    with open(path) as handle:
        data = json.load(handle)
    del data["flags"][part]
    home.write_json(path, data)


def holds(path, part):
    with open(path) as handle:
        return json.load(handle)["flags"].get(part)


def test_an_off_from_a_chat_that_still_runs_the_earlier_copy_stays_off(home):
    part, pinned, by_claude = "knowledge_only", "chat_names", {"by": "model", "value": "off"}
    with given("a hub that has updated. knowledge_only runs by its default, the user switched chat_names on, and two "
               "repos have no hub file"):
        at(home, "09:00:00")
        home.install()
        home.step_from_mod("on", pinned)
        repos = [os.path.join(home.root, name) for name in ("first-repo", "second-repo")]
        for repo in repos:
            os.makedirs(repo)
            home.git("init", "-q", cwd=repo)
        in_first, in_second = [os.path.join(repo, ".hub", "hub.local.json") for repo in repos]
    with when("Claude turns both parts off in a chat on the earlier copy, in the second of the last apply, and hub "
              "applies"):
        off_in_a_chat_on_the_earlier_copy(home, part)
        off_in_a_chat_on_the_earlier_copy(home, pinned)
        at(home, "09:05:00")
        home.step("apply")
    with then("both are off, stored as Claude's"):
        assert [holds(home.user_file, name) for name in (part, pinned)] == [by_claude, by_claude]
        flags = home.show("--all")["flags"]
        assert not flags[part]["runs"] and not flags[pinned]["runs"]
    with when("Claude turns a part that is off already off once more in that chat, and hub applies"):
        at(home, "09:07:00")
        off_in_a_chat_on_the_earlier_copy(home, part)
        assert holds(home.user_file, part) is None
        at(home, "09:08:00")
        home.step("apply")
    with then("it is still off"):
        assert holds(home.user_file, part) == by_claude
        assert not home.show("--all")["flags"][part]["runs"]
    with when("the user takes one entry out by hand, and that chat turns the part off for one repo only"):
        take_out(home, home.user_file, part)
        at(home, "09:10:00")
        home.step("apply")
        at(home, "09:15:00")
        off_in_a_chat_on_the_earlier_copy(home, part, in_first, repos[0])
        at(home, "09:20:00")
        home.step("apply")
    with then("the part runs again, and is off in that repo"):
        assert holds(home.user_file, part) is None and home.show("--all")["flags"][part]["runs"]
        assert holds(in_first, part) == by_claude
    with when("Claude turns it off for the other repo in a chat on this copy, and the user takes out both entries"):
        step_in_tool_call(home, "off", part, "--scope", "local", cwd=repos[1])
        assert holds(in_second, part) == by_claude
        for path in (in_first, in_second):
            take_out(home, path, part)
        for clock in ("09:25:00", "09:30:00"):
            at(home, clock)
            home.step("apply")
    with then("hub puts neither back"):
        assert [holds(path, part) for path in (in_first, in_second)] == [None, None]


def test_an_entry_taken_out_by_hand_stays_out_when_everything_happens_in_one_second(home):
    part, by_claude = "knowledge_only", {"by": "model", "value": "off"}
    with given("a hub whose clock stands still, where the user turned a part off"):
        at(home, "09:00:00")
        home.install()
        home.step_from_mod("off", part)
    with when("the user takes the entry out by hand, and hub applies twice"):
        take_out(home, home.user_file, part)
        home.step("apply")
        home.step("apply")
    with then("the part runs, and hub does not put the entry back"):
        assert holds(home.user_file, part) is None
        assert home.show("--all")["flags"][part]["runs"]
    with when("in the same second Claude turns it off in a chat on the earlier copy, and hub applies"):
        off_in_a_chat_on_the_earlier_copy(home, part)
        home.step("apply")
    with then("it is off, stored as Claude's"):
        assert holds(home.user_file, part) == by_claude
    with when("the user takes the entry out again, and hub applies twice"):
        take_out(home, home.user_file, part)
        home.step("apply")
        home.step("apply")
    with then("it stays out"):
        assert holds(home.user_file, part) is None
    with when("the last apply named no change, as an earlier hub leaves it, and Claude turns the part off later"):
        resolved = home.state_file("resolved.json")
        del resolved["last_change"]
        home.write_json(os.path.join(home.state, "resolved.json"), resolved)
        at(home, "09:05:00")
        off_in_a_chat_on_the_earlier_copy(home, part)
        home.step("apply")
    with then("the time tells that it came after, so it is off"):
        assert holds(home.user_file, part) == by_claude


def test_an_off_only_the_history_holds_survives_a_damaged_line_and_a_missing_resolved_file(tmp_path):
    part = "knowledge_only"
    with given("two hubs where the part started off, and only the history holds that Claude switched it off"):
        homes = {name: Home(tmp_path / name) for name in ("damaged_line", "no_resolved_file")}
        for home in homes.values():
            home.install()
            home.edit_manifest(part, starts_off)
            home.step("apply")
            step_in_tool_call(home, "on", part)
            step_in_tool_call(home, "off", part)
            as_an_earlier_hub_left_it(home, part)
    with given("the history of one ends in a line cut off inside a letter, and the other has no resolved.json"):
        with open(os.path.join(homes["damaged_line"].state, "history.jsonl"), "ab") as handle:
            handle.write('{"by": "user", "flag": "knowledge_only", "reason": "\u00fc'.encode()[:-1])
        os.unlink(os.path.join(homes["no_resolved_file"].state, "resolved.json"))
    with when("both update"):
        for home in homes.values():
            ship_this_version(home, part)
        applies = {name: home.step("apply", check=False).returncode for name, home in homes.items()}
    with then("each apply works, and the part stays off"):
        assert applies == {"damaged_line": 0, "no_resolved_file": 0}
        for name, home in homes.items():
            assert not home.show("--all")["flags"][part]["runs"], name
            assert holds(home.user_file, part) == {"by": "model", "value": "off"}, name
    with and_("the hub with the damaged line still lists its changes and shows its screen"):
        listed = json.loads(homes["damaged_line"].step("history", "--json").stdout)["changes"]
        assert [change["flag"] for change in listed] == [part, part]
        homes["damaged_line"].step("screen", "--json")


def test_an_off_by_claude_is_stored_also_while_the_part_starts_off(home):
    with given("a hub where the part starts off, and Claude switched it on"):
        home.install()
        home.edit_manifest(PART, starts_off)
        step_in_tool_call(home, "on", PART)
    with when("Claude undoes that"):
        step_in_tool_call(home, "undo")
    with then("the off is stored as Claude's"):
        assert home.settings()["flags"][PART] == {"by": "model", "value": "off"}
    with when("the part starts on after an update"):
        ship_this_version(home)
        home.step("apply")
    with then("it stays off, and a later on by Claude runs it"):
        assert not home.show("--all")["flags"][PART]["runs"]
        step_in_tool_call(home, "on", PART)
        assert home.show("--all")["flags"][PART]["runs"]


def update_lines(home):
    return [line for line in json.loads(home.step("screen", "--json").stdout)["strip"] if line["kind"] == "update"]


def test_an_update_says_what_it_turned_on_and_off(tmp_path):
    parts = ["away_guard", "chat_names", "state_files", "task_list"]
    drafts = "working_rules.writing.save_reply_drafts"

    def drafts_start_on(part):
        writing = next(child for child in part["children"] if child["id"] == "writing")
        option = next(child for child in writing["children"] if child["id"] == "save_reply_drafts")
        option["default"] = "on"
        del option["off_because"]

    with given("a hub where four parts and knowledge_only started off and the reply drafts started on, and the user "
               "switched knowledge_only on. In a second hub only one part started off"):
        many, one = Home(tmp_path / "many"), Home(tmp_path / "one")
        for home in (many, one):
            home.install()
        one.edit_manifest(PART, starts_off)
        for part in [*parts, "knowledge_only"]:
            many.edit_manifest(part, starts_off)
        many.edit_manifest("working_rules", drafts_start_on)
        many.step_from_mod("on", "knowledge_only")
        one.step("apply")
    with when("both hubs update"):
        for part in [*parts, "knowledge_only", "working_rules"]:
            ship_this_version(many, part)
        ship_this_version(one)
        for home in (many, one):
            home.step("apply")
    with then("the summary holds each part and switch the update turned on or off, and not the one the user switched"):
        changes = {change["id"]: change["value"] for change in many.state_file("update-summary.json")["changes"]}
        assert changes == {**dict.fromkeys(parts, "on"), drafts: "off"}
    with and_("the screen says it in one short line"):
        assert [line["text"] for line in update_lines(many)] == [
            f"this update turned on 4 parts and turned off {drafts}"]
    with and_("a single part has its own line, with a way to take it back"):
        assert [(line["text"], line["buttons"]) for line in update_lines(one)] == [
            (f"this update turned on {PART}", [{"label": "Turn off", "args": ["off", PART]}])]
    with when("the user later turns the coordinator off, which stops the permission relay too"):
        one.step_from_mod("off", "coordinator")
        assert not one.show("--all")["flags"]["permission_relay"]["runs"]
    with then("the summary does not call that an update"):
        assert [change["id"] for change in one.state_file("update-summary.json")["changes"]] == [PART]
    with when("in another hub a chat on the earlier copy turns the coordinator off, which clears the signature"):
        at(many, "09:00:00")
        off_in_a_chat_on_the_earlier_copy(many, "coordinator", stored=True)
        many.step("apply")
        assert not many.show("--all")["flags"]["permission_relay"]["runs"]
    with then("the summary does not call that an update either"):
        listed = [change["id"] for change in many.state_file("update-summary.json")["changes"]]
        assert "permission_relay" not in listed


def test_an_update_leaves_the_users_own_agent_alone_when_a_new_agent_of_hub_has_its_name(home):
    folder = os.path.join(home.root, ".claude", "agents")
    own = {"builder.md": "---\nname: builder\ndescription: My own builder.\n---\nBuild it my way.\n",
           "checks.md": "---\nname: critic\ndescription: My own critic, in a file of another name.\n---\nBe strict.\n"}
    with given("a hub where every agent but scout starts off, and a user with an own builder and an own critic"):
        home.install()
        for name in AGENTS:
            home.edit_manifest(name, starts_off)
        home.step("apply")
        for name, text in own.items():
            with open(os.path.join(folder, name), "w") as handle:
                handle.write(text)
    with when("the update ships the agents on, and apply runs"):
        for name in AGENTS:
            ship_this_version(home, name)
        said = home.step("apply").stdout
    with then("the user's two files are as they were, and hub made no agent of the same name"):
        for name, text in own.items():
            with open(os.path.join(folder, name)) as handle:
                assert handle.read() == text, name
        assert sorted(os.listdir(folder)) == sorted([*own, "hub-scout.md", "hub-tuner.md", "hub-researcher.md",
                                                     "hub-worker.md", "hub-reviewer.md", "hub-planner.md"])
    with and_("apply names each one it left out"):
        for name in ("builder", "critic"):
            assert f"has the name {name} too" in said, said

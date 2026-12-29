"""self_update: hub turns on Claude Code's auto-update for its own marketplace.

Every scenario runs the real step, apply, setup's own apply and uninstall in a
temporary HOME. Claude Code's side is files alone: installed_plugins.json,
known_marketplaces.json and settings.json, in the shape Claude Code 2.1.346
writes them. claude_starts copies a marketplace's autoUpdate from the settings
into known_marketplaces.json, as an interactive start does, and
marketplace_added_again drops it from the settings, as a second
`claude plugin marketplace add` does.
"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from conftest import FLAGS_PAGE, INSTALL_PAGE, REPO, load_fixture
from steps import and_, given, then, when
from test_parts_on_by_default import update_lines

PART = "self_update"
LABEL = "extraKnownMarketplaces.{name}.autoUpdate"
MANIFEST = os.path.join(".claude-plugin", "marketplace.json")
HUB = {"source": "github", "repo": "JacopKane/hub"}
ON_LINE = 'hub now updates itself through Claude Code. Say "turn off self_update" to stop it.'
OUTRANKED_LINE = ("hub turned on auto-update for its marketplace, but {path} sets it to false, so hub does not update "
                  "itself where that file applies.")
OTHERS_LINE = " Any other plugins you have from the marketplace {name} now update by themselves too."
BACK = 'Say "turn on self_update" to bring it back.'
OPT_OUTS = ("DISABLE_AUTOUPDATER", "DISABLE_UPDATES", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")
# apply as the step runs it, with the machine's managed settings in a folder the test can write
MANAGED_APPLY = ("import sys; sys.path.insert(0, sys.argv[1]); from hub import apply, files, self_update; "
                 "self_update.MANAGED_FOLDER = sys.argv[2]\n"
                 "with files.locked(): print('\\n'.join(apply.run()))")


class ClaudeCode:
    """The files Claude Code keeps about one installed hub.

    The marketplace offers what the repo's own manifest lists, or the plugins named in offers.
    """

    def __init__(self, home, name="hub", source=None, folder=None, plugins=None, offers=None):
        self.home, self.name, self.source = home, name, source or HUB
        self.folder = folder or os.path.join(home.root, ".claude")
        self.plugins = plugins or os.path.join(self.folder, "plugins")
        self.settings_path = os.path.join(self.folder, "settings.json")
        self.known_path = os.path.join(self.plugins, "known_marketplaces.json")
        self.location = os.path.join(self.plugins, "marketplaces", name)
        if self.source["source"] == "directory":
            self.location = os.path.join(home.root, "local-hub")
        self.manifest = os.path.join(self.location, MANIFEST if self.source["source"] == "directory"
                                     else self.source.get("path", MANIFEST))
        if self.source["source"] == "url":  # Claude Code keeps the one file it downloaded
            self.location = self.manifest = self.location + ".json"
        self.offers = offers

    def adds_hub(self):
        """`claude plugin marketplace add` and `claude plugin install`, before hub's first apply."""
        settings = self.settings()
        settings["extraKnownMarketplaces"] = {self.name: {"source": self.source}}
        settings["enabledPlugins"] = {f"hub@{self.name}": True}
        self.home.write_json(self.settings_path, settings)
        self.home.write_json(self.known_path, {self.name: {
            "source": self.source, "installLocation": self.location,
            "lastUpdated": "2026-12-12T18:11:21.118Z"}})
        self.home.write_json(os.path.join(self.plugins, "installed_plugins.json"), {"version": 2, "plugins": {
            "other@elsewhere": [{"scope": "user", "installPath": os.path.join(self.plugins, "cache", "other")}],
            f"hub@{self.name}": [{"scope": "user", "installPath": self.home.plugin, "version": "0.20.111"}]}})
        with open(os.path.join(REPO, MANIFEST)) as handle:
            manifest = json.load(handle)
        if self.offers:
            manifest["plugins"] = [{"name": plugin, "source": f"./{plugin}"} for plugin in self.offers]
        self.home.write_json(self.manifest, manifest)
        return self

    def settings(self):
        if not os.path.exists(self.settings_path):
            return {}
        with open(self.settings_path) as handle:
            return json.load(handle)

    def known(self):
        with open(self.known_path) as handle:
            return json.load(handle)

    def entry(self):
        return self.settings()["extraKnownMarketplaces"].get(self.name)

    def set_entry(self, entry):
        settings = self.settings()
        settings["extraKnownMarketplaces"][self.name] = entry
        self.home.write_json(self.settings_path, settings)

    def drop_entry(self):
        settings = self.settings()
        del settings["extraKnownMarketplaces"][self.name]
        self.home.write_json(self.settings_path, settings)

    def set_known(self, value):
        known = self.known()
        known[self.name]["autoUpdate"] = value
        self.home.write_json(self.known_path, known)

    def toggled(self, value):
        """The auto-update toggle under /plugin, which writes both files."""
        self.set_entry({"source": self.source, "autoUpdate": value})
        self.set_known(value)

    def starts(self):
        value = (self.entry() or {}).get("autoUpdate")
        if value is not None:
            self.set_known(value)

    def marketplace_added_again(self):
        self.set_entry({"source": self.source})

    def updates_hub(self):
        """Whether the auto-update pass would update hub, by the order in the docs."""
        entry, known = self.entry() or {}, self.known()[self.name]
        return entry.get("autoUpdate", known.get("autoUpdate", False)) is True


def apply(home):
    return home.step("apply").stdout


def set_up(home):
    """hub.json exists, as after setup, so an apply may turn a part off."""
    home.switch_on()


def say_in_chat(home, *words):
    """The step as Claude runs it when the user asks for a change in a chat."""
    home.env["AI_AGENT"] = "claude_code_agent"
    try:
        return home.step(*words).stdout
    finally:
        del home.env["AI_AGENT"]


def stored(home):
    return home.settings()["flags"].get(PART)


def session_start(home):
    data = load_fixture("claude_code", "SessionStart.json")
    data["cwd"] = home.work
    return home.send("claude_code", "SessionStart", data)


def start_claude(home, *arguments):
    """What a hook shows when Claude Code itself runs with these arguments.

    A shell under the name claude stands in for it, and starts the hook as Claude Code does.
    """
    claude = os.path.join(home.root, "claude")
    if not os.path.exists(claude):
        os.symlink("/bin/sh", claude)
    script = os.path.join(home.plugin, "lib", "hub", "dispatch.py")
    data = dict(load_fixture("claude_code", "SessionStart.json"), cwd=home.work)
    process = home.run([claude, "-c", '"$0" -I "$1" SessionStart; exit $?', sys.executable, script, *arguments],
                       stdin=json.dumps(data))
    assert not home.errors(), home.errors()
    return json.loads(process.stdout).get("systemMessage", "") if process.stdout.strip() else ""


def start_together(home, count, meanwhile=None):
    """Start count chats at the same moment, call meanwhile, and return what each one shows the user."""
    data = dict(load_fixture("claude_code", "SessionStart.json"), cwd=home.work)
    script = os.path.join(home.plugin, "lib", "hub", "dispatch.py")
    hooks = [subprocess.Popen([sys.executable, "-I", script, "SessionStart"], cwd=home.work, env=home.env, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) for _ in range(count)]
    for number, hook in enumerate(hooks):
        hook.stdin.write(json.dumps(dict(data, session_id=f"chat-{number}")))
        hook.stdin.close()
    if meanwhile:
        meanwhile()
    answers = [hook.stdout.read() for hook in hooks]
    for hook in hooks:
        hook.wait(timeout=60)
    assert not home.errors(), home.errors()
    return [json.loads(answer).get("systemMessage", "") if answer.strip() else "" for answer in answers]


def shown(result):
    """What a hook's answer shows the user."""
    return result.output.get("systemMessage", "")


def finish_setup(home):
    """Setup with an empty answer and every question skipped."""
    answer = os.path.join(home.root, "answer.json")
    home.write_json(answer, {"profile": {"this_machine": "laptop"}, "questions": [], "offers": []})
    home.step("setup", "--answer", answer)
    return home.step("setup", "--reply", "{}").stdout


def on(source=None):
    return {"source": source or HUB, "autoUpdate": True}


def off(source=None):
    return {"source": source or HUB, "autoUpdate": False}


def test_a_new_user_gets_updates_turned_on_with_one_line_and_every_way_out_really_stops_them(home):
    claude = ClaudeCode(home)
    with given("a user with settings of their own who adds hub's marketplace and installs hub"):
        home.write_json(claude.settings_path, {"zeta": 1, "alpha": 2})
        claude.adds_hub()
        order = list(claude.settings())
    with when("the first chat starts, before setup"):
        home.install()
        started = session_start(home)
    with then("the chat shows the line, also to a user who never runs setup"):
        assert shown(started) == ON_LINE
    with and_("hub's marketplace entry keeps its source and gains autoUpdate, and nothing else moves"):
        assert claude.entry() == on()
        assert list(claude.settings())[:len(order)] == order
        assert "autoUpdate" not in claude.known()["hub"]
    with when("the user finishes setup"):
        summary = finish_setup(home)
    with then("the summary says it once, with the words that turn it off"):
        assert summary.count(ON_LINE) == 1, summary
        assert ON_LINE not in shown(session_start(home))
    with and_("a later apply says nothing more and writes nothing more"):
        with open(claude.settings_path) as handle:
            before = handle.read()
        assert "self_update" not in apply(home)
        with open(claude.settings_path) as handle:
            assert handle.read() == before

    with when("Claude Code starts and copies the value, and the user then turns the part off"):
        claude.starts()
        assert claude.known()["hub"]["autoUpdate"] is True
        home.step("off", PART)
    with then("the entry says false, because a missing value would leave the copied true in force"):
        assert claude.entry() == off()
        assert not claude.updates_hub()
    with when("the user says undo that"):
        home.step("undo")
    with then("updates are on again"):
        assert claude.entry() == on() and claude.updates_hub()

    with when("the user turns it off, Claude Code copies the false, and the user turns it on again"):
        home.step("off", PART)
        claude.starts()
        apply(home)
        assert claude.known()["hub"]["autoUpdate"] is False
        printed = home.step("on", PART).stdout
    with then("hub does not take its own false for the user's, in either file, also at later applies"):
        assert ON_LINE in printed, printed
        assert "is now off" not in printed + apply(home) + apply(home)
        assert claude.entry() == on()
        assert home.show()["flags"][PART]["runs"]
    with when("Claude Code copies the true, and the user then sets it to false there by hand"):
        claude.starts()
        apply(home)
        claude.set_known(False)
        printed = apply(home)
    with then("that false is the user's, so the part goes off"):
        assert f"{claude.known_path}, so self_update is now off" in printed, printed
        assert not claude.updates_hub() and stored(home) == {"by": "user", "value": "off"}

    with when("the user turns it on once more, Claude Code copies it, and the user uninstalls hub"):
        home.step("on", PART)
        claude.starts()
        assert claude.updates_hub()
        printed = home.step("uninstall").stdout
    with then("the entry keeps its source and says false, so nothing updates hub, and one line says it stays"):
        assert claude.entry() == off() and not claude.updates_hub()
        left = [line for line in printed.splitlines() if "left auto-update off" in line]
        assert len(left) == 1 and claude.settings_path in left[0] and 'say "turn on self_update"' in left[0], printed
        assert claude.settings()["zeta"] == 1 and claude.settings()["alpha"] == 2


@pytest.mark.parametrize("case", ["hub's false is left", "the marketplace is new", "on written before hub ran",
                                  "project's false"])
def test_an_on_from_before_is_no_new_order_after_an_install(home, case):
    claude = ClaudeCode(home)
    with given(f"hub.json holds an on for the part, and hub is installed for the first time or again ({case})"):
        claude.adds_hub()
        if case == "on written before hub ran":
            claude.set_entry(off())
            home.switch_on(PART)
        elif case == "project's false":
            project_file = os.path.join(home.work, ".claude", "settings.json")
            home.write_json(project_file, {"extraKnownMarketplaces": {"hub": off()}})
            home.switch_on(PART)
        else:
            set_up(home)
            home.install()
            session_start(home)
            home.step("off", PART)
            home.step("on", PART)
            claude.starts()
            home.step("uninstall")
            claude.starts()
            assert claude.entry() == off() and stored(home) == {"by": "user", "value": "on"}
            shutil.rmtree(home.plugin)
        if case == "the marketplace is new":
            claude.adds_hub()
        home.install()
    with when("two chats start"):
        chats = [shown(session_start(home)), shown(session_start(home))]
    if case == "the marketplace is new":
        with then("no false is there, so updates are on, and the first chat says so"):
            assert claude.entry() == on() and chats == [ON_LINE, ""]
        return
    with then("the false stays, the part is off, and nothing says that hub updates itself"):
        assert claude.entry() == ({"source": HUB} if case == "project's false" else off()) and not claude.updates_hub()
        assert stored(home) == {"by": "user", "value": "off"}
        assert chats == ["", ""] and ON_LINE not in [line["text"] for line in update_lines(home)]
    with when("the user says turn on self_update"):
        printed = say_in_chat(home, "on", PART)
    with then("hub writes true, with one line in the answer alone, which names a project's false that still counts"):
        line = OUTRANKED_LINE.format(path=project_file) if case == "project's false" else ON_LINE
        assert claude.entry() == on() and printed.count(line) == 1, printed
        assert (ON_LINE in printed) == (case != "project's false"), printed
        assert shown(session_start(home)) == ""


@pytest.mark.parametrize("variable", [None, OPT_OUTS[0]])
def test_only_an_order_said_now_replaces_a_false_and_it_then_lasts(home, variable):
    claude = ClaudeCode(home)
    with given("hub turned updates on, and the user sets false under /plugin and in the project"):
        claude.adds_hub()
        set_up(home)
        home.install()
        assert shown(session_start(home)) == ON_LINE
        claude.starts()
        claude.toggled(False)
        project_file = os.path.join(home.work, ".claude", "settings.json")
        home.write_json(project_file, {"extraKnownMarketplaces": {"hub": off()}})
    with when("the user pins the part, and then says undo that"):
        answers = [home.step("pin", PART).stdout, home.step("undo").stdout]
    with then("neither is an order to turn updates on, and each answer says that the part is off"):
        assert claude.entry() == off() and stored(home)["value"] == "off"
        assert all("self_update is now off" in answer and ON_LINE not in answer for answer in answers), answers
    with when("the part runs again, the false is back in both files, and no apply has run since"):
        home.step("on", PART)
        claude.starts()
        claude.toggled(False)
        if variable:
            home.env[variable] = "1"
    with and_("the user says turn on self_update in a chat"):
        printed = say_in_chat(home, "on", PART)
    with then("updates are on, and the answer says it, or what still stops Claude Code"):
        assert claude.entry() == on()
        assert ON_LINE not in printed, printed
        assert (OUTRANKED_LINE.format(path=project_file) in printed) == (variable is None), printed
        assert (f"{variable} is set, so Claude Code updates no plugin" in printed) == (variable is not None), printed
    with and_("later applies keep it on, before and after Claude Code copies the value"):
        printed = apply(home) + apply(home)
        claude.starts()
        printed += apply(home)
        assert PART not in printed and claude.entry() == on() and home.show()["flags"][PART]["runs"], printed


def test_an_update_tells_a_user_who_never_runs_setup_again(home):
    claude = ClaudeCode(home)
    with given("a hub from before this part, set up and in use"):
        claude.adds_hub()
        home.install_without(PART)
        data = home.settings()
        del data["flags"][PART]
        home.write_json(home.user_file, data)
        seen = home.state_file("seen.json")
        new = {PART, "away_guard", "chat_names", "task_list", "tier_rule"}  # the update brings other parts too
        home.write_json(os.path.join(home.state, "seen.json"),
                        {"parts": [part for part in seen["parts"] if part not in new],
                         "nodes": [node for node in seen["nodes"] if node.split(".")[0] not in new]})
        assert claude.entry() == {"source": HUB}
    with when("hub updates and a chat starts, with no setup"):
        home.edit_manifest(PART, lambda part: part.update(does=part["does"] + " "))
        started = session_start(home)
    with then("updates are on, and the chat says so, since the band needs plugin mods"):
        assert claude.entry() == on() and shown(started) == ON_LINE
    with and_("/hub says so in its own line with a way to stop it"):
        own = [line for line in update_lines(home) if line["text"] == ON_LINE]
        assert [line["buttons"] for line in own] == [[{"label": "Turn off", "args": ["off", PART]}]], update_lines(home)
    with and_("the other new parts share one line that does not name it"):
        assert len(update_lines(home)) == 2
        assert [change["id"] for change in home.state_file("update-summary.json")["changes"]].count(PART) == 1
    with when("the user turns updates off under /plugin, and hub applies"):
        claude.toggled(False)
        assert "self_update is now off" in apply(home)
    with then("the band no longer says that hub updates itself"):
        assert ON_LINE not in [line["text"] for line in update_lines(home)]


def test_the_line_shows_once_when_several_chats_start_together_and_next_to_another_parts_line(home):
    claude = ClaudeCode(home)
    with given("a set up hub with a part that shows a line of its own at each start, and updates not yet on"):
        set_up(home)
        home.install()
        claude.adds_hub()
        with open(os.path.join(home.plugin, "parts", "demo_gate", "handler.py"), "w") as handle:
            handle.write("def handle(event, hook_input, flags, answer):\n    answer.notify('Another line.')\n")
        home.edit_manifest("demo_gate", lambda part: part.update(handlers={"SessionStart": {"tools": []}}))
        home.switch_on("demo_gate")
    with when("a subagent compacts, which starts no chat for the user"):
        data = dict(load_fixture("claude_code", "SessionStart.json"), cwd=home.work, agent_id="agent-1")
        assert ON_LINE not in shown(home.send("claude_code", "SessionStart", data))
    with and_("five chats then start at once"):
        messages = start_together(home, 5)
    with then("one of them shows the line, and each still shows the other part's line"):
        assert claude.entry() == on()
        assert sorted(messages) == ["Another line."] * 4 + [f"Another line.\n{ON_LINE}"]
    with when("a chat starts while another one holds hub's lock to take the line"):
        path = os.path.join(home.state, "self_update.json")
        taken = home.state_file("self_update.json")
        home.write_json(path, {"marketplaces": [dict(taken["marketplaces"][0], line_waits=True)]})
        with open(os.path.join(home.state, "settings.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)

            def the_other_chat_takes_it():
                time.sleep(2)  # long enough for a chat that does not wait for the lock to show the line
                home.write_json(path, taken)
                fcntl.flock(lock, fcntl.LOCK_UN)

            messages = start_together(home, 1, the_other_chat_takes_it)
    with then("it waits, and does not show the line as well"):
        assert messages == ["Another line."]
    with and_("no later chat and no band shows it again"):
        assert shown(session_start(home)) == "Another line."
        band = json.loads(home.step("screen", "--json", "--band").stdout)["strip"]
        assert [line["buttons"] for line in band if line["text"] == ON_LINE] == [[]]


@pytest.mark.parametrize("flag", ["-p", "--print", "-pc", "-cp"])
def test_a_headless_start_leaves_the_line_for_a_chat_the_user_reads(home, flag):
    claude = ClaudeCode(home)
    with given("a set up hub that turned updates on, and no chat since"):
        claude.adds_hub()
        set_up(home)
        home.install()
        assert claude.entry() == on()
    with when(f"a script runs claude {flag} twice"):
        headless = [start_claude(home, flag, "a brief"), start_claude(home, "--model", "opus", flag, "a brief")]
    with then("neither run shows the line, since nobody reads it there"):
        assert headless == ["", ""]
    with when("the user then starts two chats, the first with a prompt that only mentions the flag"):
        chats = [start_claude(home, f"explain '{flag}'", "-path"), start_claude(home)]
    with then("the first one shows the line, and the second does not"):
        assert chats == [ON_LINE, ""]


def test_a_settings_folder_hub_cannot_write_stops_this_part_alone(home):
    claude = ClaudeCode(home)
    folder, label = os.path.join(home.root, "dotfiles"), LABEL.format(name="hub")
    with given("settings.json is a link into a folder that hub cannot write, and no other part writes settings"):
        claude.adds_hub()
        os.makedirs(folder)
        shutil.move(claude.settings_path, os.path.join(folder, "settings.json"))
        os.symlink(os.path.join(folder, "settings.json"), claude.settings_path)
        os.chmod(folder, 0o555)
    try:
        with when("hub installs and a chat starts"):
            home.install_without("remote_control", "brew_update")
            started = session_start(home)
        with then("the chat start works, the setting stays, and nothing says that hub updates itself"):
            assert started.output and ON_LINE not in shown(started)
            assert claude.entry() == {"source": HUB} and stored(home) is None
            assert ON_LINE not in [line["text"] for line in update_lines(home)]
        with when("the user says turn on self_update"):
            printed = home.step("on", PART).stdout
        with then("the answer names the file, and does not say that hub updates itself"):
            assert f"hub could not write {claude.settings_path}, so {label} stays" in printed, printed
            assert ON_LINE not in printed
        with when("hub can write the folder again, and applies"):
            os.chmod(folder, 0o755)
            apply(home)
        with then("updates are on, and the next chat says so once"):
            assert claude.entry() == on()
            assert [shown(session_start(home)), shown(session_start(home))] == [ON_LINE, ""]
        with when("hub loses the folder again, and the user turns the part off"):
            claude.starts()
            os.chmod(folder, 0o555)
            printed = home.step("off", PART).stdout
        with then("the answer says that the value stays"):
            assert f"hub could not write {claude.settings_path}, so {label} stays" in printed, printed
            assert claude.entry() == on()
        with when("the folder is back, and hub applies"):
            os.chmod(folder, 0o755)
            apply(home)
        with then("hub still knows its own true, and takes it back"):
            assert claude.entry() == off()
        with when("updates are on, the folder is lost once more, and the user uninstalls hub"):
            home.step("on", PART)
            os.chmod(folder, 0o555)
            printed = home.step("uninstall").stdout
        with then("the uninstall goes through, and says that the value stays"):
            assert f"hub could not write {claude.settings_path}, so {label} stays" in printed, printed
            assert "left auto-update off" not in printed and os.path.islink(claude.settings_path)
        with and_("the record that the true is hub's stays, for the next install"):
            assert [record["value"] for record in home.state_file("self_update.json")["marketplaces"]] == [True]
    finally:
        os.chmod(folder, 0o755)


@pytest.mark.parametrize("case", ["setup said it", "the band showed it", "part off", "user's false", "user's true",
                                  "variable", "turned on by hand"])
def test_a_chat_start_does_not_show_the_line_when_it_is_known_or_not_true(home, case):
    claude = ClaudeCode(home)
    with given(f"a hub whose line no chat has shown yet ({case})"):
        claude.adds_hub()
        if case == "user's true":
            claude.toggled(True)
        if case != "setup said it":
            set_up(home)
        if case == "turned on by hand":
            home.install_without(PART)
        else:
            home.install()
    with when("the user has read the line already, or it does not hold"):
        if case == "setup said it":
            assert finish_setup(home).count(ON_LINE) == 1
        elif case == "the band showed it":
            band = json.loads(home.step("screen", "--json", "--band").stdout)["strip"]
            assert [line["text"] for line in band if line["buttons"]][0] == ON_LINE
        elif case == "part off":
            home.step("off", PART)
        elif case == "user's false":
            claude.toggled(False)  # nothing makes hub apply after this
        elif case == "variable":
            home.env[OPT_OUTS[0]] = "1"
        elif case == "turned on by hand":
            assert ON_LINE in home.step("on", PART).stdout
    with then("no chat start shows it"):
        assert ON_LINE not in shown(session_start(home)) + shown(session_start(home))


@pytest.mark.parametrize("place", ["user", "project", "local", "managed", "managed drop-in", "known"])
@pytest.mark.parametrize("before", [True, False], ids=["before hub wrote", "after hub wrote"])
def test_a_false_of_the_users_wins_wherever_it_is(home, place, before):
    claude = ClaudeCode(home)
    managed = os.path.join(home.root, "managed")
    declared = {"extraKnownMarketplaces": {"hub": off()}}
    paths = {"user": claude.settings_path, "known": claude.known_path,
             "project": os.path.join(home.work, ".claude", "settings.json"),
             "local": os.path.join(home.work, ".claude", "settings.local.json"),
             "managed": os.path.join(managed, "managed-settings.json"),
             "managed drop-in": os.path.join(managed, "managed-settings.d", "20-plugins.json")}

    def say_no():
        if place == "user":
            claude.set_entry(off())
        elif place == "known":
            claude.set_known(False)
        else:
            home.write_json(paths[place], declared)

    def managed_apply():
        return home.run([sys.executable, "-I", "-c", MANAGED_APPLY, os.path.join(home.plugin, "lib"), managed]).stdout

    with given("a user who sets autoUpdate to false for hub's marketplace"):
        claude.adds_hub()
        set_up(home)
        if before:
            # the part's first apply must already see the managed folder, so install runs with the part off
            home.install_without(PART)
            say_no()
            data = home.settings()
            del data["flags"][PART]
            home.write_json(home.user_file, data)
        else:
            home.install()
            claude.starts()
            assert claude.entry() == on()
            say_no()
        with open(paths[place]) as handle:
            users_file = handle.read()
    with when("hub applies"):
        printed = managed_apply()
    with then("the part goes off with one line that names the file, and the user's file stays as it was"):
        lines = [line for line in printed.splitlines() if PART in line]
        assert len(lines) == 1 and f"in {paths[place]}, so self_update is now off" in lines[0], printed
        with open(paths[place]) as handle:
            assert handle.read() == users_file
        assert stored(home) == {"by": "user", "value": "off"}
        assert not claude.updates_hub()
        assert claude.entry()["source"] == HUB
    with and_("the next apply says nothing"):
        assert PART not in managed_apply()

    with when("the user still says turn on self_update"):
        home.step("on", PART)
        printed = managed_apply() + managed_apply()
    with then("hub follows the order, and later applies do not turn it off again"):
        assert "is now off" not in printed, printed
        assert claude.entry() == on()
        if place not in ("user", "known"):
            with open(paths[place]) as handle:
                assert handle.read() == users_file


def test_a_false_set_before_setup_waits_for_setup_and_then_stays(home):
    claude = ClaudeCode(home)
    with given("a user who turned updates off for hub's marketplace before the first chat"):
        claude.adds_hub()
        claude.toggled(False)
        home.install()
        session_start(home)
    with then("hub writes nothing and creates no settings file, so setup still runs"):
        assert claude.entry() == off() and not os.path.exists(home.user_file)
    with when("the user finishes setup"):
        summary = finish_setup(home)
    with then("the part goes off with its line, and the false stays"):
        assert "self_update is now off and your value stays" in summary and ON_LINE not in summary, summary
        assert claude.entry() == off() and stored(home) == {"by": "user", "value": "off"}


@pytest.mark.parametrize("where", ["both", "known only"])
def test_a_true_of_the_users_is_never_hubs(home, where):
    claude = ClaudeCode(home)
    with given("a user who turned updates on for hub's marketplace before hub could"):
        claude.adds_hub()
        claude.toggled(True) if where == "both" else claude.set_known(True)
        entry = claude.entry()
        set_up(home)
    with when("hub installs and applies"):
        home.install()
        printed = apply(home)
    with then("hub changes nothing and claims nothing"):
        assert claude.entry() == entry and PART not in printed
    with when("the user turns the part off"):
        printed = home.step("off", PART).stdout
    with then("their own true stays, and hub says once that Claude Code still updates it"):
        assert claude.entry() == entry and claude.updates_hub()
        assert printed.count("still updates hub") == 1 and "/plugin" in printed, printed
        assert "still updates hub" not in apply(home)
    with when("the user turns it on and uninstalls hub"):
        home.step("on", PART)
        printed = home.step("uninstall").stdout
    with then("their own true is still there"):
        assert claude.entry() == entry and claude.known()["hub"]["autoUpdate"] is True
        assert "auto-update" not in printed


def test_a_true_the_user_sets_after_hubs_false_is_theirs(home):
    claude = ClaudeCode(home)
    with given("hub wrote true, and then false when the user turned the part off"):
        claude.adds_hub()
        set_up(home)
        home.install()
        home.step("off", PART)
        assert claude.entry() == off()
    with when("the user turns updates on under /plugin, and hub applies and is uninstalled"):
        claude.toggled(True)
        apply(home)
        home.step("uninstall")
    with then("their true stays"):
        assert claude.entry() == on()


def test_a_second_marketplace_add_is_no_choice_of_the_users(home):
    claude = ClaudeCode(home)
    with given("hub turned updates on, and Claude Code copied the value"):
        claude.adds_hub()
        set_up(home)
        home.install()
        claude.starts()
    with when("claude plugin marketplace add runs again, which drops autoUpdate, and hub applies"):
        claude.marketplace_added_again()
        assert claude.entry() == {"source": HUB}
        printed = apply(home)
    with then("the value is back, the part stays on, and hub says nothing"):
        assert claude.entry() == on() and PART not in printed
        assert stored(home) is None
    with when("it is dropped again, and the user turns the part off before another apply"):
        claude.marketplace_added_again()
        home.step("off", PART)
    with then("hub's false stands over the copied true"):
        assert claude.entry() == off() and not claude.updates_hub()
    with when("hub's false is dropped the same way, while Claude Code still holds the copied true"):
        claude.marketplace_added_again()
        apply(home)
    with then("the false is back"):
        assert claude.entry() == off() and not claude.updates_hub()
    with when("the user turns the part on, the key is dropped once more, and the user uninstalls hub"):
        home.step("on", PART)
        claude.marketplace_added_again()
        home.step("uninstall")
    with then("updates are off"):
        assert claude.entry() == off() and not claude.updates_hub()


@pytest.mark.parametrize("name, source", [
    ("hub", {"source": "github", "repo": "JacopKane/hub", "ref": "main"}),
    ("sams-hub", {"source": "github", "repo": "sam/hub"}),
    ("acme.tools.hub", {"source": "git", "url": "https://git.example.com/acme/hub.git", "ref": "v1.2"}),
    ("acme", {"source": "url", "url": "https://example.com/marketplace.json", "headers": {"X-Team": "acme"}}),
    ("catalog", {"source": "git", "url": "https://git.example.com/acme/hub.git", "path": "catalog/plugins.json"}),
], ids=["pinned ref", "fork", "name with dots", "url", "own path"])
def test_the_whole_source_stays_and_the_name_is_never_assumed(home, name, source):
    claude = ClaudeCode(home, name=name, source=source)
    others = {"claude-plugins-official": {"source": {"source": "github", "repo": "anthropics/claude-plugins-official"}}}
    with given("hub comes from another marketplace, next to one that is not hub's"):
        claude.adds_hub()
        data = claude.settings()
        data["extraKnownMarketplaces"].update(others)
        home.write_json(claude.settings_path, data)
        set_up(home)
    with when("hub installs"):
        home.install()
    with then("only that entry gains autoUpdate, with its source as it was"):
        assert claude.settings()["extraKnownMarketplaces"] == {name: on(source), **others}
    with when("the entry goes from the settings, and hub applies"):
        claude.drop_entry()
        apply(home)
    with then("hub writes it whole, with the source Claude Code recorded"):
        assert claude.entry() == on(source)
    with when("the entry goes again after Claude Code copied the true, and the user uninstalls hub"):
        claude.starts()
        claude.drop_entry()
        home.step("uninstall")
    with then("the entry says false and still has its source"):
        assert claude.settings()["extraKnownMarketplaces"] == {**others, name: off(source)}


EXAMPLE = {"source": "git", "url": "https://git.example.com/acme/hub.git"}


@pytest.mark.parametrize("recorded, declared, same", [
    (HUB, {"source": "github", "repo": "jacopkane/HUB.git"}, True),
    (HUB, {"source": "git", "url": "https://github.com/JacopKane/hub.git"}, True),
    (HUB, {"source": "git", "url": "ssh://git" "@GitHub.com/jacopkane/hub"}, True),
    (EXAMPLE, {"source": "git", "url": "https://git.example.com/acme/hub/"}, True),
    (HUB, {"source": "github", "repo": "someone/other"}, False),
    (HUB, {"source": "github", "repo": "someone/hub"}, False),
    (HUB, {"source": "github", "repo": "JacopKane/hub", "ref": "next"}, False),
    (HUB, {"source": "github"}, False),
    ({"source": "github"}, {"source": "github"}, False),
    (EXAMPLE, {"source": "git", "url": "https://git.example.com/acme/Hub.git"}, False),
    (EXAMPLE, {"source": "url", "url": EXAMPLE["url"]}, False),
], ids=["letter case", "https", "ssh", "slash", "other repo", "other owner", "other ref", "no repo",
        "no repo in both", "other path", "other kind"])
def test_hub_turns_updates_on_only_where_the_entry_names_its_own_marketplace(home, recorded, declared, same):
    claude = ClaudeCode(home, source=recorded)
    with given("an entry under the name of hub's marketplace, with a source of its own"):
        claude.adds_hub()
        claude.set_entry({"source": declared})
        set_up(home)
    with when("hub installs, a chat starts, and the user says turn on self_update"):
        home.install()
        before_order = claude.entry()
        said = shown(session_start(home)) + home.step("on", PART).stdout
    with then("the entry gains autoUpdate only when both sources are the same place, and keeps its spelling"):
        assert before_order == claude.entry() == ({"source": declared, "autoUpdate": True} if same
                                                  else {"source": declared})
        assert (ON_LINE in said) == same, said


@pytest.mark.parametrize("source", [
    {"source": "github", "repo": "acme/plugins"},
    {"source": "git", "url": "https://git.example.com/acme/plugins.git", "path": "catalog/plugins.json"},
    {"source": "url", "url": "https://example.com/marketplace.json"},
], ids=["github", "own path", "url"])
@pytest.mark.parametrize("offers", [["hub", "deploy"], ["deploy"], None],
                         ids=["other plugins", "another plugin alone", "no manifest"])
def test_a_marketplace_with_other_plugins_waits_for_the_users_order(home, source, offers):
    claude = ClaudeCode(home, name="acme", source=source, offers=offers)
    with given("hub comes from a marketplace that offers another plugin too, or whose manifest hub cannot read"):
        claude.adds_hub()
        if offers is None:
            os.unlink(claude.manifest)
        set_up(home)
    with when("hub installs and a chat starts"):
        home.install()
        started = session_start(home)
    with then("hub leaves the marketplace alone and claims nothing"):
        assert claude.entry() == {"source": source} and ON_LINE not in shown(started)
        assert ON_LINE not in [line["text"] for line in update_lines(home)]
    with when("the user says turn on self_update"):
        printed = say_in_chat(home, "on", PART)
    with then("updates are on, and the answer says that the other plugins update too"):
        assert claude.entry() == on(source) and ON_LINE + OTHERS_LINE.format(name="acme") in printed, printed
    with when("a second marketplace add drops the value, and hub applies"):
        claude.marketplace_added_again()
        apply(home)
    with then("the order still counts"):
        assert claude.entry() == on(source)
    with when("the user uninstalls hub, installs it again, and the value is gone once more"):
        home.step("uninstall")
        assert claude.entry() == off(source)
        shutil.rmtree(home.plugin)
        claude.marketplace_added_again()
        home.install()
    with then("the old order does not turn updates on for the other plugins"):
        assert claude.entry() == {"source": source}


SHARED = {"name": "acme", "source": {"source": "github", "repo": "acme/plugins"}, "offers": ["hub", "deploy"]}


def in_use(home, **options):
    """A set up hub that has applied, after Claude Code has started once more."""
    claude = ClaudeCode(home, **options).adds_hub()
    set_up(home)
    home.install()
    session_start(home)
    claude.starts()
    return claude


@pytest.mark.parametrize("marketplace", ["hub's own", "shared"])
@pytest.mark.parametrize("value", [True, False, None], ids=["true", "false", "missing"])
@pytest.mark.parametrize("said", ["nothing", "on", "off", "on --project", "off --project", "on, undo", "off, undo",
                                  "on, off, undo"])
def test_the_last_word_decides_whether_hub_updates(home, said, value, marketplace):
    claude = ClaudeCode(home, **(SHARED if marketplace == "shared" else {})).adds_hub()
    with given(f"the user's own value is {value}, and no apply has seen a false or a missing one"):
        set_up(home)
        if value is True:
            claude.toggled(True)
        home.install()
        if value is False:
            claude.toggled(False)
        elif value is None:
            claude.marketplace_added_again()
    with when(f"the user says {said}"):
        for words in said.split(", ") if said != "nothing" else ():
            word, *scope = words.split()
            home.step(word, *([] if word == "undo" else [PART, *scope]), check=words != "on --project")
    with then("updates are on only by the user's own true, by an order, or where nobody said no to hub's default"):
        ordered = said in ("on", "on, off, undo")  # the undo takes the off back, so the order counts again
        by_default = (value is None and marketplace == "hub's own"
                      and said in ("nothing", "off, undo", "on --project"))
        for _ in range(2):
            apply(home)
            assert claude.updates_hub() == (value is True or ordered or by_default), claude.entry()
            claude.starts()


def test_self_update_has_one_value_for_all_projects(home):
    claude = in_use(home)
    with when("the user turns the part off for one project"):
        printed = say_in_chat(home, "off", PART, "--project")
    with then("updates are off, and the answer says that this counts for all projects"):
        assert claude.entry() == off() and stored(home)["value"] == "off"
        assert "self_update has one value for all your projects, so it is now off in all of them." in printed, printed
    with when("the user turns it on for one project"):
        refused = home.step("on", PART, "--local", check=False)
    with then("hub refuses, names the words that work, and changes nothing"):
        assert refused.returncode == 1 and 'Say "turn on self_update"' in refused.stderr, refused.stderr
        assert claude.entry() == off() and not os.path.exists(os.path.join(home.work, ".hub"))


@pytest.mark.parametrize("case", ["shared", "unseen false", "seen false", "project's unseen false",
                                  "project's seen false"])
def test_an_undo_of_the_order_turns_updates_off_again(home, case):
    claude = in_use(home, **(SHARED if case == "shared" else {}))
    with given(f"updates are off by the user's choice or wait for an order ({case})"):
        if case.startswith("project's"):
            home.write_json(os.path.join(home.work, ".claude", "settings.json"),
                            {"extraKnownMarketplaces": {"hub": off()}})
        elif case != "shared":
            claude.toggled(False)
        if case in ("seen false", "project's seen false"):
            apply(home)
            assert "self_update is now off" in home.step("undo").stdout  # undo of hub's own off is no order
            assert not claude.updates_hub() and stored(home)["value"] == "off"
    with when("the user turns the part on, Claude Code copies the value, and the user says undo that"):
        home.step("on", PART)
        assert claude.entry() == on(claude.source)
        claude.starts()
        home.step("undo")
    with then("updates are off, also at later applies and after Claude Code copies that value too"):
        assert claude.entry() == off(claude.source) and stored(home)["value"] == "off"
        apply(home)
        claude.starts()
        apply(home)
        assert claude.entry() == off(claude.source) and not claude.updates_hub()


# the step with every write of self_update's values counted, and one of them stopped
STOPPED_STEP = """import os, sys
sys.path.insert(0, sys.argv[1])
from hub import cli, keys, self_update
how, at, calls = sys.argv[2], int(sys.argv[3]), []
def stopping(write):
    def step(*arguments):
        calls.append(1)
        if len(calls) >= at:
            if how == "killed":
                os._exit(9)
            raise OSError(28, "No space left on device")
        return write(*arguments)
    return step
keys.save, self_update.write_records = stopping(keys.save), stopping(self_update.write_records)
sys.exit(cli.main(sys.argv[4:]))"""


@pytest.mark.parametrize("at", [1, 2], ids=["first write", "second write"])
@pytest.mark.parametrize("how", ["killed", "full disk"])
def test_an_off_that_stops_halfway_never_leaves_hubs_true_behind(home, how, at):
    claude = in_use(home)
    with given(f"hub stops at a write while the user turns the part off ({how})"):
        home.run([sys.executable, "-I", "-c", STOPPED_STEP, os.path.join(home.plugin, "lib"), how, str(at),
                  "off", PART], check=False)
        assert stored(home)["value"] == "off"
    with when("hub applies again"):
        apply(home)
    with then("updates are off"):
        assert claude.entry() == off() and not claude.updates_hub()
    with and_("on and off work as before, and an uninstall leaves them off"):
        home.step("on", PART)
        assert claude.entry() == on()
        home.step("off", PART)
        assert claude.entry() == off()
        home.step("on", PART)
        home.step("uninstall")
        assert claude.entry() == off()


@pytest.mark.parametrize("case", ["replaced", "older"])
def test_an_off_counts_at_once_in_a_chat_whose_copy_of_hub_builds_nothing(home, case):
    claude = in_use(home)
    with given(f"an update brought a newer copy, and this chat still runs the {case} one"):
        if case == "replaced":
            open(os.path.join(home.plugin, ".orphaned_at"), "w").close()
        else:
            newer = os.path.join(claude.plugins, "cache", "hub", "hub", "99.0.0")
            home.write_json(os.path.join(newer, ".claude-plugin", "plugin.json"), {"name": "hub", "version": "99.0.0"})
            home.write_json(os.path.join(home.state, "built_by.json"), {"version": "99.0.0", "root": newer})
    with when("the user turns the part off there"):
        printed = home.step("off", PART).stdout
    with then("updates are off before any other copy runs"):
        assert "built nothing" in printed or "changed no built files" in printed, printed
        assert claude.entry() == off() and not claude.updates_hub()


@pytest.mark.parametrize("marketplace", ["the user's false", "shared"])
@pytest.mark.parametrize("case", ["replaced", "older"])
def test_an_on_counts_at_once_in_a_chat_whose_copy_of_hub_builds_nothing(home, case, marketplace):
    old, new = (os.path.join(home.root, ".claude", "plugins", "cache", "hub", "hub", version)
                for version in ("0.20.111", "99.0.0"))
    home.plugin = old
    claude = in_use(home, **(SHARED if marketplace == "shared" else {}))
    with given(f"updates are off ({marketplace}), an update brought a newer copy, and this chat runs the {case} one"):
        if marketplace != "shared":
            claude.toggled(False)
            assert "self_update is now off" in apply(home)
        shutil.copytree(old, new)
        home.write_json(os.path.join(new, ".claude-plugin", "plugin.json"), {"name": "hub", "version": "99.0.0"})
        home.write_json(os.path.join(claude.plugins, "installed_plugins.json"), {"version": 2, "plugins": {
            f"hub@{claude.name}": [{"scope": "user", "installPath": new, "version": "99.0.0"}]}})
        if case == "replaced":
            open(os.path.join(old, ".orphaned_at"), "w").close()
        else:
            home.plugin = new
            apply(home)
            home.plugin = old
    with when("the user says turn on self_update there"):
        printed = say_in_chat(home, "on", PART)
    with then("updates are on, and the answer says so"):
        assert "built nothing" in printed or "changed no built files" in printed, printed
        assert claude.entry() == on(claude.source) and printed.count(ON_LINE) == 1, printed
    with and_("they stay on when chats start on the newer copy, which says nothing more"):
        home.plugin = new
        for _ in range(2):
            assert shown(session_start(home)) == "" and PART not in apply(home)
            assert claude.entry() == on(claude.source) and home.show()["flags"][PART]["runs"]
            claude.starts()
    with when("the user says undo that in the old chat"):
        home.plugin = old
        home.step("undo")
    with then("updates are off at once, and stay off on the newer copy"):
        assert claude.entry() == off(claude.source)
        home.plugin = new
        apply(home)
        assert claude.entry() == off(claude.source) and stored(home)["value"] == "off"


@pytest.mark.parametrize("case", ["hub's record is gone", "the user's own true"])
def test_an_off_that_leaves_a_true_does_not_claim_to_know_who_set_it(home, case):
    claude = in_use(home)
    with given(f"updates are on, and hub has no record of turning them on ({case})"):
        if case == "hub's record is gone":  # as with settings.json synced from another machine
            os.unlink(os.path.join(home.state, "self_update.json"))
        else:
            home.step("off", PART)
            claude.toggled(True)
            home.step("on", PART)
    with when("the user turns the part off"):
        printed = home.step("off", PART).stdout
    with then("the true stays, and the answer says what hub knows and how to stop the updates"):
        assert claude.entry() == on() and claude.updates_hub()
        assert printed.count("Claude Code still updates hub by itself.") == 1, printed
        assert "hub has no record that it turned that on" in printed and "yourself" not in printed, printed
        assert "turn off auto-update for hub in /plugin under Marketplaces" in printed, printed


@pytest.mark.parametrize("copied", [True, False], ids=["copied", "not copied"])
@pytest.mark.parametrize("before", ["nothing", "off and on"])
def test_no_undo_after_an_order_brings_back_more_than_the_users_false(home, before, copied):
    claude = in_use(home)
    with given(f"the user set false under /plugin, and hub turned the part off (said before: {before})"):
        if before == "off and on":
            home.step("off", PART)
            home.step("on", PART)
            claude.starts()
        claude.toggled(False)
        apply(home)
    with when("the user says turn on self_update, undo that, and undo that again"):
        home.step("on", PART)
        if copied:
            claude.starts()
        first, second = home.step("undo").stdout, home.step("undo").stdout
    with then("updates are off, and each answer says so"):
        assert claude.entry() == off() and stored(home)["value"] == "off", second
        for printed in (first, second):
            assert 'restored self_update to "off"' in printed and ON_LINE not in printed, printed
        assert "so this undo leaves self_update off" in second and BACK in second, second
    with and_("no other undo turns them on, also by its id, after a second marketplace add and later applies"):
        for line in home.history():
            home.step("undo", line["id"], check=False)
            assert claude.entry() == off(), line
        claude.marketplace_added_again()
        home.step("undo", check=False)
        apply(home)
        claude.starts()
        assert not claude.updates_hub()
    with when("the user says turn on self_update, turns it off, and says undo that"):
        home.step("on", PART)
        assert claude.entry() == on()
        home.step("off", PART)
        printed = home.step("undo").stdout
    with then("the undo takes back only that off, so the order counts again"):
        assert claude.entry() == on() and ON_LINE in printed, printed


def test_a_chat_start_writes_hubs_false_again_after_a_second_marketplace_add(home):
    claude = in_use(home)
    with given("the user turned the part off, and added the marketplace again before Claude Code started"):
        home.step("off", PART)
        claude.marketplace_added_again()
        assert claude.updates_hub()  # by the true that Claude Code had copied
    with when("a chat starts"):
        started = session_start(home)
    with then("the false is back, with no line, and it lasts"):
        assert claude.entry() == off() and not claude.updates_hub() and PART not in shown(started)
        claude.starts()
        session_start(home)
        assert claude.known()["hub"]["autoUpdate"] is False and claude.entry() == off()
    with when("the user turns updates on under /plugin, and two chats start"):
        claude.toggled(True)
        session_start(home)
        session_start(home)
    with then("their true stays"):
        assert claude.entry() == on()


@pytest.mark.parametrize("damaged", ["", "[]", '{"marketplaces": 3}', '{"marketplaces": [{"name": "hub"}, 1]}'],
                         ids=["empty", "no object", "no list", "no whole record"])
def test_a_damaged_record_counts_as_a_missing_one(home, damaged):
    claude = in_use(home)
    with given("hub turned updates on, and its record of that is damaged"):
        usual = session_start(home).output
        with open(os.path.join(home.state, "self_update.json"), "w") as handle:
            handle.write(damaged)
    with when("hub applies and a chat starts"):
        printed = apply(home)
        started = session_start(home)  # it fails on a logged error
    with then("both work, and updates stay as they are"):
        assert started.output == usual and PART not in printed + shown(started)
        assert claude.entry() == on()
    with when("the user sets false under /plugin, hub applies, and the user says on and then off"):
        claude.toggled(False)
        assert "self_update is now off" in apply(home)
        home.step("on", PART)
        assert claude.entry() == on()
        home.step("off", PART)
    with then("hub has a whole record again, and takes its own true back"):
        assert claude.entry() == off() and not claude.updates_hub()


def test_a_false_whose_value_a_second_marketplace_add_dropped_still_counts(home):
    claude = in_use(home)
    with given("the user turned the part off and on, and Claude Code copied each value"):
        home.step("off", PART)
        claude.starts()
        home.step("on", PART)
        claude.starts()
    with when("they set false under /plugin, and add the marketplace again before hub applies"):
        claude.toggled(False)
        claude.marketplace_added_again()
        printed = apply(home)
    with then("the part goes off, and hub does not write true"):
        assert f"{claude.known_path}, so self_update is now off" in printed, printed
        assert claude.entry() == {"source": HUB} and not claude.updates_hub()


def test_an_entry_without_a_source_never_stays_that_way_by_hub(home):
    claude = ClaudeCode(home)
    with given("an entry that has lost its source, which Claude Code would ignore"):
        claude.adds_hub()
        claude.set_entry({"installLocation": "/srv/hub"})
        set_up(home)
    with when("hub installs"):
        home.install()
    with then("hub fills in the source with the value, and keeps the rest"):
        assert claude.entry() == {"installLocation": "/srv/hub", **on()}
    with when("the source goes from both files, and the user uninstalls hub"):
        sourceless = {"installLocation": "/srv/hub", "autoUpdate": True}
        claude.set_entry(sourceless)
        home.write_json(claude.known_path, {})
        home.step("uninstall")
    with then("hub has no source to write, so it leaves the entry as it is"):
        assert claude.entry() == sourceless


@pytest.mark.parametrize("case", ["local folder", "plugin dir", "no files"])
def test_a_hub_from_a_local_folder_is_left_alone(home, case):
    claude = ClaudeCode(home, source={"source": "directory", "path": "/srv/hub"} if case == "local folder" else None)
    with given(f"a hub that Claude Code does not update ({case})"):
        if case != "no files":
            claude.adds_hub()
        if case == "plugin dir":
            installed = os.path.join(claude.plugins, "installed_plugins.json")
            home.write_json(installed, {"version": 2, "plugins": {
                "hub@hub": [{"scope": "user", "installPath": os.path.join(claude.plugins, "cache", "hub")}]}})
        before = claude.settings().get("extraKnownMarketplaces")
        set_up(home)
    with when("hub installs, applies, is switched off and on, and is uninstalled"):
        home.install()
        printed = apply(home)
        assert home.show()["flags"][PART]["runs"]
        printed += home.step("off", PART).stdout + home.step("on", PART).stdout
        printed += home.step("uninstall").stdout
    with then("nothing about marketplaces changes, and hub says nothing about updates"):
        assert claude.settings().get("extraKnownMarketplaces") == before
        assert "updates itself" not in printed and "auto-update" not in printed, printed


def test_other_folders_for_claude_code_are_respected_and_do_not_share_a_record(home):
    with given("two Claude Code folders that share one hub state, one of them with its plugins elsewhere"):
        work = ClaudeCode(home, folder=os.path.join(home.root, "claude-work"),
                          plugins=os.path.join(home.root, "claude-plugins")).adds_hub()
        private = ClaudeCode(home).adds_hub()
        set_up(home)
    with when("hub applies in each"):
        home.env["CLAUDE_CONFIG_DIR"], home.env["CLAUDE_CODE_PLUGIN_CACHE_DIR"] = work.folder, work.plugins
        home.install()
        assert work.entry() == on() and private.entry() == {"source": HUB}
        del home.env["CLAUDE_CONFIG_DIR"], home.env["CLAUDE_CODE_PLUGIN_CACHE_DIR"]
        apply(home)
    with then("each has its own value"):
        assert work.entry() == on() and private.entry() == on()
    with when("the user uninstalls hub"):
        home.step("uninstall")
    with then("hub turns off both"):
        assert work.entry() == off() and private.entry() == off()


def test_a_settings_file_that_does_not_parse_is_left_alone_with_one_line(home):
    claude = ClaudeCode(home)
    label = "extraKnownMarketplaces.hub.autoUpdate"

    def write(text):
        with open(claude.settings_path, "w") as handle:
            handle.write(text)

    def read():
        with open(claude.settings_path) as handle:
            return handle.read()

    with given("hub turned updates on, and then settings.json stops parsing"):
        claude.adds_hub()
        set_up(home)
        home.install()
        good = read()
        write("{ not json")
    with when("hub applies, and the user turns the part off"):
        outputs = [apply(home), home.step("off", PART).stdout]
    with then("each time the file stays as it is, with one line that names it"):
        assert read() == "{ not json"
        for printed in outputs:
            lines = [line for line in printed.splitlines() if label in line]
            assert len(lines) == 1 and claude.settings_path in lines[0], printed
        assert stored(home)["value"] == "off"
    with when("the file parses again, and hub applies"):
        write(good)
        printed = apply(home)
    with then("the off takes effect now"):
        assert claude.entry() == off() and label not in printed
    with when("it breaks once more, and the user uninstalls hub"):
        home.step("on", PART)
        write("[]")
        printed = home.step("uninstall").stdout
    with then("uninstall leaves it alone too, and says that updates stay as they are"):
        assert read() == "[]"
        lines = [line for line in printed.splitlines() if label in line]
        assert len(lines) == 1 and "stays as it is" in lines[0], printed


@pytest.mark.parametrize("variable", OPT_OUTS)
def test_an_opt_out_variable_keeps_hub_from_writing(home, variable):
    claude = ClaudeCode(home)
    with given(f"{variable} is set, and hub is new"):
        claude.adds_hub()
        home.env[variable] = "1"
        home.install()
    with then("before setup hub writes nothing"):
        assert claude.entry() == {"source": HUB}
    with when("hub applies after setup"):
        set_up(home)
        printed = apply(home)
    with then("the part goes off with one line that names the variable"):
        assert f"{variable} is set, so self_update is now off." in printed, printed
        assert claude.entry() == {"source": HUB} and stored(home)["value"] == "off"
    with when("the variable goes, and the user turns the part on"):
        del home.env[variable]
        home.step("on", PART)
    with then("updates are on"):
        assert claude.entry() == on()
    with when("in a hub that wrote true by default, the variable shows up in the settings' env block"):
        data = home.settings()
        del data["flags"][PART]
        home.write_json(home.user_file, data)
        apply(home)
        claude.starts()
        home.write_json(claude.settings_path, {**claude.settings(), "env": {variable: "true"}})
        printed = apply(home)
    with then("the part goes off, and hub takes its true back"):
        assert f"{variable} is set, so self_update is now off." in printed, printed
        assert claude.entry() == off()
    with when("the user says turn on self_update in a chat while the variable is set, and hub applies"):
        printed = say_in_chat(home, "on", PART)
        later = apply(home)
    with then("the part stays on, and the answer says that the variable still stops Claude Code"):
        assert claude.entry() == on() and "is now off" not in later, later
        assert f"{variable} is set, so Claude Code updates no plugin" in printed and ON_LINE not in printed, printed


@pytest.mark.parametrize("variable", OPT_OUTS)
def test_a_variable_that_forces_plugin_updates_outranks_an_opt_out_variable(home, variable):
    claude = ClaudeCode(home)
    with given(f"{variable} is set, and FORCE_AUTOUPDATE_PLUGINS too, so Claude Code still updates plugins"):
        claude.adds_hub()
        home.env.update({variable: "1", "FORCE_AUTOUPDATE_PLUGINS": "1"})
        set_up(home)
    with when("hub installs and a chat starts"):
        home.install()
        started = session_start(home)
    with then("updates are on, and the chat says so"):
        assert claude.entry() == on() and stored(home) is None and shown(started) == ON_LINE
    with when("the force is set to 0, and hub applies"):
        home.env["FORCE_AUTOUPDATE_PLUGINS"] = "0"
        printed = apply(home)
    with then("the part goes off with one line that names the variable"):
        assert f"{variable} is set, so self_update is now off." in printed and claude.entry() == off(), printed


def test_the_readme_and_the_security_page_say_what_an_update_means():
    with given("the public pages"):
        pages = {}
        for name in ("README.md", "SECURITY.md", "CONTRIBUTING.md", INSTALL_PAGE, FLAGS_PAGE):
            with open(os.path.join(REPO, name), encoding="utf-8") as handle:
                pages[name] = handle.read()
    with then("the README, its install page and the security page say that a version arrives before it is read, "
              "and how to stop that"):
        for name in ("README.md", INSTALL_PAGE, "SECURITY.md"):
            assert "before you read" in pages[name] and "turn off self_update" in pages[name], name
    with and_("they say that hub's marketplace stays off after an uninstall"):
        assert "stays off after you uninstall hub" in pages[INSTALL_PAGE]
    with and_("the feature flags page and the security page say that hub leaves a marketplace with other plugins "
              "to the user"):
        for name in (FLAGS_PAGE, "SECURITY.md"):
            assert "offers other plugins too" in pages[name], name
    with and_("the guide names the three parts that start on and change something outside hub"):
        assert "Three parts start on although they change something outside hub." in pages["CONTRIBUTING.md"]
        assert "`self_update`" in pages["CONTRIBUTING.md"]


def test_a_second_off_names_the_users_own_true_again_and_a_show_gives_no_false_reason(home):
    claude = in_use(home)
    with given("the user had turned updates on under /plugin, and turned the part off"):
        home.step("off", PART)
        claude.toggled(True)
        home.step("on", PART)
        first = home.step("off", PART).stdout
    with when("the user says turn it off again"):
        second = home.step("off", PART).stdout
    with then("the second answer also says that Claude Code still updates hub, and an apply says nothing"):
        for printed in (first, second):
            assert printed.count("Claude Code still updates hub by itself.") == 1, printed
        assert claude.entry() == on() and "still updates" not in apply(home)
    with when("the user's own false is replaced by a turn on, and they ask what hub has"):
        claude.toggled(False)
        apply(home)
        home.step("on", PART)
        shown_now = home.step("show").stdout
    with then("the change is there, with no reason the user never gave"):
        assert PART in shown_now and "autoUpdate was false before" not in shown_now


def test_a_chat_start_works_while_settings_json_can_not_be_read(home):
    claude = in_use(home)
    with given("hub turned updates on, the user set false under /plugin, and then nobody may read settings.json"):
        usual = session_start(home).output
        claude.toggled(False)
        claude.starts()
        os.chmod(claude.settings_path, 0)
    try:
        with when("a chat starts, and hub applies"):
            started = session_start(home)
            printed = apply(home)
        with then("the chat start answers as before, with no error, and the apply says which file it can not read"):
            assert started.output == usual and not home.errors()
            assert claude.settings_path in printed
    finally:
        os.chmod(claude.settings_path, 0o600)


@pytest.mark.parametrize("damaged", ["", "null", "{}", '{"keys": 3}', '{"keys": [1, {"key": "x"}]}'])
def test_hub_applies_with_a_damaged_record_of_the_settings_it_wrote(home, damaged):
    with given("hub wrote its settings keys, and its record of that is damaged"):
        claude = in_use(home)
        before = claude.settings()
        with open(os.path.join(home.state, "keys.json"), "w") as handle:
            handle.write(damaged)
    with when("hub applies and a part changes"):
        apply(home)
        home.step("off", "tier_rule")
        home.step("on", "tier_rule")
    with then("both work, and the settings stay as they were"):
        assert claude.settings() == before and not home.errors()


def test_remote_control_stays_on_while_hub_can_not_write_the_settings_folder(home):
    claude = ClaudeCode(home)
    folder, key = os.path.join(home.root, "dotfiles"), "remoteControlAtStartup"
    line = f"hub could not write {claude.settings_path}, so {key} stays as it is."
    with given("settings.json is a link into a folder that hub can not write"):
        claude.adds_hub()
        os.makedirs(folder)
        shutil.move(claude.settings_path, os.path.join(folder, "settings.json"))
        os.symlink(os.path.join(folder, "settings.json"), claude.settings_path)
        os.chmod(folder, 0o555)
    try:
        with when("hub is installed, applies again, and a chat starts"):
            home.install()
            printed = apply(home)
            session_start(home)  # it fails on a logged error
        with then("it says once what it could not write, and the part is not turned off"):
            assert printed.count(line) == 1 and "remote_control is now off" not in printed, printed
            assert key not in claude.settings() and not home.errors()
        with when("hub can write the folder again, and applies"):
            os.chmod(folder, 0o755)
            printed = apply(home)
        with then("the setting is on, as the part asks"):
            assert claude.settings()[key] is True and line not in printed
        with when("the folder is closed again, and the user turns the part off"):
            os.chmod(folder, 0o555)
            printed = home.step("off", "remote_control").stdout
        with then("the answer says that the setting stays"):
            assert line in printed and claude.settings()[key] is True, printed
        with when("the folder is open again, and hub applies"):
            os.chmod(folder, 0o755)
            apply(home)
        with then("hub's value is gone"):
            assert key not in claude.settings()
    finally:
        os.chmod(folder, 0o755)

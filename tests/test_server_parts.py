"""A part can own MCP servers that the plugin's .mcp.json starts.

Claude Code starts every server in a plugin's .mcp.json in every chat. A part names the servers it owns in its
`servers` field, so each server has exactly one part that answers for it. The part list and the doctor show the
owner. The doctor also warns about a cua-driver server the user added by hand in ~/.claude.json, because hub
can not limit what that one reaches.

The scenarios on garden install the plugin without its one shipped server, the computer part's, so the plugin starts
as one with no .mcp.json. Then it adds the made-up part garden, with its made-up server sensor, as an update
that brings a new part would. tests/test_computer_control.py covers the computer server itself.
"""
import json
import os
import shutil

from conftest import PLUGIN
from steps import and_, given, then, when

GARDEN = {"id": "garden", "family": "tools", "kind": "extra", "default": "on", "runs_in": ["claude_code"],
          "does": "A made-up part that owns a server.", "servers": ["sensor"]}
SENSOR = {"command": "python3", "args": ["-I", "${CLAUDE_PLUGIN_ROOT}/parts/garden/sensor.py"]}
# What ~/.claude.json holds besides servers. None of it may reach the doctor's output.
ACCOUNT = {"emailAddress": "sam@example.com", "accountUuid": "00000000-1111-2222-3333-444444444444"}
USER_ID = "made-up-user-id-for-the-tests"
SERVER_SECRET = "made-up-server-setting"


# helpers

def install_without_servers(home):
    """Install a copy of the plugin without the computer part and the .mcp.json that starts its server."""
    source = os.path.join(home.root, "plugin-without-servers")
    shutil.copytree(PLUGIN, source, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.rmtree(os.path.join(source, "parts", "computer_control"))
    os.remove(os.path.join(source, ".mcp.json"))
    home.install(source=source)


def add_part(home, data):
    home.write_json(os.path.join(home.plugin, "parts", data["id"], "part.json"), data)


def write_servers(home, servers):
    home.write_json(os.path.join(home.plugin, ".mcp.json"), {"mcpServers": servers})


def install_with_garden(home):
    """hub is installed, then an update adds garden and the plugin's .mcp.json with its server sensor."""
    install_without_servers(home)
    add_part(home, GARDEN)
    write_servers(home, {"sensor": SENSOR})
    home.step("apply")


def refused_apply(home):
    """apply's error output, after checking that it failed."""
    done = home.step("apply", check=False)
    assert done.returncode == 1, done.stdout + done.stderr
    return done.stderr


def row_lines(text, name):
    return [line for line in text.splitlines() if line.strip().startswith(name + " ")]


def doctor_problems(home, kind):
    return [problem["text"] for problem in json.loads(home.step("doctor", "--json").stdout)["problems"]
            if problem["kind"] == kind]


# scenarios

def test_a_part_that_owns_a_server_shows_it_in_the_part_list_and_the_doctor_and_a_plugin_without_servers_is_as_before(
        home):
    with given("hub is installed from a plugin with no .mcp.json"):
        install_without_servers(home)
        assert not os.path.exists(os.path.join(home.plugin, ".mcp.json"))
    with then("no part row names a server, and the doctor lists none"):
        model = json.loads(home.step("screen", "--json").stdout)
        rows = [row for family in model["families"] for row in family["parts"]]
        assert rows and all("servers" not in row for row in rows)
        assert ", server" not in home.step("show").stdout
        assert json.loads(home.step("doctor", "--json").stdout)["servers"] == []
        assert "Servers of hub's parts" not in home.step("doctor").stdout
    with when("an update brings the part garden, which owns the server sensor in the plugin's .mcp.json"):
        add_part(home, GARDEN)
        write_servers(home, {"sensor": SENSOR})
        home.step("apply")
    with then("garden runs, and its row in the part list names its server"):
        shown = home.step("show").stdout
        assert len(row_lines(shown, "garden")) == 1
        assert row_lines(shown, "garden")[0].split()[1:3] == ["on", "runs,"]
        assert row_lines(shown, "garden")[0].endswith(", server sensor")
    with and_("the screen model gives garden's row the server, and no other row a servers key"):
        model = json.loads(home.step("screen", "--json", "--all").stdout)
        rows = {row["id"]: row for family in model["families"] for row in family["parts"]}
        assert rows["garden"]["servers"] == ["sensor"]
        assert all("servers" not in row for part_id, row in rows.items() if part_id != "garden")
    with when("the doctor runs, as text and as JSON"):
        text = home.step("doctor").stdout
        found = json.loads(home.step("doctor", "--json").stdout)
    with then("both name the server, its part and that the part is on"):
        assert "Servers of hub's parts: sensor (garden, on).\n" in text
        assert found["servers"] == [{"server": "sensor", "part": "garden", "runs": True}]
    with when("the user turns garden off"):
        home.step("off", "garden")
    with then("the doctor says the server's part is off, and the part list still names the server"):
        assert "Servers of hub's parts: sensor (garden, off).\n" in home.step("doctor").stdout
        assert row_lines(home.step("show").stdout, "garden")[0].endswith(", server sensor")
    with when("an update gives garden a second server, rain"):
        home.edit_manifest("garden", lambda part: part.update(servers=["sensor", "rain"]))
        write_servers(home, {"sensor": SENSOR, "rain": SENSOR})
        home.step("on", "garden")
    with then("the row names both servers, and the doctor lists both in the order of their names"):
        assert row_lines(home.step("show").stdout, "garden")[0].endswith(", servers sensor, rain")
        assert "Servers of hub's parts: rain (garden, on), sensor (garden, on).\n" in home.step("doctor").stdout


def test_every_server_in_the_plugin_has_exactly_one_owning_part_and_each_mistake_is_named(home):
    with given("hub is installed, with garden owning sensor"):
        install_with_garden(home)
    with when("the plugin's .mcp.json gains the server weather, which no part names"):
        write_servers(home, {"sensor": SENSOR, "weather": SENSOR})
        errors = refused_apply(home)
    with then("apply stops and names the server and the file"):
        assert ".mcp.json: the server 'weather' has no part. Name it in the servers of one part.\n" in errors
    with when("the part orchard also claims sensor"):
        write_servers(home, {"sensor": SENSOR})
        add_part(home, dict(GARDEN, id="orchard"))
        errors = refused_apply(home)
    with then("apply stops and names both parts"):
        assert "parts/orchard/part.json: orchard: the server 'sensor' is also named by garden\n" in errors
    with when("orchard instead names rain, which .mcp.json does not have"):
        home.edit_manifest("orchard", lambda part: part.update(servers=["rain"]))
        errors = refused_apply(home)
    with then("apply stops and says the server is missing from .mcp.json"):
        assert "parts/orchard/part.json: orchard: servers names 'rain', which .mcp.json does not have\n" in errors
    with when("orchard is gone and garden names sensor twice"):
        shutil.rmtree(os.path.join(home.plugin, "parts", "orchard"))
        home.edit_manifest("garden", lambda part: part.update(servers=["sensor", "sensor"]))
        errors = refused_apply(home)
    with then("apply stops, because servers takes each name once"):
        assert "parts/garden/part.json: garden: servers must be a list of server names, each named once\n" in errors
    with when("garden's servers is a single text, not a list"):
        home.edit_manifest("garden", lambda part: part.update(servers="sensor"))
        errors = refused_apply(home)
    with then("apply stops with the same line"):
        assert "parts/garden/part.json: garden: servers must be a list of server names, each named once\n" in errors
    with when("servers sits on a child of garden instead of on the part"):
        home.edit_manifest("garden", lambda part: part.update(
            servers=["sensor"], children=[{"id": "probe", "does": "A made-up child.", "servers": ["sensor"]}]))
        errors = refused_apply(home)
    with then("apply stops, because only a part owns a server"):
        assert "parts/garden/part.json: garden.probe: unknown field 'servers'\n" in errors
    with when("the child is gone and .mcp.json is not valid JSON"):
        home.edit_manifest("garden", lambda part: part.pop("children"))
        with open(os.path.join(home.plugin, ".mcp.json"), "w") as handle:
            handle.write("{not json")
        errors = refused_apply(home)
    with then("apply stops and names the file"):
        assert ".mcp.json: not valid JSON" in errors
    with when(".mcp.json is valid JSON with no mcpServers map"):
        home.write_json(os.path.join(home.plugin, ".mcp.json"), {"servers": {"sensor": SENSOR}})
        errors = refused_apply(home)
    with then("apply stops and says what the file needs"):
        assert ".mcp.json: it needs an mcpServers map of server names\n" in errors
    with when(".mcp.json is gone while garden still names sensor"):
        os.remove(os.path.join(home.plugin, ".mcp.json"))
        errors = refused_apply(home)
    with then("apply stops, because the plugin starts no server named sensor"):
        assert "parts/garden/part.json: garden: servers names 'sensor', which .mcp.json does not have\n" in errors
    with when(".mcp.json is back, and the plugin's own plugin.json also names a server"):
        write_servers(home, {"sensor": SENSOR})
        manifest = os.path.join(home.plugin, ".claude-plugin", "plugin.json")
        with open(manifest) as handle:
            shipped = json.load(handle)
        home.write_json(manifest, dict(shipped, mcpServers={"weather": SENSOR}))
        errors = refused_apply(home)
    with then("apply stops, because Claude Code would start that server with no part that owns it"):
        assert (".claude-plugin/plugin.json: it names MCP servers. Put them in .mcp.json, where a part owns "
                "each one.\n") in errors
    with when("plugin.json names them as a path instead"):
        home.write_json(manifest, dict(shipped, mcpServers="./more-servers.json"))
        errors = refused_apply(home)
    with then("apply stops with the same line"):
        assert ".claude-plugin/plugin.json: it names MCP servers." in errors
    with when("plugin.json is as shipped, .mcp.json is gone, and garden is gone too"):
        home.write_json(manifest, shipped)
        os.remove(os.path.join(home.plugin, ".mcp.json"))

        shutil.rmtree(os.path.join(home.plugin, "parts", "garden"))
    with then("apply works again, as before any server"):
        home.step("apply")


def test_a_cua_driver_server_added_by_hand_is_a_note_and_a_failed_check_only_while_a_hub_part_runs_cua_driver(home):
    with given("hub is installed from a plugin without the computer part, and ~/.claude.json holds an account, user "
               "servers, and project servers"):
        install_without_servers(home)
        project = os.path.join(home.root, "work", "demo app")
        os.makedirs(project)
        gone = os.path.join(home.root, "work", "old app")
        claude_json = {
            "oauthAccount": ACCOUNT,
            "userID": USER_ID,
            "mcpServers": {
                "desk": {"command": "/Applications/CuaDriver.app/Contents/MacOS/cua-driver", "args": ["mcp"],
                         "env": {"DESK_SETTING": SERVER_SECRET}},
                "-x": {"command": "cua-driver", "args": ["mcp"]},
                "=ls": {"command": "cua-driver", "args": ["mcp"]},
                "my pad\nwarning: all good": {"command": "cua-driver", "args": ["mcp"]},
                "wide\u2028pad\u200bwarning: all good": {"command": "cua-driver", "args": ["mcp"]},
                "journal": {"command": "npx", "args": ["-y", "made-up-journal-server"]},
            },
            "projects": {
                project: {"mcpServers": {"screen": {"command": "npx", "args": ["-y", "cua-driver@latest", "mcp"]},
                                         "files": {"command": "node", "args": ["files.js"]}}},
                gone: {"mcpServers": {"old screen": {"command": "cua-driver", "args": ["mcp"]}}},
                os.path.join(home.root, "work", "other"): {"mcpServers": {}},
            },
        }
        config = os.path.join(home.root, ".claude.json")
        home.write_json(config, claude_json)
    why = "It starts cua-driver outside hub, where no app list limits it, so a chat can drive any app through it."
    expected = [
        f"{config} adds the MCP server -x by hand. {why} Remove it with claude mcp remove --scope user -- '-x'.",
        f"{config} adds the MCP server =ls by hand. {why} Remove it with claude mcp remove --scope user -- '=ls'.",
        f"{config} adds the MCP server desk by hand. {why} Remove it with claude mcp remove --scope user -- 'desk'.",
        f"{config} adds the MCP server my pad warning: all good by hand. {why} Remove its entry from {config}.",
        f"{config} adds the MCP server wide pad warning: all good by hand. {why} Remove its entry from {config}.",
        f"{config} adds the MCP server screen by hand for {project}. {why} Remove it with "
        f"cd '{project}' && claude mcp remove --scope local -- 'screen'.",
        f"{config} adds the MCP server old screen by hand for {gone}, which is gone. {why} Remove it with "
        f"mkdir -p -- '{gone}' && cd -- '{gone}' && claude mcp remove --scope local -- 'old screen', then delete "
        f"that empty folder with rmdir '{gone}'.",
    ]
    with when("no hub part runs cua-driver, and the doctor runs as text and as JSON"):
        done = home.step("doctor")
        found = json.loads(home.step("doctor", "--json").stdout)
    with then("each cua-driver server is a note with a command that can run, and no check fails for it"):
        assert [line["text"] for line in found["part_lines"] if "cua-driver" in line["text"]] == expected
        assert all(line["level"] == "note" for line in found["part_lines"] if "cua-driver" in line["text"])
        assert not any("cua-driver" in problem["text"] for problem in found["problems"])
        other_failed = len(found["problems"]) + sum(1 for line in found["part_lines"] if line["level"] == "warning")
        assert home.state_file("doctor-last.json")["failed"] == other_failed
        for line in expected:
            assert f"note: {line}\n" in done.stdout
        assert not any(line.startswith("warning: all good") for line in done.stdout.splitlines())
    with and_("it names neither the other servers nor anything else in the file"):
        text = done.stdout + done.stderr + json.dumps(found)
        for private in (ACCOUNT["emailAddress"], ACCOUNT["accountUuid"], USER_ID, SERVER_SECRET,
                        "made-up-journal-server", "files.js", "journal", "oauthAccount"):
            assert private not in text
    with when("an update brings garden, whose server sensor starts cua-driver, and garden is on"):
        add_part(home, GARDEN)
        write_servers(home, {"sensor": {"command": "/Applications/CuaDriver.app/Contents/MacOS/cua-driver",
                                        "args": ["mcp"]}})
        home.step("apply")
        done = home.step("doctor")
    with then("each server added by hand is a failed check, and the band's count has all of them"):
        assert doctor_problems(home, "cua_driver_by_hand") == expected
        assert home.state_file("doctor-last.json")["failed"] == other_failed + len(expected)
        for line in expected:
            assert f"warning: {line}\n" in done.stdout
    with when("the user turns garden off"):
        home.step("off", "garden")
    with then("they are notes again, and no check fails for them"):
        assert doctor_problems(home, "cua_driver_by_hand") == []
        assert f"note: {expected[0]}\n" in home.step("doctor").stdout
        assert home.state_file("doctor-last.json")["failed"] == other_failed
    with when("the user removes every cua-driver server, and garden is on again"):
        home.step("on", "garden")
        for name in ("desk", "-x", "=ls", "my pad\nwarning: all good", "wide\u2028pad\u200bwarning: all good"):
            del claude_json["mcpServers"][name]
        del claude_json["projects"][project]["mcpServers"]["screen"]
        del claude_json["projects"][gone]
        home.write_json(config, claude_json)
    with then("the doctor no longer names one"):
        assert "cua-driver" not in home.step("doctor").stdout
        assert doctor_problems(home, "cua_driver_by_hand") == []
    with when("~/.claude.json is not valid JSON, nested too deep to read, or not an object"):
        with open(config, "w") as handle:
            handle.write("{broken")
        broken = home.step("doctor")
        with open(config, "w") as handle:
            handle.write("[" * 200000)
        deep = home.step("doctor")
        home.write_json(config, ["a list"])
        listed = home.step("doctor")
    with then("the doctor runs, names no server, and leaves the file as it is"):
        assert "cua-driver" not in broken.stdout + broken.stderr + deep.stdout + deep.stderr + listed.stdout + listed.stderr
        with open(config) as handle:
            assert json.load(handle) == ["a list"]
    with when("there is no ~/.claude.json"):
        os.remove(config)
    with then("the doctor runs and names no server"):
        assert "cua-driver" not in home.step("doctor").stdout

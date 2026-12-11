"""Where a chat, the coordinator and hub's agents keep the notes other chats and agents need.

A chat's notes live in its own section of the project ledger, written with
hub's ledger append. Each project keeps its own ledger, made by its first
item, and the coordinator's project ledger keeps one pointer line for each
other project that has one. hub's agents read the section their brief names.
Agents that may write add a new rule there themselves, with the ledger append
command their brief names; read-only agents send it to the main chat. Agent
texts name no step, so their links still point at the shipped files. No hub
text sends a chat or an agent to a separate live notes file.
"""
import os

from conftest import DASH
from steps import and_, given, then, when

NOTES = "coordinator.instructions.notes_in_ledger"
WRITERS = ("builder", "worker", "scout")
READERS = ("critic", "reviewer", "researcher", "planner")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def step_words(home):
    return "python3 -I " + os.path.join(home.plugin, "lib", "hub_switch.py")


def shipped(home, part, *names):
    return read(os.path.join(home.plugin, "parts", part, *names))


def section(text, flag_id):
    return text.split(f"<!-- hub:section {flag_id} -->\n")[1].split("<!-- hub:end -->")[0].strip()


def installed_skill(home, name):
    return read(os.path.join(home.root, ".claude", "skills", name, "SKILL.md"))


def installed_agent(home, part):
    return read(os.path.join(home.root, ".claude", "agents", f"hub-{part}.md"))


def test_the_coordinator_keeps_its_notes_in_its_ledger_section_and_each_project_gets_its_own_ledger(home):
    with given("hub is applied with the coordinator on"):
        home.install()
        home.step("on", "coordinator")
        wanted = section(shipped(home, "coordinator", "skill", "SKILL.md"), NOTES)
    with then("the shipped section writes notes with the ledger commands, one dated line each"):
        assert "{{step}} ledger append" in wanted and "{{step}} ledger remove" in wanted
        assert "own section" in wanted and "dated" in wanted
        assert DASH not in wanted
    with and_("it says each project has its own ledger, made by its first item, with one pointer line per project"):
        assert "first" in wanted and "pointer line" in wanted
    with when("the coordinator's skill is read as installed"):
        copy = installed_skill(home, "hub-coordinator")
    with then("it holds the section with the step filled in, and no line sends notes to live notes"):
        assert wanted.replace("{{step}}", step_words(home)) in copy
        assert "live notes" not in copy.lower()
    with and_("the coordinator looks for earlier answers in the ledger, and its own ledger lines are its exception"):
        assert "earlier answer in the ledger" in copy
        assert "Your own ledger lines and memory are the exception" in copy
    with and_("topic chats name the ledger, their section and the filled-in ledger append step in each brief"):
        assert (f"name that ledger, your section and the `{step_words(home)} ledger append` command "
                "in each agent's brief") in copy
    with when(f"the user turns off {NOTES}"):
        home.step("off", NOTES)
    with then("the section leaves the skill, and the other sections stay"):
        copy = installed_skill(home, "hub-coordinator")
        assert wanted.replace("{{step}}", step_words(home)) not in copy
        assert section(shipped(home, "coordinator", "skill", "SKILL.md"),
                       "coordinator.instructions.forward").replace("{{step}}", step_words(home)) in copy


def test_hub_agents_read_their_chats_ledger_section_and_only_writers_add_to_it(home):
    with given("hub is applied with every tier agent on"):
        home.install()
        for part in WRITERS + READERS:
            home.step("on", part)
    for part in WRITERS:
        with then(f"{part} reads the section its brief names and adds a new rule with the ledger append its brief names"):
            text = installed_agent(home, part)
            notes = section(shipped(home, part, "agent.md"), f"{part}.instructions.chat_notes")
            assert notes in text
            assert "the `ledger append` command your brief names" in notes
            assert "Never start a notes or state file" in text
            assert DASH not in notes and "live notes" not in text.lower()
        with and_(f"{part}'s agent file still links straight to the shipped one, since its text names no step"):
            assert "{{step}}" not in notes
            link = os.path.join(home.root, ".claude", "agents", f"hub-{part}.md")
            assert os.readlink(link) == os.path.join(home.plugin, "parts", part, "agent.md")
    for part in READERS:
        with then(f"{part} reads the section but changes no file, and sends a new rule to the main chat"):
            text = installed_agent(home, part)
            notes = section(shipped(home, part, "agent.md"), f"{part}.instructions.chat_notes")
            assert notes in text
            assert "ledger append" not in text and "main chat" in notes
            assert DASH not in notes and "live notes" not in text.lower()
    with when("the user turns off builder.instructions.chat_notes"):
        home.step("off", "builder.instructions.chat_notes")
    with then("builder's ledger line goes, and its other sections stay"):
        text = installed_agent(home, "builder")
        assert "ledger append" not in text
        assert "Review your own diff before you report" in text

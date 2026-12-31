"""Slice 2: start text and links.

Every scenario runs the real step, the dispatcher and the slot hooks as
processes in a temporary HOME. Links and copies land in that HOME's ~/.claude
folder.
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

from chats import Chats
from conftest import PLUGIN, load_fixture
from steps import and_, given, then, when

SLOTS = 8
SLOT_LIMIT = 10_000
MARKER = "<!-- hub:"
GARDEN = "00000000-0000-4000-8000-0000000000d1"
PORCH = "00000000-0000-4000-8000-0000000000d2"
SIGN_IN_CODE = "working_rules.judgement.send_the_sign_in_code"
OPEN_THE_PAGE = ("Before you ask the user for a fact or a sign-in, look in their own data and try the step in your "
                 "own tab in their Chrome, since they may be signed in already.")


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


# helpers

def agent_link(home, part):
    return os.path.join(home.root, ".claude", "agents", f"hub-{part}.md")


def text_of(home, part, name):
    with open(os.path.join(home.plugin, "parts", part, "text", name)) as handle:
        return handle.read().strip()


def read(path):
    with open(path) as handle:
        return handle.read()


def front_matter(path):
    lines = read(path).split("---\n")[1].strip().splitlines()
    return dict(line.split(": ", 1) for line in lines)


def applies(home):
    path = os.path.join(home.state, "applies.jsonl")
    return len(read(path).splitlines()) if os.path.exists(path) else 0


def slot_files(home, tool):
    folder = os.path.join(home.state, "slots", tool)
    return [read(os.path.join(folder, f"{number}.md")) for number in range(1, SLOTS + 1)]


def hooks_in_order(home, session, first_script, *arguments):
    """Run the first named hook, then the dispatcher, for one Claude Code session start."""
    data = load_fixture("claude_code", "SessionStart.json")
    data.update(cwd=home.work, session_id=session)
    lib = os.path.join(home.plugin, "lib", "hub")
    for script, extra in ((first_script, arguments), ("dispatch.py", ("SessionStart",))):
        home.run([sys.executable, "-I", os.path.join(lib, script), *extra], stdin=json.dumps(data))
    assert not home.errors(), home.errors()


def session_start(home, tool="claude_code", session=None):
    """Start every SessionStart hook at once, for the recorded chat or the one with that session id.
    Returns (start text, dispatcher output)."""
    data = load_fixture("claude_code", "SessionStart.json")
    data["cwd"] = home.work
    if session is not None:
        data["session_id"] = session
    lib = os.path.join(home.plugin, "lib", "hub")
    commands = [[sys.executable, "-I", os.path.join(lib, "dispatch.py"), "SessionStart"]]
    commands += [[sys.executable, "-I", os.path.join(lib, "slot_hook.py"), str(number)]
                 for number in range(1, SLOTS + 1)]
    processes = [subprocess.Popen(command, cwd=home.work, env=home.env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for command in commands]
    outputs = []
    for process in processes:
        stdout, stderr = process.communicate(json.dumps(data), timeout=60)
        assert process.returncode == 0, stderr
        outputs.append(json.loads(stdout) if stdout.strip() else {})
    assert not home.errors(), home.errors()
    texts = [output.get("hookSpecificOutput", {}).get("additionalContext", "") for output in outputs[1:]]
    return "\n\n".join(text for text in texts if text), outputs[0]


def tier_texts(home):
    names = ["delegate_when", "higher_tier_when_unsure", "rerun_one_up", "check_claims",
             "public_needs_yes", "description_prefix"]
    return {name: text_of(home, "tier_rule", f"{name}.md") for name in names}


def add_part(home, part_id, data, files):
    folder = os.path.join(home.plugin, "parts", part_id)
    os.makedirs(folder)
    for name, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(folder, name)), exist_ok=True)
        with open(os.path.join(folder, name), "w") as handle:
            handle.write(text)
    home.write_json(os.path.join(folder, "part.json"), dict({"id": part_id}, **data))


# scenarios

def test_turning_off_one_tier_rule_sentence_removes_only_that_sentence_from_the_start_text(home):
    with given("hub is installed with scout, and the user turned builder and the tier rule on"):
        home.switch_on("builder", "tier_rule")
        home.install()
        sentences = tier_texts(home)
        before, _ = session_start(home)
        assert all(text in before for text in sentences.values())
        shown_before = home.show()["start_text"]
        count = applies(home)
    with when('the user runs "hub off tier_rule.check_claims"'):
        home.step("off", "tier_rule.check_claims")
    with and_("a SessionStart starts the dispatcher and the eight slot hooks at once"):
        after, _ = session_start(home)
    with then("the slots hold every other tier rule sentence, whole and in tree order"):
        assert sentences["check_claims"] not in after
        kept = [text for name, text in sentences.items() if name != "check_claims"]
        positions = [after.index(text) for text in kept]
        assert positions == sorted(positions)
    with and_('apply ran once, and the start text in "hub show --json" is shorter by that sentence'):
        assert applies(home) == count + 1
        shown_after = home.show()["start_text"]
        assert shown_after == after
        assert sentences["check_claims"] in shown_before and sentences["check_claims"] not in shown_after
        assert len(shown_before) - len(shown_after) >= len(sentences["check_claims"])
    with when("the user edits the settings file by hand and nine hooks start at once"):
        data = home.settings()
        data["flags"]["tier_rule.rerun_one_up"] = {"by": "user", "value": "off"}
        home.write_json(home.user_file, data)
        count = applies(home)
        edited, _ = session_start(home)
    with then("the first hook applies once, and every slot hook prints the new set"):
        assert applies(home) == count + 1
        assert sentences["rerun_one_up"] not in edited
        assert edited == home.show()["start_text"]


def test_risky_steps_get_their_own_small_call_and_the_coordinator_relays_only_the_users_words(home):
    link = os.path.join(home.root, ".claude", "skills", "hub-coordinator", "SKILL.md")
    with given("the user turned builder, the tier rule and the coordinator on"):
        home.switch_on("builder", "tier_rule", "coordinator")
        home.install()
    with when("a chat starts"):
        text, _ = session_start(home)
    with then("its start text gives each delete, teardown, push or merge its own small tool call"):
        rule = text_of(home, "tier_rule", "risky_steps.md")
        assert rule in text
        assert "delete, teardown, push or merge in its own small tool call" in rule
        assert "agent call" not in rule
        assert "one literal target" in rule and "every agent brief" in rule
    with and_("a public step stays with the main chat, and an order it needs is quoted with its time"):
        assert "public step" in rule and "stays with the main chat" in rule
        assert "when it needs the user's order, that order is quoted with its time" in rule
        delete = [sentence for sentence in rule.split(". ") if sentence.startswith("Delete")]
        assert delete == ["Delete by one absolute path, with no variable, glob, ../ or cd in the same call"]
    with and_("it says how to write and stop, so a safety check can read the step"):
        assert "Write tool, not a heredoc" in rule
        assert "by PID, never with pkill -f" in rule
    with and_("only a missing verdict from Claude Code's check is sent again, and a refusal stops and goes up"):
        assert "Only when Claude Code's permission check gives no verdict, send the same call once more, unchanged" in rule
        assert "A refusal is not a missing verdict" in rule
        assert "After that check refuses one of these steps, never send it again, in the same or new words" in rule
        assert "Stop and send the exact step to the coordinator, or to the user when none runs" in rule
        assert "An agent sends it to its main chat" in rule
        assert rule.index("no verdict") < rule.index("After that check refuses")
        refusal_sentences = [sentence for sentence in rule.split(". ") if "refus" in sentence]
        assert refusal_sentences and not [sentence for sentence in refusal_sentences
                                          if "once more" in sentence or "send the same" in sentence]
        assert text.index(text_of(home, "tier_rule", "public_needs_yes.md")) < text.index(rule)
    with and_("it names no person"):
        assert not {"his", "him", "HUB", "SETUP", "OSS"} & set(rule.replace(".", " ").replace(",", " ").split())
    with and_("the coordinator skill sends its own notes apart from the user's words, and never rewords a refused relay"):
        forward = read(link).split("## Forward the user's words")[1].split("## ")[0]
        assert '"From the user (<time it arrived>): <their words unchanged>"' in forward
        assert "in a separate message" in forward
        assert "never send it again in new words" in forward
    with when('the user runs "hub off tier_rule.risky_steps"'):
        home.step("off", "tier_rule.risky_steps")
        after, _ = session_start(home)
    with then("only that rule leaves the start text"):
        assert rule not in after
        assert all(sentence in after for sentence in tier_texts(home).values())


def test_a_new_chat_gets_the_open_the_page_sentence_once_at_the_start_of_the_code_rule_and_loses_it_when_lobby_switches_the_rule_off(home, chats):
    from test_text_limit import ALWAYS_LOADED_LIMIT, always_loaded, turn_everything_on  # it imports this module
    with given("every switch is on, and LOBBY is the coordinator chat"):
        turn_everything_on(home)
        home.step("set", "coordinator.name", "LOBBY")
        rule = text_of(home, "working_rules", "judgement_send_the_sign_in_code.md")
    with when("a new GARDEN chat starts"):
        garden, _ = session_start(home, session=GARDEN)
    with then("it gets the look-first and open-the-page sentence once, as the first words of the code rule"):
        assert rule.startswith("- " + OPEN_THE_PAGE)
        assert garden.count(OPEN_THE_PAGE) == 1 and rule in garden
    with and_("the chat tries in the user's own Chrome first and goes as far into the sign-in as it can"):
        assert rule.index(OPEN_THE_PAGE) < rule.index("Go as far into a sign-in") < rule.index("sends the code once")
    with and_("only then does it keep the sign-in tab open for the user and go on once signed in"):
        handover = rule[rule.index("sends the code once"):rule.index("Never fetch the code yourself")]
        assert "If the sign-in still needs them, leave the tab open, ask them to sign in there, naming the site" in handover
        assert "go on once the page shows they are signed in" in handover
    with and_("the code part of the rule is still there, and the start text stays under the limit"):
        assert "press the button that sends the code once" in rule and "never type a password" in rule
        assert len(always_loaded(home)) <= ALWAYS_LOADED_LIMIT
    with when("LOBBY switches the code rule off, and a new PORCH chat starts"):
        lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        code, out, err = lobby.run([sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"),
                                    "off", SIGN_IN_CODE])
        assert code == 0, out + err
        porch, _ = session_start(home, session=PORCH)
    with then("PORCH gets neither the sentence nor the code rule, and the other judgement rules stay"):
        assert OPEN_THE_PAGE not in porch and "Go as far into a sign-in" not in porch
        assert text_of(home, "working_rules", "judgement_check_before_blocked.md") in porch


def test_tier_rows_follow_the_agents_that_run(home):
    with given("the user turned every tier agent off except scout and builder"):
        home.install()
        for agent in ("researcher", "worker", "planner", "critic", "reviewer"):
            home.step("off", agent)
        text, _ = session_start(home)
    with then("the table has the mechanical and judgement rows only"):
        rows = [line for line in text.splitlines() if line.startswith("| ") and "---" not in line][1:]
        assert [row.split("|")[1].strip() for row in rows] == ["Mechanical", "Judgement"]
        assert "| scout | haiku |" in rows[0] and "| builder | opus | high |" in rows[1]
    with when("the user sets builder.model to sonnet"):
        home.step("set", "builder.model", "sonnet")
        text, _ = session_start(home)
    with then("the judgement row names sonnet at the next session start"):
        assert "| builder | sonnet | high |" in text
    with when("the user turns builder off"):
        home.step("off", "builder")
        text, _ = session_start(home)
    with then("the judgement row and ~/.claude/agents/hub-builder.md are gone"):
        assert "Judgement" not in text and "| Mechanical |" in text
        assert not os.path.lexists(agent_link(home, "builder"))
        assert os.path.islink(agent_link(home, "scout"))


def test_a_changed_agent_gets_a_built_copy_and_a_new_link_the_folder_watch_sees(home):
    with given("~/.claude/agents/hub-builder.md links to the shipped file, since the user turned builder on"):
        home.switch_on("builder")
        home.install()
        link = agent_link(home, "builder")
        shipped = os.path.join(home.plugin, "parts", "builder", "agent.md")
        assert os.readlink(link) == shipped
        inode = os.lstat(link).st_ino
        assert "builder.instructions.test_first" in read(shipped)
    with when("the user turns off builder.instructions.test_first"):
        home.step("off", "builder.instructions.test_first")
    with then("the link points at the built copy, with a new inode"):
        target = os.readlink(link)
        assert target == os.path.join(home.state, "built", "agents", "builder.md")
        assert os.lstat(link).st_ino != inode
    with and_("the copy lacks that section and every marker"):
        copy = read(target)
        assert MARKER not in copy
        removed = read(shipped).split("<!-- hub:section builder.instructions.test_first -->\n")[1]
        assert removed.split("<!-- hub:end -->")[0].strip() not in copy
        assert front_matter(target)["name"] == "builder"
        kept = read(shipped).split("<!-- hub:section builder.instructions.review_own_diff -->\n")[1]
        assert kept.split("<!-- hub:end -->")[0].strip() in copy
    with when("the user sets builder.effort to medium"):
        home.step("set", "builder.effort", "medium")
    with then("the copy's front matter carries the chosen value"):
        assert front_matter(link)["effort"] == "medium"
    with when("the user turns the section on again and sets the effort back"):
        home.step("on", "builder.instructions.test_first")
        home.step("set", "builder.effort", "high")
    with then("the link points at the shipped file"):
        assert os.readlink(link) == shipped


def test_apply_never_replaces_a_file_that_is_not_its_own_link(home):
    with given("the user's own file sits at ~/.claude/agents/hub-scout.md"):
        path = agent_link(home, "scout")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as handle:
            handle.write("---\nname: my-scout\ndescription: mine\n---\n\nMy own notes.\n")
    with when("the user turns builder on and apply runs"):
        home.switch_on("builder")
        home.install()
        result = home.step("apply")
    with then("the file is unchanged, one line names it, and the record has no entry for it"):
        assert not os.path.islink(path) and "My own notes." in read(path)
        lines = [line for line in result.stdout.splitlines() if path in line]
        assert len(lines) == 1
        assert path not in [entry["path"] for entry in home.state_file("links.json")["links"]]
        assert os.path.islink(agent_link(home, "builder"))


def replace_with_own_link(home, path, name):
    """Put the user's own link at path, pointing at a file of the user's outside hub."""
    mine = os.path.join(home.root, "my-agents", name)
    os.makedirs(os.path.dirname(mine), exist_ok=True)
    with open(mine, "w") as handle:
        handle.write(f"---\nname: {name}\ndescription: mine\n---\n\nMine.\n")
    os.unlink(path)
    os.symlink(mine, path)
    return mine


def test_a_users_own_link_at_a_recorded_path_is_never_replaced_or_deleted(home):
    with given("hub is installed with builder on, so the record holds its links"):
        home.switch_on("builder")
        home.install()
        recorded = {entry["path"] for entry in home.state_file("links.json")["links"]}
        assert {agent_link(home, "builder"), agent_link(home, "scout")} <= recorded
    with when("the user puts a link of their own at ~/.claude/agents/hub-builder.md and builder changes"):
        builder = replace_with_own_link(home, agent_link(home, "builder"), "builder")
        home.step("set", "builder.model", "sonnet")
    with then("the user's link still points at the user's file"):
        assert os.readlink(agent_link(home, "builder")) == builder
    with when("the user puts a link of their own at ~/.claude/agents/hub-scout.md and turns scout off"):
        scout = replace_with_own_link(home, agent_link(home, "scout"), "scout")
        home.step("off", "scout")
    with then("the user's link is still there"):
        assert os.readlink(agent_link(home, "scout")) == scout
    with when("the user uninstalls hub"):
        home.step("uninstall")
    with then("the user's links are unchanged"):
        assert os.readlink(agent_link(home, "builder")) == builder
        assert os.readlink(agent_link(home, "scout")) == scout


def test_a_users_agent_of_the_same_name_holds_the_hub_link_with_an_offer_to_switch(home):
    mine = os.path.join(home.root, ".claude", "agents", "builder.md")
    with given("the user's ~/.claude/agents/builder.md has the name builder"):
        os.makedirs(os.path.dirname(mine))
        with open(mine, "w") as handle:
            handle.write("---\nname: builder\ndescription: My builder\n---\n\nMine.\n")
    with when("the user turns hub's builder on and apply runs"):
        home.switch_on("builder")
        home.install()
        result = home.step("apply")
    with then("no hub-builder link is made, one line says why, and the offer is listed"):
        assert not os.path.lexists(agent_link(home, "builder"))
        assert len([line for line in result.stdout.splitlines() if mine in line]) == 1
        offers = home.step("offers").stdout
        assert "builder" in offers and mine in offers
    with when("the user takes the offer"):
        home.step("take", "builder")
    with then("the user's file is in the held folder and the hub link is there"):
        held = os.path.join(home.state, "held", "agents", "builder.md")
        assert not os.path.exists(mine) and read(held).endswith("Mine.\n")
        assert os.path.islink(agent_link(home, "builder"))
    with when("the user undoes it"):
        home.step("undo")
    with then("the user's file is back and the hub link is gone"):
        assert read(mine).endswith("Mine.\n") and not os.path.exists(held)
        assert not os.path.lexists(agent_link(home, "builder"))


def test_a_deleted_hub_link_becomes_a_pinned_off_with_one_line(home):
    with given("hub is installed and set up, with scout on"):
        home.install()
        home.write_json(home.user_file, {"version": 1, "flags": {}})
    with when("the user deletes ~/.claude/agents/hub-scout.md and apply runs"):
        os.unlink(agent_link(home, "scout"))
        result = home.step("apply")
    with then("scout is off by user, no link comes back, and one line says so"):
        assert home.settings()["flags"]["scout"] == {"by": "user", "value": "off"}
        assert not os.path.lexists(agent_link(home, "scout"))
        assert len([line for line in result.stdout.splitlines() if "scout" in line]) == 1
        home.step("apply")
        assert not os.path.lexists(agent_link(home, "scout"))


def test_a_hub_link_deleted_between_sessions_is_seen_at_the_next_session_start(home):
    with given("hub is installed and set up, with scout on"):
        home.install()
        home.write_json(home.user_file, {"version": 1, "flags": {}})
    with when("the user deletes the scout link and a session starts"):
        os.unlink(agent_link(home, "scout"))
        text, _ = session_start(home)
    with then("scout is off by user and its row is gone"):
        assert home.settings()["flags"]["scout"] == {"by": "user", "value": "off"}
        assert "Mechanical" not in text


def test_text_that_needs_more_than_eight_slots_makes_the_doctor_warn(home):
    pieces = {f"piece_{number:02d}": f"Piece {number:02d}. " + "x" * 7_500 for number in range(12)}
    with given("a fixture part in the test's plugin copy with 90,000 characters of start text"):
        shutil.copytree(PLUGIN, home.plugin, ignore=shutil.ignore_patterns("__pycache__"))
        children = [{"id": name, "kind": "instruction", "cost": "start text", "default": "on",
                     "text": f"text/{name}.md", "does": "A long fixture text."} for name in pieces]
        add_part(home, "bulk", {"family": "rules", "kind": "rule", "default": "on", "does": "Fixture.",
                                "children": children},
                 {f"text/{name}.md": text for name, text in pieces.items()})
        assert sum(len(text) for text in pieces.values()) >= 90_000
    with when("apply runs"):
        home.step("apply")
    with then("every slot holds whole instructions under 10,000 characters"):
        slots = slot_files(home, "claude_code")
        assert all(len(slot) < SLOT_LIMIT for slot in slots)
        joined = "\n".join(slots)
        placed = [name for name, text in pieces.items() if text in joined]
        for name, text in pieces.items():
            assert joined.count(text[:12]) == (1 if name in placed else 0)
    with and_("the doctor names each instruction that did not fit"):
        doctor = home.step("doctor").stdout
        left_out = [name for name in pieces if name not in placed]
        assert left_out and left_out == sorted(left_out)
        assert left_out[0] == f"piece_{12 - len(left_out):02d}"
        for name in pieces:
            assert (f"bulk.{name}" in doctor) == (name in left_out)


def test_after_an_update_every_link_points_at_the_new_copy(home):
    second = os.path.join(home.root, "plugin-copy-2", "hub")
    with given("links and built copies made from a first plugin copy, with builder on"):
        home.switch_on("builder")
        home.install()
        home.step("off", "builder.instructions.test_first")
        assert os.readlink(agent_link(home, "scout")).startswith(home.plugin + os.sep)
    with when("a second copy is installed and apply runs"):
        shutil.copytree(home.plugin, second)
        path = os.path.join(second, "parts", "builder", "agent.md")
        with open(path, "a") as handle:
            handle.write("\nA line only the second copy has.\n")
        home.plugin = second
        home.step("apply")
    with then("every recorded link points into the second copy, and every built copy is built again from it"):
        for entry in home.state_file("links.json")["links"]:
            if entry["type"] == "link" and not entry["target"].startswith(home.state):
                assert entry["target"].startswith(second + os.sep), entry
                assert os.readlink(entry["path"]) == entry["target"]
        assert "A line only the second copy has." in read(agent_link(home, "builder"))


def test_the_dispatcher_asks_for_a_skill_reload_after_apply_changed_a_skill_link(home):
    with given("a skill part in the test's plugin copy, switched off"):
        shutil.copytree(PLUGIN, home.plugin, ignore=shutil.ignore_patterns("__pycache__"))
        add_part(home, "notes", {"family": "learning", "kind": "skill", "default": "off",
                                 "does": "A fixture skill."},
                 {"skill/SKILL.md": "---\nname: hub-notes\ndescription: Fixture.\n---\n\nTake notes.\n"})
        home.step("apply")
        _, first = session_start(home)
        _, settled = session_start(home)
    with then("the first session start asks once for the hub-pr skill that pr links by default, and the next for nothing"):
        assert first["hookSpecificOutput"]["reloadSkills"] is True
        assert "reloadSkills" not in json.dumps(settled)
    with when("the user turns the skill on and a session starts"):
        home.step("on", "notes")
        _, second = session_start(home)
    with then("the dispatcher returns reloadSkills once, and the skill folder is linked"):
        assert second["hookSpecificOutput"]["reloadSkills"] is True
        link = os.path.join(home.root, ".claude", "skills", "hub-notes")
        assert os.readlink(link) == os.path.join(home.plugin, "parts", "notes", "skill")
        _, third = session_start(home)
        assert "reloadSkills" not in json.dumps(third)


def test_a_built_skill_asks_for_a_reload_only_when_its_built_text_changes(home):
    with given("a skill part whose text names hub's step command, so hub builds a copy of it, switched on"):
        shutil.copytree(PLUGIN, home.plugin, ignore=shutil.ignore_patterns("__pycache__"))
        add_part(home, "notes", {"family": "learning", "kind": "skill", "default": "on",
                                 "does": "A fixture skill."},
                 {"skill/SKILL.md": "---\nname: hub-notes\ndescription: Fixture.\n---\n\nRun {{step}} notes.\n",
                  "skill/references/more.md": "More notes.\n"})
        home.step("apply")
        session_start(home)
        link = os.path.join(home.root, ".claude", "skills", "hub-notes")
        assert os.readlink(link) != os.path.join(home.plugin, "parts", "notes", "skill")
    with when("apply runs again with nothing changed, and a session starts"):
        home.step("apply")
        _, quiet = session_start(home)
    with then("the session start asks for nothing"):
        assert "reloadSkills" not in json.dumps(quiet)
    with when("the shipped text changes, apply runs and a session starts"):
        with open(os.path.join(home.plugin, "parts", "notes", "skill", "SKILL.md"), "a") as handle:
            handle.write("\nKeep them short.\n")
        home.step("apply")
        _, changed = session_start(home)
    with then("the dispatcher asks for a reload, and the built copy holds the new text"):
        assert changed["hookSpecificOutput"]["reloadSkills"] is True
        with open(os.path.join(link, "SKILL.md")) as handle:
            assert "Keep them short." in handle.read()
        with open(os.path.join(link, "references", "more.md")) as handle:
            assert handle.read() == "More notes.\n"
    with when("a reference file changes, apply runs and a session starts"):
        with open(os.path.join(home.plugin, "parts", "notes", "skill", "references", "more.md"), "w") as handle:
            handle.write("Even more notes.\n")
        home.step("apply")
        _, reference = session_start(home)
    with then("the dispatcher asks for a reload again"):
        assert reference["hookSpecificOutput"]["reloadSkills"] is True
    shipped_text = read(os.path.join(home.plugin, "parts", "notes", "skill", "SKILL.md"))
    with when("the user deletes the built copy, apply runs and a session starts"):
        shutil.rmtree(os.path.realpath(link))
        home.step("apply")
        _, deleted = session_start(home)
    with then("apply builds the copy again, and the dispatcher asks for a reload"):
        assert deleted["hookSpecificOutput"]["reloadSkills"] is True
        assert "Keep them short." in read(os.path.join(link, "SKILL.md"))
        assert read(os.path.join(link, "references", "more.md")) == "Even more notes.\n"
    with and_("the apply after that leaves the new copy alone"):
        home.step("apply")
        assert "reloadSkills" not in json.dumps(session_start(home)[1])
    with when("the user edits the built copy by hand, apply runs and a session starts"):
        with open(os.path.join(link, "SKILL.md"), "a") as handle:
            handle.write("\nMy own line.\n")
        home.step("apply")
        _, edited = session_start(home)
    with then("apply puts the built text back, and the dispatcher asks for a reload"):
        assert edited["hookSpecificOutput"]["reloadSkills"] is True
        assert "My own line." not in read(os.path.join(link, "SKILL.md"))
        assert "Keep them short." in read(os.path.join(link, "SKILL.md"))
    with and_("the apply after that leaves the copy alone"):
        home.step("apply")
        assert "reloadSkills" not in json.dumps(session_start(home)[1])
    with and_("the shipped skill was never touched"):
        assert read(os.path.join(home.plugin, "parts", "notes", "skill", "SKILL.md")) == shipped_text


def test_an_apply_that_stops_after_it_rebuilt_a_skill_still_asks_for_a_reload(home):
    stop = os.path.join(home.root, "stop")
    with given("a built skill is installed and a session has started"):
        shutil.copytree(PLUGIN, home.plugin, ignore=shutil.ignore_patterns("__pycache__"))
        add_part(home, "notes", {"family": "learning", "kind": "skill", "default": "on",
                                 "does": "A fixture skill."},
                 {"skill/SKILL.md": "---\nname: hub-notes\ndescription: Fixture.\n---\n\nRun {{step}} notes.\n"})
        home.step("apply")
        session_start(home)
        link = os.path.join(home.root, ".claude", "skills", "hub-notes")
    with and_("swapping in the skill's link stops apply with an error"):
        os.makedirs(stop)
        with open(os.path.join(stop, "sitecustomize.py"), "w") as handle:
            handle.write(
                "import os\n"
                "real_replace = os.replace\n"
                "def replace(source, target, *args, **kwargs):\n"
                "    if str(target).endswith('hub-notes'):\n"
                "        os._exit(1)\n"
                "    return real_replace(source, target, *args, **kwargs)\n"
                "os.replace = replace\n")
        home.env["PYTHONPATH"] = stop
    with when("the shipped text changes and apply stops at that step"):
        with open(os.path.join(home.plugin, "parts", "notes", "skill", "SKILL.md"), "a") as handle:
            handle.write("\nKeep them short.\n")
        assert home.step("apply", check=False).returncode != 0
        del home.env["PYTHONPATH"]
    with then("the built copy already holds the new text"):
        assert "Keep them short." in read(os.path.join(link, "SKILL.md"))
    with when("a session starts"):
        _, after_the_stop = session_start(home)
    with then("the dispatcher asks for a reload, because the copy changed before the stop"):
        assert after_the_stop["hookSpecificOutput"]["reloadSkills"] is True
    with when("apply runs again without the stop, and a session starts"):
        home.step("apply")
        _, settled = session_start(home)
    with then("nothing is left to rebuild, so the dispatcher asks for nothing"):
        assert "reloadSkills" not in json.dumps(settled)


def test_turning_off_a_skill_that_stops_while_its_link_goes_still_asks_for_a_reload(home):
    stop = os.path.join(home.root, "stop")
    with given("a built skill is installed and a session has started"):
        shutil.copytree(PLUGIN, home.plugin, ignore=shutil.ignore_patterns("__pycache__"))
        add_part(home, "notes", {"family": "learning", "kind": "skill", "default": "on",
                                 "does": "A fixture skill."},
                 {"skill/SKILL.md": "---\nname: hub-notes\ndescription: Fixture.\n---\n\nRun {{step}} notes.\n"})
        home.step("apply")
        session_start(home)
        link = os.path.join(home.root, ".claude", "skills", "hub-notes")
        assert os.path.islink(link)
    with and_("deleting the skill's link stops hub with an error"):
        os.makedirs(stop)
        with open(os.path.join(stop, "sitecustomize.py"), "w") as handle:
            handle.write(
                "import os\n"
                "real_unlink = os.unlink\n"
                "def unlink(path, *args, **kwargs):\n"
                "    if str(path).endswith('hub-notes') and os.path.islink(path):\n"
                "        os._exit(1)\n"
                "    return real_unlink(path, *args, **kwargs)\n"
                "os.unlink = unlink\n")
        home.env["PYTHONPATH"] = stop
    with when("the user turns the skill off and hub stops at that step"):
        assert home.step("off", "notes", check=False).returncode != 0
        del home.env["PYTHONPATH"]
    with then("the link is still there, and the mark the next session start reads is already left"):
        assert os.path.islink(link)
        assert os.path.exists(os.path.join(home.state, "reload-skills"))
    with when("a session starts"):
        _, after_the_stop = session_start(home)
    with then("the dispatcher asks for a reload, and the skill's link is gone"):
        assert after_the_stop["hookSpecificOutput"]["reloadSkills"] is True
        assert not os.path.lexists(link)


def test_apply_makes_the_agents_folder_and_the_doctor_says_a_new_session_is_needed(home):
    with given("a HOME with no ~/.claude/agents"):
        assert not os.path.exists(os.path.join(home.root, ".claude", "agents"))
    with when("hub is installed"):
        home.install()
    with then("the folder exists and the doctor says agents show from the next session"):
        assert os.path.isdir(os.path.join(home.root, ".claude", "agents"))
        assert "new session" in home.step("doctor").stdout
    with when("a session starts"):
        session_start(home)
    with then("the doctor no longer says it"):
        assert "new session" not in home.step("doctor").stdout


def test_the_note_about_the_new_agents_folder_stays_for_the_session_whose_start_made_it(home):
    with given("hub in a HOME with no ~/.claude/agents, applied by nobody yet"):
        shutil.copytree(PLUGIN, home.plugin, ignore=shutil.ignore_patterns("__pycache__"))
    with when("the first session starts and a slot hook applies before the dispatcher runs"):
        hooks_in_order(home, "00000000-0000-4000-8000-0000000000a1", "slot_hook.py", "1")
    with then("the folder exists and the doctor still says agents show from the next session"):
        assert os.path.isdir(os.path.join(home.root, ".claude", "agents"))
        assert "new session" in home.step("doctor").stdout
    with when("a different session starts"):
        hooks_in_order(home, "00000000-0000-4000-8000-0000000000a2", "slot_hook.py", "1")
    with then("the doctor no longer says it"):
        assert "new session" not in home.step("doctor").stdout


def utf16(text):
    return len(text.encode("utf-16-le")) // 2


def test_a_slot_stays_under_the_limit_counted_in_utf16_units(home):
    pieces = {"wide_a": "A " + "\U0001F600" * 4_000, "wide_b": "B " + "\U0001F600" * 1_500}
    with given("two fixture texts of emoji, which are 5,500 characters but 11,000 UTF-16 units"):
        shutil.copytree(PLUGIN, home.plugin, ignore=shutil.ignore_patterns("__pycache__"))
        children = [{"id": name, "kind": "instruction", "cost": "start text", "default": "on",
                     "text": f"text/{name}.md", "does": "A wide fixture text."} for name in pieces]
        add_part(home, "wide", {"family": "rules", "kind": "rule", "default": "on", "does": "Fixture.",
                                "children": children},
                 {f"text/{name}.md": text for name, text in pieces.items()})
    with when("apply runs"):
        home.step("apply")
    with then("every slot is under 10,000 UTF-16 units, and the two texts sit in different slots"):
        slots = slot_files(home, "claude_code")
        assert all(utf16(slot) < SLOT_LIMIT for slot in slots)
        holding = [index for index, slot in enumerate(slots) if "A " + "\U0001F600" in slot or "B " + "\U0001F600" in slot]
        assert len(holding) == 2


def test_show_counts_the_listing_and_the_start_text(home):
    with given("hub is installed, and the user turned builder and the tier rule on"):
        home.switch_on("builder", "tier_rule")
        home.install()
    with when("the user runs hub show --json"):
        cost = home.show()["cost"]
    with then("the start text total equals the start text, and each agent has a listing cost"):
        assert cost["total"]["start_text"] == len(home.show()["start_text"])
        assert cost["parts"]["tier_rule"]["start_text"] > 0
        assert cost["parts"]["builder"]["listing"] > 0 and cost["parts"]["scout"]["listing"] > 0


def test_uninstall_removes_every_recorded_link_and_keeps_the_users_files(home):
    claude = os.path.join(home.root, ".claude")
    mine = {os.path.join(claude, "agents", "my-agent.md"): "---\nname: my-agent\n---\nMine.\n",
            os.path.join(claude, "skills", "my-skill", "SKILL.md"): "---\nname: my-skill\n---\nMine.\n"}
    settings_file = os.path.join(claude, "settings.json")
    with given("hub links and built copies beside the user's own agent and skill"):
        for path, text in mine.items():
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as handle:
                handle.write(text)
        home.install()
        home.step("off", "builder.instructions.test_first")
        recorded = [entry["path"] for entry in home.state_file("links.json")["links"]]
        assert len(recorded) >= 5 and all(os.path.lexists(path) for path in recorded)
    with and_("one held file in ~/.local/state/claude-hub/held/, and two Claude Code values hub wrote"):
        held = os.path.join(home.state, "held", "agents", "old.md")
        os.makedirs(os.path.dirname(held))
        with open(held, "w") as handle:
            handle.write("held\n")
        home.write_json(settings_file, {"outputStyle": "hub", "theme": "mine", "other": 1})
        home.write_json(os.path.join(home.state, "keys.json"), {"keys": [
            {"file": settings_file, "key": "outputStyle", "hub_value": "hub", "earlier": "Explanatory",
             "had_earlier": True},
            {"file": settings_file, "key": "theme", "hub_value": "hub-theme", "earlier": None,
             "had_earlier": False}]})
    with when('the user runs "hub uninstall"'):
        result = home.step("uninstall")
    with then("every recorded entry and hub's own state are gone, and the user's files are unchanged"):
        assert not [path for path in recorded if os.path.lexists(path)]
        assert sorted(os.listdir(home.state)) == ["held", "uninstalled.json"]
        for path, text in mine.items():
            assert read(path) == text
        assert os.path.isdir(home.config)
    with and_("the held file is still there"):
        assert read(held) == "held\n"
    with and_("only the values that still hold hub's value are put back"):
        assert json.loads(read(settings_file)) == {"outputStyle": "Explanatory", "theme": "mine", "other": 1}
    with and_("the last lines name ~/.config/claude-hub/ and the held folder with the command that deletes each, "
              "and the plugin removal command"):
        tail = result.stdout.strip().splitlines()[-3:]
        assert f"rm -rf {home.config}" in tail[0]
        assert f"rm -rf {os.path.join(home.state, 'held')}" in tail[1]
        assert "claude plugin uninstall hub@hub" in tail[2]


def test_uninstall_puts_the_users_held_agents_back_and_names_each_one_it_can_not(home):
    agents = os.path.join(home.root, ".claude", "agents")
    held = os.path.join(home.state, "held")
    mine = {part: os.path.join(agents, f"{part}.md") for part in ("builder", "scout", "critic")}

    def text_of(part, owner="Mine"):
        return f"---\nname: {part}\ndescription: my own {part}\n---\n{owner}.\n"

    def put_mine(*parts, owner="Mine"):
        for part in parts:
            os.makedirs(agents, exist_ok=True)
            with open(mine[part], "w") as handle:
                handle.write(text_of(part, owner))

    with given("the user's own builder, scout and critic agents, which they let hub replace with its own"):
        put_mine(*mine)
        home.install()
        for part in mine:
            home.step("take", part)
        assert not [path for path in mine.values() if os.path.lexists(path)]
    with and_("they took the switch of critic back, and made a new agent where scout was"):
        home.step("undo")
        assert read(mine["critic"]) == text_of("critic")
        put_mine("scout", owner="Newer")
    with when("the user uninstalls hub"):
        result = home.step("uninstall")
    with then("builder is back in its place, and no file the user has there changed"):
        assert read(mine["builder"]) == text_of("builder")
        assert read(mine["scout"]) == text_of("scout", "Newer")
        assert read(mine["critic"]) == text_of("critic")
    with and_("the old scout is still held, and one line names both places"):
        held_scout = os.path.join(held, "agents", "scout.md")
        assert read(held_scout) == text_of("scout")
        assert [line for line in result.stdout.splitlines() if mine["scout"] in line and held_scout in line]
        assert f"rm -rf {held}" in result.stdout
        assert os.listdir(os.path.dirname(held_scout)) == ["scout.md"]
    with when("the user installs hub again, takes both switches, moves scout back by hand and uninstalls"):
        os.unlink(held_scout)
        home.plugin = os.path.join(home.root, "plugin-copy-2", "hub")
        home.install()
        home.step("take", "builder")
        home.step("take", "scout")
        os.replace(held_scout, mine["scout"])
        result = home.step("uninstall")
    with then("builder is back, and no line names scout or offers to delete held files"):
        assert read(mine["builder"]) == text_of("builder")
        assert read(mine["scout"]) == text_of("scout", "Newer")
        assert mine["scout"] not in result.stdout and "held" not in result.stdout
        assert os.listdir(home.state) == ["uninstalled.json"]


def hub_entries(home):
    """Every hub- entry in the HOME's Claude Code folders."""
    found = []
    for folder in (os.path.join(home.root, ".claude", "agents"), os.path.join(home.root, ".claude", "skills")):
        if os.path.isdir(folder):
            found += [os.path.join(folder, name) for name in os.listdir(folder) if name.startswith("hub")]
    return sorted(found)


def test_uninstall_stays_until_a_new_install(home):
    with given("hub is installed, and the claude program is on PATH"):
        home.record_claude()
        home.install()
        assert hub_entries(home)
    with when('the user runs "hub uninstall"'):
        result = home.step("uninstall")
    with then("it removes hub's plugin through the claude program, and says so"):
        assert home.claude_calls() == [["plugin", "uninstall", "hub@hub"]]
        assert "claude plugin uninstall hub@hub" not in result.stdout
        assert "hub@hub" in result.stdout.strip().splitlines()[-1]
    with when("a tool call, a session start and hub apply all run after it"):
        pre_tool = home.hook("claude_code", "PreToolUse", "git status")
        text, dispatcher = session_start(home)
        again = home.step("apply")
    with then("nothing comes back, and no hook says anything"):
        assert hub_entries(home) == []
        assert pre_tool.ran and pre_tool.output == {}
        assert text == "" and dispatcher == {}
        assert sorted(os.listdir(home.state)) == ["uninstalled.json"]
        assert len(again.stdout.strip().splitlines()) == 1 and "uninstalled" in again.stdout
    with when("a new copy of hub is installed"):
        second = os.path.join(home.root, "plugin-copy-2", "hub")
        shutil.copytree(PLUGIN, second, ignore=shutil.ignore_patterns("__pycache__"))
        home.plugin = second
        home.step("apply")
    with then("hub's links are back, and they point into the new copy"):
        assert os.readlink(agent_link(home, "scout")).startswith(second + os.sep)
        assert not os.path.exists(os.path.join(home.state, "uninstalled.json"))


def test_a_users_agent_of_the_same_name_is_named_by_apply_and_by_the_doctor(home):
    mine = os.path.join(home.root, ".claude", "agents", "my-scout.md")
    text = "---\nname: scout\ndescription: My scout\n---\n\nMine too.\n"
    with given("the user's Claude Code agent in my-scout.md has the name scout"):
        os.makedirs(os.path.dirname(mine))
        with open(mine, "w") as handle:
            handle.write(text)
    with when("hub is installed and apply runs"):
        home.install()
        result = home.step("apply")
    with then("hub makes no hub-scout link, and the user's file is unchanged"):
        assert not os.path.lexists(agent_link(home, "scout"))
        assert read(mine) == text
    with and_("apply names the clash in one line"):
        assert len([line for line in result.stdout.splitlines() if mine in line]) == 1
    with and_("hub doctor names the clash with the user's file, in Claude Code"):
        doctor = [line for line in home.step("doctor").stdout.splitlines() if line.startswith("warning:")]
        scout_lines = [line for line in doctor if mine in line and "scout" in line]
        assert len(scout_lines) == 1 and "in Claude Code" in scout_lines[0]


def test_hub_leaves_the_users_output_style_while_it_can_not_write_its_own_style_file(home):
    settings_path = os.path.join(home.root, ".claude", "settings.json")
    folder = os.path.join(home.root, ".claude", "output-styles")
    style = os.path.join(folder, "hub-style.md")
    with given("the user has an output style of their own, in a folder hub can not write to"):
        home.write_json(settings_path, {"outputStyle": "My Own Style"})
        home.install()
        os.makedirs(folder, exist_ok=True)
        os.chmod(folder, 0o555)
    try:
        with when("the user turns hub_style on"):
            printed = home.step("on", "hub_style").stdout
        with then("their style stays, and hub names the file it could not write"):
            assert json.loads(read(settings_path))["outputStyle"] == "My Own Style"
            assert f"could not write {style}" in printed and not os.path.lexists(style), printed
        with when("the folder is fixed and hub applies"):
            os.chmod(folder, 0o755)
            home.step("apply")
        with then("hub's style is on"):
            assert json.loads(read(settings_path))["outputStyle"] == "hub-style" and os.path.isfile(style)
        with when("the user turns hub_style off"):
            home.step("off", "hub_style")
        with then("their own style is back"):
            assert json.loads(read(settings_path))["outputStyle"] == "My Own Style"
    finally:
        os.chmod(folder, 0o755)


def test_uninstall_keeps_the_users_earlier_values_while_it_can_not_put_them_back(home):
    settings_path = os.path.join(home.root, ".claude", "settings.json")
    record = os.path.join(home.state, "keys.json")
    with given("the user had an output style of their own, and hub's style took its place"):
        home.write_json(settings_path, {"outputStyle": "My Own Style"})
        home.install()
        home.step("on", "hub_style")
        assert json.loads(read(settings_path))["outputStyle"] == "hub-style"
    with and_("settings.json then gets a stray comma"):
        broken = read(settings_path).rstrip()[:-1].rstrip() + ",\n}\n"
        with open(settings_path, "w") as handle:
            handle.write(broken)
    with when("the user uninstalls hub"):
        lines = home.step("uninstall").stdout.splitlines()
    with then("hub leaves the file alone, and says what to set back by hand and where the record is"):
        assert read(settings_path) == broken
        style = [line for line in lines if "outputStyle" in line]
        assert len(style) == 1 and '"My Own Style"' in style[0] and settings_path in style[0], lines
        added = [line for line in lines if "remoteControlAtStartup" in line]
        assert len(added) == 1 and "take remoteControlAtStartup out" in added[0], lines
        assert any("hub kept" in line and record in line for line in lines), lines
        kept = {entry["key"]: entry["earlier"] for entry in json.loads(read(record))["keys"]}
        assert kept["outputStyle"] == "My Own Style"
        assert hub_entries(home) == []
    with when("the user fixes the comma, installs hub again and turns the style off"):
        with open(settings_path, "w") as handle:
            handle.write(broken.replace(",\n}\n", "\n}\n"))
        shutil.rmtree(home.plugin)
        home.install()
        home.step("off", "hub_style")
    with then("their own style is back"):
        assert json.loads(read(settings_path))["outputStyle"] == "My Own Style"
    with when("the user uninstalls hub with a settings file it can read"):
        home.step("uninstall")
    with then("the record is gone with the rest of hub's state, and the user's style stays"):
        assert not os.path.exists(record)
        assert json.loads(read(settings_path)) == {"outputStyle": "My Own Style"}

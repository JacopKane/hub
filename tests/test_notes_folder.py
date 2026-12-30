"""The notes folder holds read-only copies of hub's text files, so a notes app and its sync can show them on a phone.

`notes run` copies CLAUDE.md, the rules, the skills, the output styles, each project's ledger and memory notes, and
any file or folder named in notes_folder.files into hub/texts inside the notes folder that notes_folder.folder names.
hub writes only inside a notes folder that already exists, and never makes one. Each kind has its own switch. Each
copy opens with one line that names its real file, and the folder gets a README. A copy is rewritten only while it still holds what
hub last wrote, so an edit made in the copy is never lost. After a tool call that changed a listed file, the part
starts a run in its own process.

Every scenario writes into a made-up HOME, so the default notes folder ~/Notes is inside the test's own folder.
No scenario runs a sync app or a notes app.
"""
import os
import re
import time

from steps import and_, given, then, when

MARK = "> [!info]"
RULE = "# UI\n\nUse one grid.\n"
SKILL = "---\nname: garden\ndescription: Water the beds.\n---\n\n# Garden\n\nWater at dawn.\n"
LEDGER = "# Ledger\n\n## GARDEN\n- 29 Dec: water the beds.\n"
NOTE = "# Seeds\n\nsam asks for seeds.\n"


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def claude(home, *parts):
    return os.path.join(home.root, ".claude", *parts)


def home_project(home):
    """The projects folder name Claude Code gives the home folder."""
    return re.sub(r"[^A-Za-z0-9]", "-", home.root)


def setup_texts(home):
    """hub installed in a made-up HOME, with every kind of text file and some that never go."""
    home.install()
    write(claude(home, "CLAUDE.md"), "# Working conventions\n\nAsk first.\n")
    write(claude(home, "rules", "ui.md"), RULE)
    write(claude(home, "rules", "acme.work.md"), "# Company rules\n")
    write(claude(home, "skills", "garden", "SKILL.md"), SKILL)
    write(claude(home, "skills", "garden", "water.sh"), "echo water\n")
    write(claude(home, "output-styles", "plain.md"), "# Plain\n")
    write(claude(home, "settings.json"), "{}\n")
    write(claude(home, "projects", home_project(home) + "-work-shop", "ledger.md"), LEDGER)
    write(claude(home, "projects", home_project(home) + "-work-shop", "memory", "seeds.md"), NOTE)
    write(claude(home, "projects", home_project(home) + "-work-shop", "chat.jsonl"), "{}\n")
    write(claude(home, "projects", home_project(home), "ledger.md"), LEDGER)


def snapshot(folder):
    """{path: (bytes, change time in ns)} for every file in folder."""
    found = {}
    for name in every_file(folder):
        path = os.path.join(folder, name)
        with open(path, "rb") as handle:
            found[name] = (handle.read(), os.stat(path).st_mtime_ns)
    return found


def notes(home, *words):
    return home.step("notes", *words, check=False)


def every_file(folder):
    return sorted(os.path.relpath(os.path.join(top, name), folder)
                  for top, _folders, names in os.walk(folder) for name in names)


def after_a_tool_call(home, path):
    """A Write tool call in a chat, as Claude Code sends it after the write."""
    data = {"session_id": "00000000-0000-4000-8000-000000000031", "cwd": home.work, "permission_mode": "default",
            "hook_event_name": "PostToolUse", "tool_name": "Write",
            "tool_input": {"file_path": path, "content": read(path)},
            "tool_response": {"filePath": path, "type": "update"}, "tool_use_id": "toolu_000000000000000000000031"}
    return home.send("claude_code", "PostToolUse", data)


def waits_for(check, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.2)
    return check()


def test_hubs_texts_reach_the_default_notes_folder_as_marked_copies_and_company_rules_settings_and_scripts_stay_out(
        home):
    with given("hub's text files, a company rule, settings, a script and a transcript, and an empty ~/Notes"):
        setup_texts(home)
        os.makedirs(os.path.join(home.root, "Notes"))
        folder = os.path.join(home.root, "Notes", "hub", "texts")
    with when("notes run copies them for the first time"):
        first = notes(home, "run")
    then_files = every_file(folder)
    with then("hub/texts inside the default notes folder holds one copy of each text file, in the short layout"):
        assert first.returncode == 0, first.stderr
        assert then_files == sorted([
            "README.md", "setup/CLAUDE.md", "setup/rules/ui.md", "setup/skills/garden/SKILL.md",
            "setup/output-styles/plain.md", "projects/work-shop/ledger.md", "projects/work-shop/memory/seeds.md",
            os.path.join("projects", "home", "ledger.md")]), then_files
    with and_("each copy opens with one line that names its real file, below a skill's front matter"):
        rule = read(os.path.join(folder, "setup", "rules", "ui.md"))
        assert rule.startswith(MARK) and "~/.claude/rules/ui.md" in rule.split("\n")[0]
        assert rule.split("\n", 2)[2] == RULE
        skill = read(os.path.join(folder, "setup", "skills", "garden", "SKILL.md"))
        assert skill.startswith("---\nname: garden\n") and "\n---\n" + MARK in skill
        assert skill.endswith("# Garden\n\nWater at dawn.\n")
    with and_("the README says the folder holds copies, and the run names what it wrote"):
        assert "cop" in read(os.path.join(folder, "README.md")).lower()
        assert "7 copies" in first.stdout and "wrote 7" in first.stdout and folder in first.stdout, first.stdout
    with when("a second run finds nothing changed"):
        written_at = {name: os.stat(os.path.join(folder, name)).st_mtime_ns for name in then_files}
        second = notes(home, "run")
    with then("no copy is written again"):
        assert second.returncode == 0, second.stderr
        assert {name: os.stat(os.path.join(folder, name)).st_mtime_ns for name in then_files} == written_at
        assert "7 copies" in second.stdout and "wrote 0" in second.stdout, second.stdout


def test_hubs_edit_reaches_the_copy_after_the_tool_call_an_edit_in_a_copy_stays_and_a_deleted_copy_comes_back(home):
    with given("the copies of a first run"):
        setup_texts(home)
        os.makedirs(os.path.join(home.root, "Notes"))
        folder = os.path.join(home.root, "Notes", "hub", "texts")
        notes(home, "run")
        rule_copy = os.path.join(folder, "setup", "rules", "ui.md")
    with when("a chat writes the rule, and the tool call ends"):
        rule = write(claude(home, "rules", "ui.md"), RULE + "Label every control.\n")
        after_a_tool_call(home, rule)
    with then("the copy shows hub's new line soon after, from a run in its own process"):
        assert waits_for(lambda: read(rule_copy).endswith("Label every control.\n")), read(rule_copy)
    with when("the user edits the copy of a memory note, and hub then changes the real note"):
        note_copy = os.path.join(folder, "projects", "work-shop", "memory", "seeds.md")
        write(note_copy, read(note_copy) + "My own line.\n")
        write(claude(home, "projects", home_project(home) + "-work-shop", "memory", "seeds.md"), NOTE + "Hub's line.\n")
        run = notes(home, "run")
    with then("the user's copy stays as they wrote it, the run names it, and the real note does not get the edit"):
        assert read(note_copy).endswith("sam asks for seeds.\nMy own line.\n")
        assert "projects/work-shop/memory/seeds.md" in run.stdout, run.stdout
        assert read(claude(home, "projects", home_project(home) + "-work-shop", "memory", "seeds.md")) \
            == NOTE + "Hub's line.\n"
    with when("the user deletes the copy of CLAUDE.md, and hub's rule file goes away"):
        os.remove(os.path.join(folder, "setup", "CLAUDE.md"))
        os.remove(rule)
        notes(home, "run")
    with then("CLAUDE.md's copy comes back, and the rule's copy moves out of the notes folder into hub's state"):
        assert read(os.path.join(folder, "setup", "CLAUDE.md")).endswith("# Working conventions\n\nAsk first.\n")
        assert not os.path.exists(rule_copy)
        assert read(os.path.join(home.state, "notes_folder", "removed", "setup", "rules", "ui.md")) \
            .endswith("Label every control.\n")
    with and_("notes status names the folder and counts the copies and the one the user edited"):
        status = notes(home, "status")
        assert status.returncode == 0 and folder in status.stdout, status.stdout
        assert "6 copies" in status.stdout and "One copy holds your edit" in status.stdout, status.stdout


def test_the_folder_is_a_setting_named_files_go_too_and_with_the_part_off_nothing_moves(home):
    with given("hub's texts, a plans folder named in notes_folder.files, and the folder set to another place"):
        setup_texts(home)
        plans = os.path.join(home.root, "plans")
        write(os.path.join(plans, "garden", "plan.md"), "# Garden plan\n")
        write(os.path.join(plans, "garden", "jobs", "brief.md"), "# A brief\n")
        notes_app = os.path.join(home.root, "vault")
        os.makedirs(notes_app)
        vault = os.path.join(notes_app, "hub", "texts")
        home.step("set", "notes_folder.folder", notes_app)
        home.step("set", "notes_folder.files", plans)
    with when("notes run copies them"):
        notes(home, "run")
    with then("the copies go to hub/texts in the folder the setting names, and the named folder goes one level deep"):
        assert os.path.isfile(os.path.join(vault, "setup", "rules", "ui.md"))
        assert read(os.path.join(vault, "plans", "garden", "plan.md")).endswith("# Garden plan\n")
        assert not os.path.exists(os.path.join(vault, "plans", "garden", "jobs"))
        assert not os.path.exists(os.path.join(home.root, "Notes"))
    with when("the user turns the part off, and a chat then writes a rule"):
        home.step("off", "notes_folder")
        rule = write(claude(home, "rules", "ui.md"), RULE + "Translate every word.\n")
        after_a_tool_call(home, rule)
        time.sleep(2)
    with then("the copy stays as it was, and the copies already made stay in place"):
        assert not read(os.path.join(vault, "setup", "rules", "ui.md")).endswith("Translate every word.\n")
        assert os.path.isfile(os.path.join(vault, "README.md"))
    with when("the part is on again with an empty folder setting"):
        home.step("on", "notes_folder")
        home.step("set", "notes_folder.folder", "")
        empty = notes(home, "run")
    with then("the run writes nothing and says the folder is not set"):
        assert empty.returncode == 0 and "notes_folder.folder" in empty.stdout, empty.stdout
        assert not read(os.path.join(vault, "setup", "rules", "ui.md")).endswith("Translate every word.\n")


def test_with_no_notes_folder_nothing_is_made_and_hub_writes_only_its_own_texts_folder_in_one_that_exists(home):
    with given("hub's text files on a computer that has no notes folder"):
        setup_texts(home)
        notes_app = os.path.join(home.root, "Notes")
    with when("a chat writes a rule, the tool call ends, and notes run and notes status run"):
        after_a_tool_call(home, write(claude(home, "rules", "ui.md"), RULE + "Label every control.\n"))
        time.sleep(2)
        run = notes(home, "run")
        status = notes(home, "status")
    with then("no notes folder is made, and both say it does not exist"):
        assert not os.path.exists(notes_app)
        assert run.returncode == 0 and notes_app in run.stdout and "does not exist" in run.stdout, run.stdout
        assert status.returncode == 0 and "does not exist" in status.stdout, status.stdout
    with given("a notes folder the user's notes app opens, with notes of its own and a hub folder of older notes"):
        notes_app = os.path.join(home.root, "Sync", "vault")
        write(os.path.join(notes_app, "README.md"), "# My vault\n")
        write(os.path.join(notes_app, ".obsidian", "app.json"), "{}\n")
        write(os.path.join(notes_app, "hub", "study sheet.md"), "# Study sheet\n")
        write(os.path.join(notes_app, "hub", "trips", "lisbon.md"), "# Lisbon\n")
        time.sleep(0.05)
        before = snapshot(notes_app)
        home.step("set", "notes_folder.folder", notes_app)
    with when("notes run copies hub's texts"):
        run = notes(home, "run")
    with then("only hub/texts is new, and every file that was there keeps its bytes and its change time"):
        assert run.returncode == 0, run.stderr
        after = snapshot(notes_app)
        assert {name: after[name] for name in before} == before
        assert sorted(set(after) - set(before)) == sorted(
            os.path.join("hub", "texts", name) for name in every_file(os.path.join(notes_app, "hub", "texts")))
        assert os.path.isfile(os.path.join(notes_app, "hub", "texts", "setup", "rules", "ui.md"))


def test_each_kind_of_text_has_its_own_switch_and_turning_one_off_moves_its_copies_out(home):
    with given("the copies of a first run in ~/Notes/hub/texts"):
        setup_texts(home)
        os.makedirs(os.path.join(home.root, "Notes"))
        folder = os.path.join(home.root, "Notes", "hub", "texts")
        notes(home, "run")
        assert os.path.isfile(os.path.join(folder, "projects", "work-shop", "memory", "seeds.md"))
    with when("the user turns off the memory notes and the ledgers, and a run follows"):
        home.step("off", "notes_folder.memory")
        home.step("off", "notes_folder.ledgers")
        notes(home, "run")
    with then("no memory note or ledger is left in the notes folder, and the rules, skills and CLAUDE.md stay"):
        assert sorted(every_file(folder)) == sorted([
            "README.md", "setup/CLAUDE.md", "setup/rules/ui.md", "setup/skills/garden/SKILL.md",
            "setup/output-styles/plain.md"]), every_file(folder)
        assert os.path.isfile(os.path.join(home.state, "notes_folder", "removed", "projects", "work-shop", "memory",
                                           "seeds.md"))
    with when("the user turns off the rules and the skills too"):
        home.step("off", "notes_folder.rules")
        home.step("off", "notes_folder.skills")
        run = notes(home, "run")
    with then("CLAUDE.md, the rules, the output styles and the skills leave too, and only the README stays"):
        assert run.returncode == 0, run.stderr
        assert every_file(folder) == ["README.md"], every_file(folder)
    with when("the user turns the memory notes on again"):
        home.step("on", "notes_folder.memory")
        notes(home, "run")
    with then("the memory notes come back, and nothing else does"):
        assert every_file(folder) == sorted(["README.md", "projects/work-shop/memory/seeds.md"]), every_file(folder)

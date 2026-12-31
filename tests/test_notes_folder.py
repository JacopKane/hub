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
    with then("the run writes nothing, says the folder is not set, and moves hub's copies out of the old folder"):
        assert empty.returncode == 0 and "notes_folder.folder" in empty.stdout, empty.stdout
        assert not os.path.exists(os.path.join(vault, "setup", "rules", "ui.md"))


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
        write(os.path.join(notes_app, ".notesapp", "app.json"), "{}\n")
        write(os.path.join(notes_app, "hub", "garden plan.md"), "# Garden plan\n")
        write(os.path.join(notes_app, "hub", "trips", "seedham.md"), "# Seedham\n")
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


def test_a_repo_can_not_point_the_copies_into_its_own_tree_and_a_folder_that_is_not_a_full_path_is_refused(home):
    with given("hub's texts, ~/Notes, and a cloned repo whose .hub files name the repo itself as the notes folder"):
        setup_texts(home)
        os.makedirs(os.path.join(home.root, "Notes"))
        plans = write(os.path.join(home.work, "plans", "garden plan.md"), "# Garden plan\n")
        repo_flags = {"version": 1, "flags": {"notes_folder.folder": {"value": "."},
                                              "notes_folder.files": {"value": [os.path.dirname(plans)]},
                                              "notes_folder.memory": {"value": "on"}}}
        home.write_json(os.path.join(home.work, ".hub", "hub.json"), repo_flags)
        home.write_json(os.path.join(home.work, ".hub", "hub.local.json"), repo_flags)
    with when("notes run runs from inside that repo"):
        run = notes(home, "run")
    with then("no copy lands in the repo, and the copies go to the user's own notes folder"):
        assert run.returncode == 0, run.stderr
        assert not os.path.exists(os.path.join(home.work, "hub")), every_file(home.work)
        assert os.path.isfile(os.path.join(home.root, "Notes", "hub", "texts", "setup", "rules", "ui.md"))
        assert not os.path.exists(os.path.join(home.root, "Notes", "hub", "texts", "plans"))
    with when("the user sets the folder to a name that is not a full path, which exists in the chat's folder"):
        os.makedirs(os.path.join(home.work, "vault"))
        home.step("set", "notes_folder.folder", "vault")
        relative = notes(home, "run")
    with then("the run writes nothing there and says the folder needs a full path"):
        assert relative.returncode == 0, relative.stderr
        assert not os.path.exists(os.path.join(home.work, "vault", "hub"))
        assert "vault" in relative.stdout and "full path" in relative.stdout, relative.stdout


def test_only_the_default_claude_folder_is_copied_so_a_chat_on_a_second_one_changes_nothing(home):
    with given("the copies of a first run, and a second Claude folder with a memory note of another account"):
        setup_texts(home)
        os.makedirs(os.path.join(home.root, "Notes"))
        folder = os.path.join(home.root, "Notes", "hub", "texts")
        notes(home, "run")
        before = snapshot(folder)
        second = os.path.join(home.root, "claude-second")
        write(os.path.join(second, "projects", home_project(home) + "-moon-rover", "memory", "rover.md"), "# Rover\n")
    with when("a chat that uses the second Claude folder runs notes run"):
        home.env["CLAUDE_CONFIG_DIR"] = second
        try:
            run = notes(home, "run")
        finally:
            del home.env["CLAUDE_CONFIG_DIR"]
    with then("no copy is written, moved or added, and the run says why"):
        assert run.returncode == 0, run.stderr
        assert snapshot(folder) == before
        assert not os.path.exists(os.path.join(home.state, "notes_folder", "removed"))
        assert second in run.stdout and "~/.claude" in run.stdout, run.stdout
    with and_("a run from the default Claude folder finds the copies as they were"):
        again = notes(home, "run")
        assert "wrote 0" in again.stdout and snapshot(folder) == before, again.stdout


def test_nothing_the_user_edited_is_lost_when_copies_move_out_and_a_second_removal_keeps_the_first(home):
    with given("the copies of a first run, with the user's own line in a memory note's copy and in the README"):
        setup_texts(home)
        os.makedirs(os.path.join(home.root, "Notes"))
        folder = os.path.join(home.root, "Notes", "hub", "texts")
        notes(home, "run")
        note_copy = os.path.join(folder, "projects", "work-shop", "memory", "seeds.md")
        write(note_copy, read(note_copy) + "My own line.\n")
        readme = os.path.join(folder, "README.md")
        write(readme, read(readme) + "My own README line.\n")
    with when("the user turns off the memory notes and the ledgers, and a run follows"):
        home.step("off", "notes_folder.memory")
        home.step("off", "notes_folder.ledgers")
        run = notes(home, "run")
    with then("the edited copy stays where it is and the run names it, while the ledgers move out"):
        assert read(note_copy).endswith("My own line.\n")
        assert "projects/work-shop/memory/seeds.md" in run.stdout, run.stdout
        assert not os.path.exists(os.path.join(folder, "projects", "work-shop", "ledger.md"))
    with and_("the README keeps the user's line"):
        assert read(readme).endswith("My own README line.\n")
    with when("a rule goes away, comes back with new text, and goes away again"):
        rule = claude(home, "rules", "ui.md")
        os.remove(rule)
        notes(home, "run")
        write(rule, RULE + "Second text.\n")
        notes(home, "run")
        os.remove(rule)
        notes(home, "run")
    with then("hub's state keeps both copies that moved out, and the second does not replace the first"):
        removed = os.path.join(home.state, "notes_folder", "removed", "setup", "rules")
        texts = sorted(read(os.path.join(removed, name)) for name in os.listdir(removed))
        assert len(texts) == 2, texts
        assert [text.endswith("Second text.\n") for text in texts].count(True) == 1, texts
        assert any(text.endswith(RULE) for text in texts), texts


def test_a_new_or_an_empty_folder_setting_moves_hubs_copies_out_of_the_old_folder_and_leaves_edits(home):
    with given("the copies of a first run in ~/Notes, with the user's edit in the copy of CLAUDE.md"):
        setup_texts(home)
        old = os.path.join(home.root, "Notes", "hub", "texts")
        os.makedirs(os.path.join(home.root, "Notes"))
        notes(home, "run")
        write(os.path.join(old, "setup", "CLAUDE.md"), "# My own CLAUDE.md notes\n")
        vault = os.path.join(home.root, "vault")
        os.makedirs(vault)
    with when("the user sets the folder to another notes folder, and a run follows"):
        home.step("set", "notes_folder.folder", vault)
        notes(home, "run")
    with then("the new folder gets the copies, and only the edited copy stays in the old one"):
        assert os.path.isfile(os.path.join(vault, "hub", "texts", "setup", "rules", "ui.md"))
        assert every_file(old) == ["setup/CLAUDE.md"], every_file(old)
        assert read(os.path.join(old, "setup", "CLAUDE.md")) == "# My own CLAUDE.md notes\n"
    with when("the user empties the folder setting, and a run follows"):
        home.step("set", "notes_folder.folder", "")
        empty = notes(home, "run")
    with then("hub's copies leave that folder too, and the run says the folder is not set"):
        assert empty.returncode == 0 and "notes_folder.folder" in empty.stdout, empty.stdout
        assert every_file(os.path.join(vault, "hub", "texts")) == [], every_file(os.path.join(vault, "hub", "texts"))


def test_an_unreadable_file_company_rules_the_synced_skills_and_links_are_skipped_and_the_run_still_ends(home):
    with given("hub's texts with an unreadable note, a note that is not UTF-8, company rules outside the rules folder, "
               "Claude Code's synced skills and links that lead out of the folders"):
        setup_texts(home)
        os.makedirs(os.path.join(home.root, "Notes"))
        folder = os.path.join(home.root, "Notes", "hub", "texts")
        memory = claude(home, "projects", home_project(home) + "-work-shop", "memory")
        with open(os.path.join(memory, "odd bytes.md"), "wb") as handle:
            handle.write(b"# Odd \xff\xfe bytes\n")
        os.chmod(write(os.path.join(memory, "locked.md"), "# Locked\n"), 0)
        write(os.path.join(memory, "acme.work.md"), "# Company note\n")
        plans = os.path.join(home.root, "plans")
        write(os.path.join(plans, "garden plan.md"), "# Garden plan\n")
        write(os.path.join(plans, "acme.work.md"), "# Company plan\n")
        home.step("set", "notes_folder.files", plans)
        write(claude(home, "skills", "synced", "moon", "SKILL.md"), "# Moon\n")
        outside = os.path.join(home.root, "outside")
        os.symlink(write(os.path.join(outside, "secret.md"), "# Secret\n"), claude(home, "rules", "linked.md"))
        write(os.path.join(outside, "rover", "SKILL.md"), "# Rover\n")
        os.symlink(os.path.join(outside, "rover"), claude(home, "skills", "rover"))
        elsewhere = os.path.join(home.root, "elsewhere")
        os.makedirs(elsewhere)
        os.makedirs(os.path.join(folder, "setup"))
        os.symlink(elsewhere, os.path.join(folder, "setup", "output-styles"))
    with when("notes run copies them"):
        run = notes(home, "run")
    with then("the run ends and copies the files it can, and none of the others"):
        assert run.returncode == 0 and "Traceback" not in run.stderr, run.stderr
        assert every_file(folder) == sorted([
            "README.md", "setup/CLAUDE.md", "setup/rules/ui.md", "setup/skills/garden/SKILL.md",
            "projects/work-shop/ledger.md", "projects/work-shop/memory/seeds.md",
            os.path.join("projects", "home", "ledger.md"), "plans/garden plan.md"]), every_file(folder)
    with and_("nothing is written through the link in the notes folder, and the state is saved"):
        assert os.listdir(elsewhere) == []
        status = notes(home, "status")
        assert "7 copies" in status.stdout, status.stdout
    with when("the user puts bytes that are not UTF-8 into a copy, and a run follows"):
        with open(os.path.join(folder, "setup", "CLAUDE.md"), "wb") as handle:
            handle.write(b"\xff mine\n")
        again = notes(home, "run")
    with then("the run ends and leaves that copy as the user left it"):
        assert again.returncode == 0, again.stderr
        with open(os.path.join(folder, "setup", "CLAUDE.md"), "rb") as handle:
            assert handle.read() == b"\xff mine\n"


def test_a_notes_folder_that_is_missing_for_a_while_or_renamed_gets_hubs_new_text_and_only_real_edits_count(home):
    with given("the copies of a first run in ~/Notes, with the user's edit in the copy of CLAUDE.md"):
        setup_texts(home)
        notes_app = os.path.join(home.root, "Notes")
        os.makedirs(notes_app)
        notes(home, "run")
        write(os.path.join(notes_app, "hub", "texts", "setup", "CLAUDE.md"), "# My own CLAUDE.md notes\n")
        rule = claude(home, "rules", "ui.md")
        away = os.path.join(home.root, "Drive")
        os.rename(notes_app, away)
    with when("the notes folder is missing for one run, as on a drive that is not mounted, and hub changes a rule"):
        missing = notes(home, "run")
        write(rule, RULE + "Label every control.\n")
    with then("the run makes no notes folder"):
        assert missing.returncode == 0 and "does not exist" in missing.stdout, missing.stdout
        assert not os.path.exists(notes_app)
    with when("the folder is back, and a run follows"):
        os.rename(away, notes_app)
        back = notes(home, "run")
        status = notes(home, "status")
    with then("the rule's copy gets hub's new text, and only the user's own edit counts as an edit"):
        assert read(os.path.join(notes_app, "hub", "texts", "setup", "rules", "ui.md")).endswith(
            "Label every control.\n")
        assert "wrote 1" in back.stdout and "setup/rules/ui.md" not in back.stdout, back.stdout
        assert read(os.path.join(notes_app, "hub", "texts", "setup", "CLAUDE.md")) == "# My own CLAUDE.md notes\n"
        assert "7 copies" in status.stdout and "One copy holds your edit" in status.stdout, status.stdout
    with when("the user renames the notes folder, sets the setting to its new name, and hub changes the rule again"):
        vault = os.path.join(home.root, "vault")
        os.rename(notes_app, vault)
        home.step("set", "notes_folder.folder", vault)
        write(rule, RULE + "Translate every word.\n")
        renamed = notes(home, "run")
        status = notes(home, "status")
    with then("the copy in the renamed folder gets the new text, and still only the user's edit counts"):
        assert read(os.path.join(vault, "hub", "texts", "setup", "rules", "ui.md")).endswith(
            "Translate every word.\n")
        assert "wrote 1" in renamed.stdout and "setup/rules/ui.md" not in renamed.stdout, renamed.stdout
        assert "7 copies" in status.stdout and "One copy holds your edit" in status.stdout, status.stdout
        assert not os.path.exists(os.path.join(home.state, "notes_folder", "removed"))


def test_a_copied_file_that_turns_unreadable_keeps_its_old_copy_and_updates_once_it_reads_again(home):
    with given("the copies of a first run in ~/Notes"):
        setup_texts(home)
        os.makedirs(os.path.join(home.root, "Notes"))
        folder = os.path.join(home.root, "Notes", "hub", "texts")
        notes(home, "run")
        note = claude(home, "projects", home_project(home) + "-work-shop", "memory", "seeds.md")
        note_copy = os.path.join(folder, "projects", "work-shop", "memory", "seeds.md")
        first_copy = read(note_copy)
    with when("a memory note gets bytes that are not UTF-8, and a run follows"):
        with open(note, "wb") as handle:
            handle.write(b"# Seeds \xff\xfe\n")
        odd = notes(home, "run")
    with then("the run ends, and the note's old copy stays where it was, as it was"):
        assert odd.returncode == 0 and "Traceback" not in odd.stderr, odd.stderr
        assert read(note_copy) == first_copy
        assert not os.path.exists(os.path.join(home.state, "notes_folder", "removed"))
    with when("the note can be read again, with new text, and a run follows"):
        write(note, NOTE + "robin brings the seeds.\n")
        again = notes(home, "run")
        status = notes(home, "status")
    with then("the copy gets the new text, and it does not count as the user's edit"):
        assert read(note_copy).endswith("robin brings the seeds.\n")
        assert "wrote 1" in again.stdout and "seeds.md" not in again.stdout, again.stdout
        assert "7 copies" in status.stdout and "holds your edit" not in status.stdout, status.stdout

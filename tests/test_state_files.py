"""state_files: a new working-state file in a project's Claude folder is refused.

Each chat is the hook input it would send, fed to the real dispatcher in a
temporary HOME. The project folder is the folder of the chat's transcript,
here HOME/.claude/projects/demo. The last scenarios pin the part's two texts
and its README row.
"""
import json
import os
import re
import shlex
import time

import pytest

from chats import SESSIONS, Chats
from conftest import DASH, FLAGS_PAGE, PLUGIN, REPO
from steps import and_, given, then, when
from test_dispatch_order import AWAKE_PARTS, EveryToolGroup, named_call
from test_setup_guard_texts import PRIVATE_PATH, one_line, read, row_after, table_rows

STEP = "python3 -I ~/.claude/plugins/cache/hub/hub/0.20.74/lib/hub_switch.py"
CHAT_TOOL_CALL = "claude_code_agent"  # what files.in_tool_call reads in a command a chat runs

TEXTS = os.path.join(PLUGIN, "parts", "state_files", "text")
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
FILLED = {"{path}": "project/findings.md", "{ledger}": "project/ledger.md", "{memory}": "project/memory",
          "{coordinator}": "HUB"}
REFUSAL_LINE = (
    "hub refused this call, because project/findings.md would be a new working-state file in the project's Claude "
    "folder. Put open items, dated state and notes for agents in the ledger (project/ledger.md) with hub's `ledger "
    "append` command, and lasting facts in a memory note (project/memory). Chats made extra knowledge files nobody "
    "asked for, and each one drifts and has to be loaded, so working state stays in those two places. If the user "
    "wants this file anyway, send its path to the coordinator chat (HUB). The coordinator adds it with hub's "
    "`allow-file` command, and only with the user's own words that name the path. While no coordinator chat runs, a "
    "main chat the user types in can do the same. The user can also add it with hub's set command, typed outside a chat.")
CHANGE_REFUSAL_LINE = (
    "hub refused this call, because no chat or agent changes the state files guard's allowed list, turns the guard "
    "off or undoes a change to it on its own. Only the coordinator chat (HUB) makes such a change, or a main chat "
    "the user types in while no coordinator chat runs, and only with the user's own words, typed there or picked in its question "
    "dialog. To allow a file, it runs hub's `allow-file` command with --words copied exactly from the user, and those"
    " words name project/findings.md in full. To turn the guard off or undo a change to it, the user's newest message"
    " there must name the state files guard and hold no word that could take it back, such as no, keep or undo."
    " If this is the coordinator, or a main chat the user types in while none runs, ask the user"
    " about the change, and run it again once those words are there. Any other chat or agent sends the change to that"
    " chat. The user can also run hub's command outside a chat.")
NO_PATH = CHANGE_REFUSAL_LINE.replace("project/findings.md", "the file's path")  # a refusal with no path to name
STATE_FILES_ROW = (
    "| state_files | Refuses a new notes, findings, progress or other working-state file in a project's Claude folder, "
    "and points the chat to the ledger or memory instead. You can allow such a file with hub's set command typed "
    "outside a chat, or in your own words to the coordinator chat. While no coordinator chat runs, any chat you type "
    "in can do it | on | \"turn off the state files guard\" |")


def transcript(chats, name, records):
    """Write the chat's transcript, one JSON record a line, where its hook input points."""
    path = chats.input(name, "PreToolUse")["transcript_path"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.writelines(json.dumps(record) + "\n" for record in records)


def typed(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def said(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def dialog(number, question, answer):
    """A question dialog and the answer the user picked in it."""
    return dialog_of(number, (question, answer))


def dialog_of(number, *picks):
    """A question dialog of one or more questions, each a (question, answer) pair. Claude Code writes the answers
    the user picked to all of them in one tool result."""
    tool_id = f"toolu_dialog_{number}"
    asked = {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": tool_id, "name": "AskUserQuestion",
         "input": {"questions": [{"question": question, "options": [{"label": answer}, {"label": "No"}]}
                                 for question, answer in picks]}}]}}
    answered = ", ".join(f'"{question}"="{answer}"' for question, answer in picks)
    picked = {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tool_id, "content": f"Your questions have been answered: {answered}."}]},
        "toolUseResult": {"questions": [{"question": question} for question, _ in picks],
                          "answers": dict(picks), "annotations": {}}}
    return [asked, picked]


def allow_file(path, words):
    return {"command": f"{STEP} allow-file {path} --words {shlex.quote(words)}"}


def start_coordinator(chats):
    """The coordinator chat HUB as a live process that the chat listing shows."""
    hub = chats.start("HUB", title="HUB", live=True)
    chats.set_listing([chats.row("HUB", pid=hub.pid)])


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def project(home):
    return os.path.join(home.root, ".claude", "projects", "demo")


def write(path, text="x\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)


def guarded(home):
    home.install()
    home.step("on", "state_files")


def test_a_new_findings_file_beside_the_ledger_is_refused_and_named_both_homes_while_the_ledger_and_memory_pass(
        home, chats):
    folder = project(home)
    with given("state_files is on and the project has a ledger"):
        guarded(home)
        write(os.path.join(folder, "ledger.md"), "# Ledger\n")
    with when("a chat writes a new findings.md, a Notes.MD in mixed case and a nested handover-x/notes.md"):
        names = ["findings.md", "Notes.MD", os.path.join("handover-x", "notes.md")]
        calls = [chats.tool("WEB", "Write", {"file_path": os.path.join(folder, name), "content": "a"})
                 for name in names]
    with then("each one is refused, and the reason names the file, the ledger and the memory folder"):
        assert [call.refused for call in calls] == [True, True, True]
        first = calls[0].reason
        assert os.path.join(folder, "findings.md") in first
        assert os.path.join(folder, "ledger.md") in first and os.path.join(folder, "memory") in first
        assert "send its path to the coordinator chat (HUB)" in first
        assert "{" not in first
    with and_("the refusal is logged as the check's signal"):
        assert any(entry.get("flag") == "state_files.check" for entry in home.signals())
    with when("the chat edits the ledger and writes a new memory note and a plan"):
        edit = chats.tool("WEB", "Edit", {"file_path": os.path.join(folder, "ledger.md"),
                                          "old_string": "# Ledger", "new_string": "# Ledger\n- open"})
        note = chats.tool("WEB", "Write", {"file_path": os.path.join(folder, "memory", "progress-notes.md"),
                                           "content": "a"})
        plan = chats.tool("WEB", "Write", {"file_path": os.path.join(folder, "mesmer-call-prep.md"), "content": "a"})
    with then("all three pass"):
        assert (edit.ran, note.ran, plan.ran) == (True, True, True)


def test_a_new_ledger_passes_by_write_by_edit_and_by_the_shell_in_a_folder_that_has_none(home, chats):
    folder = project(home)
    with given("state_files is on and the project has no ledger yet"):
        guarded(home)
    with when("a chat makes ledger.md by Write, by an Edit with an empty old_string, and by an append"):
        ledger = os.path.join(folder, "ledger.md")
        by_write = chats.tool("WEB", "Write", {"file_path": ledger, "content": "# Ledger\n"})
        by_edit = chats.tool("WEB", "Edit", {"file_path": ledger, "old_string": "", "new_string": "# Ledger\n"})
        by_shell = chats.tool("WEB", "Bash", {"command": f"echo '- open' >> '{ledger}'"})
    with then("each one passes"):
        assert (by_write.ran, by_edit.ran, by_shell.ran) == (True, True, True)
    with when("hub's own ledger append runs from a chat"):
        append = chats.tool("WEB", "Bash", {
            "command": f"{STEP} ledger append {ledger} WEB '- open item > done later'"})
    with then("it passes too"):
        assert append.ran


def test_edit_on_a_missing_state_file_is_refused_and_an_edit_on_an_existing_one_passes(home, chats):
    folder = project(home)
    with given("state_files is on and the project has an old findings.md"):
        guarded(home)
        write(os.path.join(folder, "findings.md"))
    with when("a chat edits the existing findings.md, and creates a new status.md with Edit"):
        old = chats.tool("WEB", "Edit", {"file_path": os.path.join(folder, "findings.md"),
                                         "old_string": "x", "new_string": "y"})
        new = chats.tool("WEB", "Edit", {"file_path": os.path.join(folder, "status.md"),
                                         "old_string": "", "new_string": "y"})
    with then("the existing file passes and the new one is refused"):
        assert old.ran and new.refused


def test_shell_forms_that_make_a_new_note_are_refused_while_ledger_appends_and_scratch_files_pass(home, chats):
    folder = project(home)
    short = folder.replace(home.root, "~", 1)
    with given("state_files is on and the project has a ledger"):
        guarded(home)
        write(os.path.join(folder, "ledger.md"))
        write(os.path.join(home.root, "draft.md"))
        write(os.path.join(home.root, "progress-old.md"))
    commands = {
        "redirect, quoted": f"echo hi > \"{folder}/progress.md\"",
        "append, from ~": f"echo hi >> {short}/todo-list.md",
        "tee from $HOME": f"echo hi | tee -a $HOME/.claude/projects/demo/run-log.md",
        "touch": f"touch {folder}/state.md",
        "cp": f"cp {home.root}/draft.md {folder}/facts.md",
        "mv into the folder": f"mv {home.root}/progress-old.md {folder}/",
        "relative, inside the folder": f"cd {folder} && echo hi > roadmap.md",
        "below a comment line": f"# it's for later\necho hi > {folder}/progress.md",
        "after a comment on the cd line": f"cd {folder} # the project\ntouch notes.md",
        "below a word with # in it": f"echo see#3 '# quoted'\ntouch {folder}/state.md",
        "before a comment, with no space": f"touch {folder}/state.md#later",
        "a target on the next line": f"echo hi > \\\n  {folder}/progress.md",
        "a name cut over two lines": f"touch {folder}/pro\\\ngress.md",
        "a here-document with an apostrophe": f"# save it\ncat > {folder}/notes.md <<'EOF'\n# Title\nit's done\nEOF",
    }
    with when("a chat runs each shell form that makes a new state file in the folder"):
        refused = {name: chats.tool("WEB", "Bash", {"command": command}).refused
                   for name, command in commands.items()}
    with then("every one is refused"):
        assert refused == {name: True for name in commands}
    with when("a chat appends to the existing ledger and writes notes in a scratch folder"):
        ledger = chats.tool("WEB", "Bash", {"command": f"echo '- open' >> {folder}/ledger.md"})
        scratch = chats.tool("WEB", "Bash", {"command": f"echo hi > {home.root}/scratch/notes.md"})
        plain = chats.tool("WEB", "Bash", {"command": "git status --short"})
        comment = chats.tool("WEB", "Bash", {"command": f"ls {folder} # > {folder}/notes.md"})
    with then("all pass"):
        assert (ledger.ran, scratch.ran, plain.ran, comment.ran) == (True, True, True, True)
    with when("a chat sends a quoted text of 300 KB that names a .md file, with a new state file after it"):
        started = time.monotonic()
        long_text = chats.tool("WEB", "Bash", {
            "command": f"echo 'see README.md {'x' * 300_000}'\ntouch {folder}/state.md"})
        took = time.monotonic() - started
    with then("it is refused well inside the 15 s hook time"):
        assert long_text.refused and took < 10, took


def test_the_allowed_list_the_switch_a_custom_ledger_and_a_new_live_notes_file(home, chats):
    folder = project(home)
    mesmer = os.path.join(folder, "mesmer-notes.md")
    with given("state_files is on"):
        guarded(home)
    with then("mesmer-notes.md is refused"):
        assert chats.tool("WEB", "Write", {"file_path": mesmer, "content": "a"}).refused
    with when("the user sets the path on the allowed list in /hub, outside a chat"):
        home.step_from_mod("set", "state_files.allowed", mesmer)
    with then("the file passes, and hub's history records the change as the user's"):
        assert chats.tool("WEB", "Write", {"file_path": mesmer, "content": "a"}).ran
        last = [entry for entry in home.history() if entry.get("flag") == "state_files.allowed"][-1]
        assert last.get("by") == "user"
    with when("the ledger is named journal-ledger.md in the context budget"):
        home.step("set", "context_budget.store_size.ledger", "journal-ledger.md")
    with then("a new journal-ledger.md passes and a new ledger.md is now refused"):
        assert chats.tool("WEB", "Write", {"file_path": os.path.join(folder, "journal-ledger.md"),
                                           "content": "a"}).ran
        assert chats.tool("WEB", "Write", {"file_path": os.path.join(folder, "ledger.md"), "content": "a"}).refused
    notes = os.path.join(folder, SESSIONS["WEB"], "live-notes.md")
    with then("a separate live notes file, as an older hub made for each chat, is refused when it is new"):
        assert chats.tool("WEB", "Write", {"file_path": notes, "content": "a"}).refused
    with when("state_files is turned off"):
        home.step("off", "state_files")
    with then("nothing is refused"):
        assert chats.tool("WEB", "Write", {"file_path": notes, "content": "a"}).ran
        assert chats.tool("WEB", "Bash", {"command": f"touch {folder}/state.md"}).ran


def test_no_topic_chat_no_coordinator_agent_and_no_plain_set_changes_the_allowed_list(home, chats):
    folder = project(home)
    mesmer = os.path.join(folder, "mesmer-notes.md")
    words = f"yes, keep {mesmer} for the call prep"
    with given("state_files is on, a coordinator chat HUB and a topic chat WEB run, and the user typed in both "
               "the words that name the file"):
        guarded(home)
        start_coordinator(chats)
        chats.start("WEB", title="WEB")
        transcript(chats, "HUB", [typed(words)])
        transcript(chats, "WEB", [typed(words)])
    with when("the topic chat runs allow-file, an agent of the coordinator runs it, and both chats run hub's set "
              "on the list"):
        topic = chats.tool("WEB", "Bash", allow_file(mesmer, words))
        agent = chats.tool("HUB", "Bash", allow_file(mesmer, words), agent_id="a1b2c3", agent_type="worker")
        plain = chats.tool("HUB", "Bash", {"command": f"{STEP} set state_files.allowed {mesmer}"})
        chained = chats.tool("WEB", "Bash", {"command": f"cd ~ && {STEP} set --scope user state_files.allowed "
                                                        f"{mesmer}"})
        commented = [chats.tool("WEB", "Bash", {"command": f"# allow it\n{command}"}) for command in
                     (f"{STEP} set state_files.allowed {mesmer}", allow_file(mesmer, words)["command"])]
    with then("each one is refused with the line that says who may change the guard, and how"):
        assert (topic.refused, agent.refused, plain.refused, chained.refused) == (True, True, True, True)
        assert NO_PATH in topic.reason
        assert all(call.refused and call.reason == topic.reason for call in (agent, plain, chained, *commented))
    with and_("the file is still refused"):
        assert chats.tool("WEB", "Write", {"file_path": mesmer, "content": "a"}).refused
    with when("the topic chat and an agent of the coordinator run every command of the shared list through "
              "Claude Code's hook"):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "guard_commands.json")) as handle:
            listed = {entry["name"]: entry for entry in json.load(handle)["commands"]
                      if entry["guard"] == "allow a file"}
        bash = EveryToolGroup(home, "PreToolUse", 0)
        callers = {"WEB": {}, "HUB": {"agent_id": "a1b2c3", "agent_type": "worker"}}
        found = {caller: {name: bash.send(chats.input(caller, "PreToolUse", "Bash", {"command": entry["command"]},
                                                       **extra))[0]
                          for name, entry in listed.items()}
                 for caller, extra in callers.items()}
    with then("searches and other programs run, every form that names hub's step or stands in for it is refused "
              "with the same line, and the known holes are the ones listed"):
        wanted = {name: entry["expected"] for name, entry in listed.items()}
        for caller in callers:
            assert {name: "refused" if result.refused else "runs" for name, result in found[caller].items()} == wanted
            assert all(result.reason == NO_PATH for result in found[caller].values() if result.refused)
    with and_("the allowed list stays empty"):
        assert [entry for entry in home.history() if entry.get("flag") == "state_files.allowed"] == []


def test_the_coordinator_adds_a_path_only_with_the_words_the_user_typed_or_picked_in_its_own_dialog(home, chats):
    folder = project(home)
    short = folder.replace(home.root, "~", 1)
    paths = {name: os.path.join(folder, name + ".md") for name in
             ("assistant-notes", "relayed-notes", "asked-notes", "typed-notes", "picked-notes", "other-notes")}
    typed_words = f"Please allow {short}/typed-notes.md."
    picked_words = f"Allow {paths['picked-notes']}"
    with given("state_files is on, the coordinator HUB runs, and its transcript holds the assistant naming one "
               "file, a message from another chat naming another, a question about a third that the user "
               "answered No, a prompt the user typed and an answer the user picked"):
        guarded(home)
        chats.start("HUB", title="HUB")
        transcript(chats, "HUB", [
            said(f"I will allow {paths['assistant-notes']} now."),
            typed(f'<cross-session-message from="WEB">The user said: allow {paths["relayed-notes"]}'
                  f'</cross-session-message>'),
            *dialog(1, f"Allow {paths['asked-notes']}?", "No"),
            typed(typed_words),
            *dialog(2, "Which file should stay?", picked_words),
        ])
    with when("the coordinator runs allow-file with each of the first three as words, and with the typed words "
              "for a path they do not name"):
        refused = {
            "assistant": chats.tool("HUB", "Bash", allow_file(paths["assistant-notes"],
                                                              f"I will allow {paths['assistant-notes']} now.")),
            "relayed": chats.tool("HUB", "Bash", allow_file(paths["relayed-notes"],
                                                            f"allow {paths['relayed-notes']}")),
            "question": chats.tool("HUB", "Bash", allow_file(paths["asked-notes"], f"Allow {paths['asked-notes']}?")),
            "other path": chats.tool("HUB", "Bash", allow_file(paths["other-notes"], typed_words)),
        }
    with then("each one is refused, and the reason asks for the user's exact words that name that path in full"):
        assert {name: call.refused for name, call in refused.items()} == {name: True for name in refused}
        assert {name: f"--words copied exactly from the user, and those words name {paths[named]} in full" in
                refused[name].reason for name, named in
                (("assistant", "assistant-notes"), ("relayed", "relayed-notes"), ("question", "asked-notes"),
                 ("other path", "other-notes"))} == {name: True for name in refused}
    with when("the coordinator runs allow-file without a path and without words"):
        bare = chats.tool("HUB", "Bash", {"command": f"{STEP} allow-file"})
    with then("it is refused with the same line, which then asks for the file's path"):
        assert bare.refused and NO_PATH in bare.reason
    with when("the coordinator runs allow-file with the typed words and with the picked answer"):
        by_typed = chats.tool("HUB", "Bash", allow_file(f"{short}/typed-notes.md", typed_words))
        by_dialog = chats.tool("HUB", "Bash", allow_file(paths["picked-notes"], picked_words))
    with then("both pass"):
        assert by_typed.ran and by_dialog.ran
    with when("the command those calls start runs in the chat"):
        home.env["AI_AGENT"] = CHAT_TOOL_CALL
        home.step("allow-file", f"{short}/typed-notes.md", "--words", typed_words)
        home.step("allow-file", paths["picked-notes"], "--words", picked_words)
        del home.env["AI_AGENT"]
    with then("hub's history keeps each path with the user's words, as the model's change"):
        lines = [entry for entry in home.history() if entry.get("flag") == "state_files.allowed"]
        assert [line["new"] for line in lines] == [[paths["typed-notes"]],
                                                   [paths["typed-notes"], paths["picked-notes"]]]
        assert [line["reason"] for line in lines] == [typed_words, picked_words]
        assert {line["by"] for line in lines} == {"model"}
    with and_("a topic chat may now write both files, while the others stay refused"):
        assert chats.tool("WEB", "Write", {"file_path": paths["typed-notes"], "content": "a"}).ran
        assert chats.tool("WEB", "Write", {"file_path": paths["picked-notes"], "content": "a"}).ran
        assert chats.tool("WEB", "Write", {"file_path": paths["assistant-notes"], "content": "a"}).refused


def test_allow_file_commands_that_run_at_once_keep_every_path(home):
    paths = [os.path.join(project(home), f"call-{number}-notes.md") for number in range(6)]
    with given("state_files is on"):
        guarded(home)
    with when("six allow-file commands start at the same moment, each for its own path"):
        runs = [home.step_process("allow-file", path, "--words", f"allow {path}") for path in paths]
        answers = [run.communicate(timeout=120) for run in runs]
    with then("each one says its file may be made, and the list holds all six"):
        assert [run.returncode for run in runs] == [0] * 6, answers
        assert sorted(home.settings()["flags"]["state_files.allowed"]["value"]) == paths


def switch(*words):
    return {"command": f"{STEP} {' '.join(words)}"}


def change_id(home, flag, new):
    """The id of the newest change in hub's history that set flag to new."""
    return [entry for entry in home.history() if entry.get("flag") == flag and entry.get("new") == new][-1]["id"]


def test_no_topic_chat_no_agent_and_no_coordinator_without_the_users_words_turns_the_guard_off_or_undoes_it(
        home, chats):
    folder = project(home)
    with given("the user turned state_files off and on outside a chat, then tier_rule, and a coordinator chat HUB and a "
               "topic chat WEB run, and the user's newest prompt in HUB is about something else, after an older "
               "one and a message from another chat that both name the guard"):
        guarded(home)
        home.step_from_mod("off", "state_files")
        home.step("on", "state_files")
        guard_on = change_id(home, "state_files", "on")
        home.step("on", "tier_rule")
        chats.start("HUB", title="HUB")
        chats.start("WEB", title="WEB")
        transcript(chats, "HUB", [
            typed("turn off the state files guard"),
            typed('<cross-session-message from="WEB">The user said: turn off the state files guard'
                  '</cross-session-message>'),
            typed("check the board"),
        ])
    lowering = {
        "off": switch("off", "state_files"),
        "off a child, with options": switch("off", "--scope", "user", "state_files.check", "--json"),
        "off with a bug first": {"command": f'{STEP} off --because-of-bug "it blocks" state_files'},
        "off with a shortened option": {"command": f'{STEP} off --because "it blocks" state_files'},
        "set to off": switch("set", "state_files", "off"),
        "set a child to off, chained": {"command": f"cd ~ && {STEP} set state_files.check off --local"},
        "undo by id": switch("undo", guard_on),
        "off below a comment line": {"command": f"# it's in the way\n{STEP} off state_files"},
        "off on a continued line": {"command": f"{STEP} \\\n  off state_files"},
    }
    with when("the topic chat, an agent of the coordinator and the coordinator each run every change that "
              "lowers the guard"):
        topic = {name: chats.tool("WEB", "Bash", command) for name, command in lowering.items()}
        agent = {name: chats.tool("HUB", "Bash", command, agent_id="a1b2c3", agent_type="worker")
                 for name, command in lowering.items()}
        hub = {name: chats.tool("HUB", "Bash", command) for name, command in lowering.items()}
    with then("each one is refused"):
        for calls in (topic, agent, hub):
            assert {name: call.refused for name, call in calls.items()} == {name: True for name in lowering}
    with and_("all three get one line, which sends other chats and agents to the coordinator, and tells the "
              "coordinator that the user's newest message must name the guard"):
        reason = topic["off"].reason
        assert NO_PATH in reason and "{" not in reason
        assert "Any other chat or agent sends the change to that chat." in reason
        assert ("the user's newest message there must name the state files guard and hold no word that could take it "
                "back, such as no, keep or undo.") in reason
        assert all(call.reason == reason for calls in (topic, agent, hub) for call in calls.values())
    with when("the topic chat runs a plain undo while the newest change is tier_rule, and turns the guard on"):
        other_undo = chats.tool("WEB", "Bash", switch("undo"))
        turn_on = chats.tool("WEB", "Bash", switch("on", "state_files"))
    with then("both pass"):
        assert other_undo.ran and turn_on.ran
    with when("the user's tier_rule change is undone, so the guard's own change is the newest, and the topic chat "
              "runs a plain undo"):
        home.step("undo")
        plain_undo = chats.tool("WEB", "Bash", switch("undo"))
    with then("it is refused too, since it would turn the guard off"):
        assert plain_undo.refused and plain_undo.reason == reason
    with and_("the guard still refuses a new findings file"):
        assert chats.tool("WEB", "Write", {"file_path": os.path.join(folder, "findings.md"), "content": "a"}).refused


def test_the_coordinator_lowers_the_guard_with_the_users_newest_words_and_the_user_lowers_it_outside_a_chat(
        home, chats):
    folder = project(home)
    findings = {"file_path": os.path.join(folder, "findings.md"), "content": "a"}
    with given("state_files is on and the coordinator HUB runs, with the user's newest prompt naming the guard"):
        guarded(home)
        chats.start("HUB", title="HUB")
        transcript(chats, "HUB", [said("Anything else?"), typed("Please turn off the State_Files guard for today.")])
    with when("the coordinator turns the guard off"):
        allowed = chats.tool("HUB", "Bash", switch("off", "state_files"))
    with then("the call passes"):
        assert allowed.ran
    with when("the command it starts runs in the chat"):
        home.env["AI_AGENT"] = CHAT_TOOL_CALL
        home.step("off", "state_files")
        del home.env["AI_AGENT"]
    with then("the guard is off, and hub's history keeps the change as the model's"):
        assert chats.tool("WEB", "Write", findings).ran
        assert home.history()[-1]["flag"] == "state_files" and home.history()[-1]["by"] == "model"
    with given("the user turns the guard on again outside a chat, and then answers a question dialog in HUB by "
               "picking an answer that names it"):
        home.step_from_mod("on", "state_files")
        guard_on = change_id(home, "state_files", "on")
        transcript(chats, "HUB", [typed("Please turn off the state files guard for today."),
                                  *dialog(1, "What should happen to it?", "Turn the state files guard off again")])
    with when("the coordinator undoes that change by its id"):
        undo = chats.tool("HUB", "Bash", switch("undo", guard_on))
    with then("the call passes"):
        assert undo.ran
    with when("the answer the user picked has a word that may take the change back, such as undo or keep, and the "
              "coordinator undoes the change"):
        undone = []
        for answer in ("Undo the state files guard change", "Keep the state files guard on"):
            transcript(chats, "HUB", [*dialog(1, "What should happen to it?", answer)])
            undone.append(chats.tool("HUB", "Bash", switch("undo", guard_on)))
    with then("each call is refused, as a key's removal is refused with such a word"):
        assert all(call.refused for call in undone), undone
    with when("the user sets the guard off with hub's set command, typed outside a chat"):
        home.step_from_mod("on", "state_files")
        home.step_from_mod("set", "state_files", "off")
    with then("the guard is off, and hub's history keeps the change as the user's"):
        assert chats.tool("WEB", "Write", findings).ran
        assert home.history()[-1]["new"] == "off" and home.history()[-1]["by"] == "user"


def test_every_answer_of_the_newest_dialog_lowers_the_guard_but_an_older_dialog_or_one_before_a_typed_message_does_not(
        home, chats):
    guard, today = ("What should happen to the guard?", "Turn off the state files guard"), ("For today only?", "Yes")
    keep = ("What should happen to the guard?", "Keep the state files guard on")
    no_frost_check = ("Run the frost check after that?", "No")
    picked = {"as the first of two answers": [guard, today], "as the second of two answers": [today, guard],
              "as the one answer of a dialog of one question": [guard]}
    nobody_asked = {
        "beside a no in another answer": [*dialog_of(1, guard, no_frost_check)],
        "after a no in another answer": [*dialog_of(1, no_frost_check, guard)],
        "in an older dialog": [*dialog_of(1, guard, today), *dialog_of(2, ("Run the tests now?", "Yes"))],
        "in a dialog the user then typed after": [*dialog_of(1, guard, today), typed("check the tests")],
        "in a question of the newest dialog": [*dialog_of(1, ("May I turn off the state files guard?", "Yes"), today)],
        "in an answer that keeps it on": [*dialog_of(1, keep, today)],
        "in a typed message that keeps it on": [typed("Keep the state files guard on")],
    }
    with given("state_files is on and the coordinator HUB runs"):
        guarded(home)
        start_coordinator(chats)
    for place, picks in picked.items():
        with when(f"the user picks to turn the guard off {place} in HUB's question dialog, and HUB turns it off"):
            transcript(chats, "HUB", [typed("check the tests"), *dialog_of(1, *picks)])
            lowered = chats.tool("HUB", "Bash", switch("off", "state_files"))
        with then("the call passes"):
            assert lowered.ran
    for place, records in nobody_asked.items():
        with when(f"the words that name the guard stand {place}, and HUB turns it off"):
            transcript(chats, "HUB", [typed("check the tests"), *records])
            lowered = chats.tool("HUB", "Bash", switch("off", "state_files"))
        with then("the call is refused"):
            assert lowered.refused


def test_with_no_coordinator_chat_the_users_one_chat_lowers_the_guard_and_adds_a_path_with_their_words(home, chats):
    folder = project(home)
    findings = {"file_path": os.path.join(folder, "findings.md"), "content": "a"}
    notes = os.path.join(folder, "mesmer-notes.md")
    order, words = typed("turn off the state files guard"), f"allow {notes}"
    agent = {"agent_id": "a1b2c3", "agent_type": "worker"}

    def lower(**extra):
        return chats.tool("WEB", "Bash", switch("off", "state_files"), **extra)

    def allow(**extra):
        return chats.tool("WEB", "Bash", allow_file(notes, words), **extra)

    with given("state_files is on, and the user has one chat that is not the coordinator"):
        guarded(home)
        chats.start("WEB", title="WEB")
        chats.set_listing([chats.row("WEB")])
    with when("the user's newest message there is about something else, after one that names the guard"):
        transcript(chats, "WEB", [order, typed("check the tests")])
    with then("the chat may not turn the guard off, or allow a path the user did not name"):
        assert lower().refused and allow().refused
    with when("the user names the path, and then the guard"):
        transcript(chats, "WEB", [typed(words), order])
    with then("an agent of that chat may do neither, and the line says where to send the change"):
        for call in (lower(**agent), allow(**agent)):
            assert call.refused and "Any other chat or agent sends the change to that chat." in call.reason
    with and_("the chat itself may do both"):
        assert lower().ran and allow().ran
    with when("the chat listing fails, so hub can not tell whether a coordinator runs"):
        chats.set_listing([], exit_code=1)
    with then("the chat may do neither"):
        assert lower().refused and allow().refused
    with when("the listing leaves the chat out, or shows it as a background chat, with and without the coordinator "
              "part"):
        answers = {}
        for coordinator_part in ("on", "off"):
            home.step(coordinator_part, "coordinator")
            for shown, rows in (("left out", []), ("background", [chats.row("WEB", kind="background")]),
                                ("interactive", [chats.row("WEB")])):
                chats.set_listing(rows)
                answers[coordinator_part, shown] = lower().ran, allow().ran
        home.step("on", "coordinator")
    with then("only the interactive chat may do either, since nobody types in the others"):
        assert answers == {(coordinator_part, shown): (shown == "interactive",) * 2 for coordinator_part in ("on", "off")
                           for shown in ("left out", "background", "interactive")}
    with when("the chat is a claude -p run that the listing shows as interactive"):
        record = home.state_file(os.path.join("sessions", SESSIONS["WEB"] + ".json"))
        path = os.path.join(home.state, "sessions", SESSIONS["WEB"] + ".json")
        home.write_json(path, dict(record, args=["claude", "-p", "a brief"]))
    with then("it may do neither"):
        assert lower().refused and allow().refused
        home.write_json(path, record)
    with when("a coordinator chat runs, in a terminal or in the background"):
        hub = chats.start("HUB", title="HUB", live=True)
        refusals = {}
        for kind in ("interactive", "background"):
            chats.set_listing([chats.row("HUB", pid=hub.pid, kind=kind), chats.row("WEB")])
            refusals[kind] = lower().refused, allow().refused
    with then("the same words in the other chat allow neither"):
        assert refusals == {"interactive": (True, True), "background": (True, True)}
    with when("the coordinator has ended, and the user's one chat turns the guard off"):
        chats.set_listing([chats.row("WEB")])
        assert lower().ran
        home.env["AI_AGENT"] = CHAT_TOOL_CALL
        home.step("off", "state_files")
        del home.env["AI_AGENT"]
    with then("the guard is off"):
        assert chats.tool("WEB", "Write", findings).ran


def test_the_hooks_start_python_for_the_guard_only_when_a_call_names_a_md_file_or_the_list(home):
    folder = project(home)
    with given("state_files is on, no part that answers every call runs, and no chat has the coordinator's name"):
        home.install_without(*AWAKE_PARTS)
        home.step("on", "state_files")
        group = EveryToolGroup(home, "PreToolUse", 1)
        at = {"transcript_path": os.path.join(folder, SESSIONS["WEB"] + ".jsonl")}
    with when("a chat lists a folder and writes a text file"):
        named_call(group, "Bash", {"command": "ls -la"}, **at)
        named_call(group, "Write", {"file_path": os.path.join(folder, "notes.txt"), "content": "a"}, **at)
    with then("the dispatcher does not start"):
        assert group.python_starts() == 0
    with when("a chat writes findings.md and runs allow-file"):
        result, _seconds = named_call(group, "Write", {"file_path": os.path.join(folder, "findings.md"),
                                                       "content": "a"}, **at)
        named_call(group, "Bash", allow_file(os.path.join(folder, "x-notes.md"), "x"), **at)
    with then("the dispatcher starts for both, and the Write is refused"):
        assert group.python_starts() == 2 and result.refused
    with when("a chat runs hub's undo, which names no flag"):
        named_call(group, "Bash", switch("undo"), **at)
    with then("the dispatcher starts for it too"):
        assert group.python_starts() == 3


def filled(line):
    line = line.rstrip("\n")
    for value, example in FILLED.items():
        line = line.replace(value, example)
    return line


def test_the_part_has_two_texts_one_for_a_new_file_and_one_for_every_change_to_the_guard():
    with when("the part's text folder is read"):
        lines = {name: read(os.path.join(TEXTS, name)) for name in sorted(os.listdir(TEXTS))}
    with then("it holds the refusal of a new file and the refusal of a change to the guard, and nothing else"):
        assert list(lines) == ["change_refusal.md", "refusal.md"]
    with and_("each is one line with no em dash and no home or temp folder path"):
        for line in lines.values():
            assert one_line(line)
            assert DASH not in line and not PRIVATE_PATH.search(line)
    with and_("the refusal of a new file fills the file, the ledger, the memory folder and the coordinator's name"):
        assert VALUE.findall(lines["refusal.md"]) == ["path", "ledger", "memory", "coordinator"]
    with and_("the refusal of a change fills the coordinator's name and the path"):
        assert VALUE.findall(lines["change_refusal.md"]) == ["coordinator", "path"]
    with and_("with each value filled in, they read as the agreed lines"):
        assert filled(lines["refusal.md"]) == REFUSAL_LINE
        assert filled(lines["change_refusal.md"]) == CHANGE_REFUSAL_LINE


def test_the_flags_page_lists_state_files_as_a_part_that_starts_on_and_no_longer_as_planned():
    with given("the feature flags page the README links to, and the README"):
        readme = read(FLAGS_PAGE)
        front = read(os.path.join(REPO, "README.md"))
    with when("the feature flags table is read"):
        rows = table_rows(readme)
    with then("the state_files row comes right after the context_budget row, starts on and names both ways to allow a file"):
        assert row_after(rows, "| context_budget |") == STATE_FILES_ROW
    with and_("the row has no em dash"):
        assert DASH not in STATE_FILES_ROW
    with and_("the flags page counts state_files as a part, only sweeper stays planned, and neither page says otherwise"):
        assert "sweeper is planned, and with it the sweep on demand." in readme
        assert "Core, 39 parts and two planned parts" in readme
        assert "Own repos are planned." not in readme + front
        assert "a guard for working-state files" not in readme + front

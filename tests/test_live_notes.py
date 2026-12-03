"""Slice 10: the live notes, Claude Code only.

Every agent a chat starts gets the chat's live notes file, so rules and facts
learned mid-work reach agents the chat forgets. Each chat is the hook input it
would send, fed to the real dispatcher in a temporary HOME.
"""
import fcntl
import json
import os
import subprocess
import sys
import time

import pytest

from chats import SESSIONS, Chats
from steps import and_, given, then, when


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def notes_path(home, name):
    return os.path.join(home.root, ".claude", "projects", "demo", SESSIONS[name], "live_notes.md")


def part_text(home, name, **values):
    with open(os.path.join(home.plugin, "parts", "live_notes", "text", name)) as handle:
        return handle.read().strip().format(**values)


def brief(prompt, **extra):
    return dict({"description": "[sonnet] Check the docs", "subagent_type": "researcher", "prompt": prompt}, **extra)


def message(text, to="researcher-1"):
    return {"to": to, "message": text, "summary": "A note"}


SENT = {"success": True, "message": "Message sent to researcher-1"}


def test_every_brief_runs_as_written_and_the_notes_file_is_made_when_live_notes_is_on(home, chats):
    notes = notes_path(home, "WEB")
    with given("hub is installed with live_notes at its default"):
        home.install()
    with then("an agent starts with any brief, and no notes file is made"):
        assert chats.tool("WEB", "Agent", brief("Read the docs and report.")).ran
        assert not os.path.exists(notes)
    with given("live_notes is on, and the chat's notes file does not exist yet"):
        home.step("on", "live_notes")
    with when("the chat starts an agent whose brief does not name the file"):
        plain = chats.tool("WEB", "Agent", brief("Read the docs and report."))
    with then("it runs unchanged and quiet"):
        assert plain.ran and not plain.context
        assert "updatedInput" not in plain.output.get("hookSpecificOutput", {})
    with and_("the notes file now exists with its header"):
        with open(notes) as handle:
            assert handle.read() == part_text(home, "header.md") + "\n\n"
    with when("a brief names the file, names it from the home folder with ~, or names another chat's notes"):
        short = notes.replace(home.root, "~", 1)
        named = [chats.tool("WEB", "Agent", brief(f"Live notes: {path}. Read the docs and report."))
                 for path in (notes, short, notes_path(home, "DOCS"))]
    with then("each one runs unchanged and quiet"):
        assert [(call.ran, call.context) for call in named] == [(True, "")] * 3
        assert not any("updatedInput" in call.output.get("hookSpecificOutput", {}) for call in named)
    with when("a subagent starts its own agent"):
        nested = chats.tool("DOCS", "Agent", brief("Count the files."), agent_id="agent-1", agent_type="builder")
    with then("it runs, and its chat's notes file is not made for it"):
        assert nested.ran and not os.path.exists(notes_path(home, "DOCS"))


def test_an_old_off_for_the_brief_check_children_stays_off_after_the_update(home, chats):
    notes = notes_path(home, "WEB")
    with given("settings from an older hub, where the user turned the notes file and its size warning off "
               "under the brief check"):
        home.install()
        home.step("on", "live_notes")
        data = home.settings()
        data["flags"].update({"live_notes.brief_names_file": {"value": "on", "by": "user"},
                              "live_notes.brief_names_file.create_file": {"value": "off", "by": "user"},
                              "live_notes.brief_names_file.size_warning": {"value": "off", "by": "user"}})
        home.write_json(home.user_file, data)
    with when("the switch step changes another flag, and the chat starts an agent"):
        home.step("on", "live_notes.broadcast")
        started = chats.tool("WEB", "Agent", brief("Read the docs and report."))
    with then("both values sit under their new ids, still off and still the user's, and the old ids are gone"):
        flags = home.settings()["flags"]
        assert flags["live_notes.create_file"] == {"value": "off", "by": "user"}
        assert flags["live_notes.size_warning"] == {"value": "off", "by": "user"}
        assert not [name for name in flags if name.startswith("live_notes.brief_names_file")]
    with and_("the agent runs, and no notes file is made"):
        assert started.ran and not os.path.exists(notes)


@pytest.mark.parametrize("parent_off", ["off", None])
def test_an_old_off_for_the_brief_check_itself_keeps_its_children_off_after_the_update(home, chats, parent_off):
    notes = notes_path(home, "WEB")
    with given("settings from an older hub, where the user turned the brief check off (or stored no value) and "
               "left one child on and the other unset, so neither ran"):
        home.install()
        home.step("on", "live_notes")
        data = home.settings()
        data["flags"].update({"live_notes.brief_names_file": {"value": parent_off, "by": "user"},
                              "live_notes.brief_names_file.create_file": {"value": "on", "by": "user"}})
        home.write_json(home.user_file, data)
    with when("the switch step changes another flag, and the chat starts an agent"):
        home.step("on", "live_notes.broadcast")
        started = chats.tool("WEB", "Agent", brief("Read the docs and report."))
    with then("both children sit under their new ids as the user's off, and the old ids are gone"):
        flags = home.settings()["flags"]
        assert flags["live_notes.create_file"] == {"value": "off", "by": "user"}
        assert flags["live_notes.size_warning"] == {"value": "off", "by": "user"}
        assert not [name for name in flags if name.startswith("live_notes.brief_names_file")]
    with and_("the agent runs, and no notes file is made"):
        assert started.ran and not os.path.exists(notes)
    with when("the chat keeps a notes file of its own past 30 KB and names it in a brief"):
        os.makedirs(os.path.dirname(notes), exist_ok=True)
        with open(notes, "w") as handle:
            handle.write("- a fact\n" * 3500)
        named = chats.tool("WEB", "Agent", brief(f"Live notes: {notes}. Report."))
    with then("the agent runs with no size warning"):
        assert named.ran and part_text(home, "size_warning.md", kb=30) not in named.context


def test_a_brief_that_starts_background_work_gets_the_stay_line(home, chats):
    notes = notes_path(home, "WEB")
    stay = told = None
    with given("live_notes is on"):
        home.install()
        home.step("on", "live_notes")
        stay = part_text(home, "stay_line.md")
        told = part_text(home, "stay_line_told.md", line=stay)
    with when("a brief names the file and starts background work without saying to stay until it ends"):
        prompt = f"Live notes: {notes}.\nRun the suite with run_in_background, then fix what fails."
        added = chats.tool("WEB", "Agent", brief(prompt))
    with then("the call runs with the stay line added, and the sender is told"):
        assert added.ran
        updated = added.output["hookSpecificOutput"]["updatedInput"]
        assert updated["prompt"] == prompt + "\n\n" + stay
        assert updated["description"] == "[sonnet] Check the docs" and updated["subagent_type"] == "researcher"
        assert told in added.context
    with when("briefs only mention background work someone else runs, forbid it, or already say to stay"):
        quiet = [chats.tool("WEB", "Agent", brief(f"Live notes: {notes}. {text}")) for text in (
            "The other chat runs the tests in the background, so read the report only.",
            "Do not start background jobs.",
            "Start the build in the background and wait until it finishes, then report.",
            "If you start a background job, stay until it finishes, then hand back once.",
        )]
    with then("each runs unchanged"):
        for call in quiet:
            assert call.ran and "updatedInput" not in call.output.get("hookSpecificOutput", {})
    with when("the user turns live_notes.stay_line.tell_sender off"):
        home.step("off", "live_notes.stay_line.tell_sender")
        silent = chats.tool("WEB", "Agent", brief(prompt))
    with then("the line is still added, and the sender is not told"):
        assert silent.output["hookSpecificOutput"]["updatedInput"]["prompt"].endswith(stay)
        assert told not in silent.context
    with when("the user turns live_notes.stay_line off"):
        home.step("off", "live_notes.stay_line")
    with then("the brief runs as it was written"):
        assert "updatedInput" not in chats.tool("WEB", "Agent", brief(prompt)).output.get("hookSpecificOutput", {})


def test_a_message_that_carries_a_new_rule_reminds_the_sender_to_pass_it_on(home, chats):
    reminder = None
    with given("live_notes is on"):
        home.install()
        home.step("on", "live_notes")
        reminder = part_text(home, "broadcast.md")
    with when("a message to an agent carries a new rule"):
        rule = chats.send("WEB", "PostToolUse", "SendMessage", message("From now on, never push to main."),
                          tool_response=SENT)
    with then("the sender is reminded to add it to the notes and pass it on"):
        assert reminder in rule.context
    with and_("a subagent that sends a rule to another agent is reminded too"):
        assert reminder in chats.send("WEB", "PostToolUse", "SendMessage", message("Never push to main."),
                                      tool_response=SENT, agent_id="agent-1", agent_type="builder").context
    with when("a message carries no rule, goes to another chat's inbox, or went to a Remote Control session"):
        plain = chats.send("WEB", "PostToolUse", "SendMessage", message("Thanks, that looks good."),
                           tool_response=SENT)
        inbox = chats.send("WEB", "PostToolUse", "SendMessage",
                           message("Never push to main.", to="uds:/tmp/hubchats/docs.sock"), tool_response=SENT)
        remote = chats.send("WEB", "PostToolUse", "SendMessage", message("Never push to main.", to="DOCS"),
                            tool_response={"success": True, "message": "Sent to the Remote Control session DOCS"})
    with then("none of them gets the reminder"):
        assert reminder not in plain.context
        assert reminder not in inbox.context
        assert reminder not in remote.context
    with when("the user turns live_notes.broadcast off"):
        home.step("off", "live_notes.broadcast")
    with then("a rule goes out with no reminder"):
        assert reminder not in chats.send("WEB", "PostToolUse", "SendMessage", message("Never push to main."),
                                          tool_response=SENT).context


def test_the_notes_file_follows_its_path_setting_and_warns_once_as_it_grows(home, chats):
    custom = os.path.join(home.root, "notes", SESSIONS["WEB"] + ".md")
    with given("live_notes is on, with its path set to a folder of its own"):
        home.install()
        home.step("on", "live_notes")
        home.step("set", "live_notes.path", "~/notes/{session}.md")
    with when("the chat starts an agent without the file"):
        made = chats.tool("WEB", "Agent", brief("Report."))
    with then("it runs, and the file is made at the new path"):
        assert made.ran and os.path.exists(custom)
    with when("the notes file grows past 30 KB"):
        with open(custom, "a") as handle:
            handle.write("- a fact\n" * 3500)
        ok = f"Live notes: {custom}. Report."
        first = chats.tool("WEB", "Agent", brief(ok))
        second = chats.tool("WEB", "Agent", brief(ok))
    with then("the next brief carries one size warning, and the one after it does not"):
        warning = part_text(home, "size_warning.md", kb=30)
        assert first.ran and warning in first.context
        assert second.ran and warning not in second.context
    with when("it grows past the next 20 KB step"):
        with open(custom, "a") as handle:
            handle.write("- a fact\n" * 2300)
        third = chats.tool("WEB", "Agent", brief(ok))
    with then("one warning names 50 KB"):
        assert part_text(home, "size_warning.md", kb=50) in third.context
    with and_("the notes file itself was never changed by the warning"):
        assert os.path.getsize(custom) == len(part_text(home, "header.md") + "\n\n") + 9 * 5800


# the archive

STEPS = "HUB_TEST_ARCHIVE_STEPS"  # stops (exit) or pauses (sleep:SECONDS) a move at a named step


def notes_of(path, kb, rules_kb=0):
    """Notes of about kb kilobytes: rules, facts, undated lines, older dated events and the newest 20 KB.

    Returns the lines that must stay and the lines that must move, besides the older events, which move too.
    """
    stay = [
        "# Live notes for this chat\n", "\n", "## Standing rules (carry into every brief)\n",
        "- 10 Nov 01:10 an order from the user: a dated line under this heading stays.\n",
        "- Never change live files from an agent (undated, stays).\n",
    ]
    stay += ["- standing rule %04d, undated, kept: %s\n" % (n, "r" * 90) for n in range(rules_kb * 10)]
    stay += ["\n", "## Restart state\n"]
    state_moves = ["- 10 Nov 02:00 an old state line moves, the heading word state keeps nothing.\n"]
    stay += state_moves + ["## Log\n"]
    log_stay = [
        "- 10 Nov 00:46 RULE: run probes with HOME set to a temp folder.\n",
        "- 10 Nov 00:47 FACT: the build image has Python 3.13.\n",
        "- finisher DONE, a log line with no date.\n",
        "- Read /tmp/x/2026-11-10-notes.md, a near miss: the date is inside a path.\n",
    ]
    moves = [
        "- 10 Nov 00:45 builder handed back\n", "  Follow-up: a continuation line moves with its entry.\n",
        "- 2026-11-10 approvals finisher, an ISO date.\n", "- [10 Nov] popup builder, a date in brackets.\n",
        "- 14:45 a line with only a time.\n", "- ~01:30 an approximate time.\n", "- 11 Nov. 15:53 a date with a dot.\n",
    ]
    lines = stay + log_stay[:2] + moves + log_stay[2:]
    n = 0
    while sum(map(len, lines)) < (kb - 20) * 1024:
        lines.append("- 10 Nov %02d:%02d older event %05d %s\n" % (n // 60 % 24, n % 60, n, "o" * 150))
        n += 1
    newest = []
    while sum(map(len, newest)) < 20 * 1024 + 300:
        newest.append("- 11 Nov %02d:%02d newest event %05d %s\n" % (n // 60 % 24, n % 60, n, "n" * 150))
        n += 1
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write("".join(lines + newest))
    return [line for line in stay if line not in state_moves] + log_stay, state_moves + moves


def read(path):
    with open(path) as handle:
        return handle.read()


def split_once(original, notes, archive, archive_before=""):
    """Every line of the original is in the notes or in the archive, once, unchanged and in its order, and the
    archive starts with what it held before plus at most its own header."""
    archive_text = read(archive)
    assert archive_text.startswith(archive_before)
    known = {line for line in original.splitlines(keepends=True) if line.strip()}
    added = archive_text[len(archive_before):].splitlines(keepends=True)
    start = next(index for index, line in enumerate(added) if line in known)
    assert not any(line in known for line in added[:start])
    body, kept = added[start:], notes.splitlines(keepends=True)
    i = j = 0
    for line in original.splitlines(keepends=True):
        if i < len(kept) and kept[i] == line:
            i += 1
        elif j < len(body) and body[j] == line:
            j += 1
        else:
            raise AssertionError(f"a line was lost or changed: {line!r}")
    assert i == len(kept), "the notes gained a line"
    assert j == len(body), "the archive gained a line"


def no_leftovers(notes):
    folder = os.path.dirname(notes)
    return not os.path.exists(notes + ".archive-pending") and not any(
        name.endswith(".tmp") for name in os.listdir(folder))


def agent_call(home, chats, notes, steps="", background=False):
    """An Agent call from WEB that names the notes, through the real dispatcher, with test steps in its env."""
    data = chats.input("WEB", "PreToolUse", "Agent", brief(f"Live notes: {notes}. Read the docs and report."))
    args = [sys.executable, "-I", os.path.join(home.plugin, "lib", "hub", "dispatch.py"), "PreToolUse"]
    env = dict(home.env, **({STEPS: steps} if steps else {}))
    process = subprocess.Popen(args, cwd=home.work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
    process.stdin.write(json.dumps(data))
    process.stdin.close()
    if background:
        return process
    process.wait(timeout=60)
    return process


def wait_for_pause(notes, mover):
    """Wait until the move has read the notes and written its pending file, just before its paused step."""
    while not os.path.exists(notes + ".archive-pending"):
        assert mover.poll() is None, "the move ended before its pause"
        time.sleep(0.01)


def context_of(process):
    text = process.stdout.read()
    return json.loads(text).get("hookSpecificOutput", {}).get("additionalContext", "") if text.strip() else ""


def test_older_dated_lines_move_to_an_archive_named_after_the_notes_file(home, chats):
    notes = notes_path(home, "WEB")
    archive = notes[:-len(".md")] + "-archive.md"
    stay = moves = None
    with given("live_notes is on at its default path, and the notes are 22 KB, just under the 24 KB limit"):
        home.install()
        home.step("on", "live_notes")
        notes_of(notes, 22)
        original = read(notes)
    with when("the chat starts an agent"):
        under = agent_call(home, chats, notes)
    with then("nothing moves and no archive is made"):
        assert under.returncode == 0 and read(notes) == original and not os.path.exists(archive)
    with given("notes of 80 KB with rules, facts, undated lines and old and new dated lines"):
        stay, moves = notes_of(notes, 80)
        original = read(notes)
    with when("the chat starts an agent"):
        moved = agent_call(home, chats, notes)
    with then("the archive is made beside the notes, named after them"):
        assert moved.returncode == 0 and os.path.basename(archive) == "live_notes-archive.md"
        assert os.path.isfile(archive) and len(read(notes)) < 24 * 1024
    with and_("every line is in the notes or the archive, once, unchanged and in order"):
        split_once(original, read(notes), archive)
    with and_("rules, facts, undated lines and near misses stay, and dated lines move with their continuations"):
        kept, archived = read(notes), read(archive)
        assert all(line in kept for line in stay)
        assert all(line not in kept and line in archived for line in moves)
    with and_("the newest 20 KB stays byte for byte, and the chat is told where the older lines went"):
        assert kept.endswith(original[-20 * 1024:])
        assert archive in context_of(moved)
        assert no_leftovers(notes)
    with when("another agent starts with the notes still over the limit from undated rules"):
        notes_of(notes, 100, rules_kb=60)
        os.remove(archive)
        agent_call(home, chats, notes)
        before_notes, before_archive = read(notes), read(archive)
        again = agent_call(home, chats, notes)
    with then("both files stay byte for byte"):
        assert again.returncode == 0 and read(notes) == before_notes and read(archive) == before_archive
    with given("the path set to a dash name in a folder of its own, with an archive kept by hand"):
        home.step("set", "live_notes.path", "~/notes/{session}/live-notes.md")
        notes = os.path.join(home.root, "notes", SESSIONS["WEB"], "live-notes.md")
        archive = os.path.join(os.path.dirname(notes), "live-notes-archive.md")
        notes_of(notes, 80)
        original = read(notes)
        hand_made = "# Kept by hand\n- 9 Nov an old line kept by hand"
        with open(archive, "w") as handle:
            handle.write(hand_made)
    with when("the chat starts an agent"):
        agent_call(home, chats, notes)
    with then("the lines move to live-notes-archive.md after the old bytes, on their own lines"):
        split_once(original, read(notes), archive, archive_before=hand_made + "\n")
    with given("the limit set to 100 KB, and notes of 80 KB"):
        home.step("set", "live_notes.archive.above_bytes", "102400")
        os.remove(archive)
        notes_of(notes, 80)
        original = read(notes)
    with then("an agent start moves nothing"):
        agent_call(home, chats, notes)
        assert read(notes) == original and not os.path.exists(archive)
    with when("the limit is back at its default and the user turns live_notes.archive off"):
        home.step("set", "live_notes.archive.above_bytes", "24576")
        home.step("off", "live_notes.archive")
        agent_call(home, chats, notes)
    with then("still nothing moves"):
        assert read(notes) == original and not os.path.exists(archive)
    assert home.errors() == ""


def test_a_72_kb_notes_file_gets_under_the_24_kb_default_in_one_pass(home, chats):
    notes = notes_path(home, "WEB")
    archive = notes[:-len(".md")] + "-archive.md"
    with given("live_notes is on at its defaults and the notes are 72 KB of dated lines"):
        home.install()
        home.step("on", "live_notes")
        notes_of(notes, 72)
        original = read(notes)
    with when("the chat starts one agent"):
        moved = agent_call(home, chats, notes)
    with then("one pass leaves the notes under 24 KB, and every line is in the notes or the archive"):
        assert moved.returncode == 0 and len(read(notes).encode()) < 24 * 1024
        split_once(original, read(notes), archive)
        assert no_leftovers(notes)
    with given("a 40 KB file, over the new default and under the old one"):
        os.remove(archive)
        notes_of(notes, 40)
        original = read(notes)
    with when("the chat starts another agent"):
        agent_call(home, chats, notes)
    with then("older lines move and the notes end under 24 KB"):
        assert len(read(notes).encode()) < 24 * 1024
        split_once(original, read(notes), archive)


def test_a_user_who_set_a_higher_archive_limit_keeps_it(home, chats):
    notes = notes_path(home, "WEB")
    archive = notes[:-len(".md")] + "-archive.md"
    with given("the user set the limit to 56320 and the notes are 40 KB"):
        home.install()
        home.step("on", "live_notes")
        home.step("set", "live_notes.archive.above_bytes", "56320")
        notes_of(notes, 40)
        original = read(notes)
    with when("the chat starts an agent"):
        agent_call(home, chats, notes)
    with then("nothing moves"):
        assert read(notes) == original and not os.path.exists(archive)


def test_a_move_cut_short_or_raced_loses_no_line(home, chats):
    notes = notes_path(home, "WEB")
    archive = notes[:-len(".md")] + "-archive.md"
    with given("live_notes is on"):
        home.install()
        home.step("on", "live_notes")
    for step in ("after-lock", "after-pending", "after-notes", "after-archive"):
        with given(f"notes of 80 KB, and a move stopped hard at {step}"):
            for leftover in (archive, notes + ".archive-pending"):
                if os.path.exists(leftover):
                    os.remove(leftover)
            notes_of(notes, 80)
            original = read(notes)
            assert agent_call(home, chats, notes, steps=f"{step}=exit").returncode == 9
        with when("the next agent starts"):
            agent_call(home, chats, notes)
        with then("the move is finished, and every line is there once"):
            split_once(original, read(notes), archive)
            assert no_leftovers(notes)
    with given("notes of 80 KB, and another run holding the lock"):
        os.remove(archive)
        notes_of(notes, 80)
        original = read(notes)
        holder = open(notes + ".archive-lock", "a")
        fcntl.flock(holder, fcntl.LOCK_EX)
    with when("an agent starts"):
        blocked = agent_call(home, chats, notes)
    with then("it runs and moves nothing"):
        assert blocked.returncode == 0 and read(notes) == original and not os.path.exists(archive)
    with when("the lock is free and the next agent starts"):
        holder.close()
        agent_call(home, chats, notes)
    with then("the lines move"):
        split_once(original, read(notes), archive)
    with given("notes of 80 KB, and a move that pauses just before and after it swaps the notes"):
        os.remove(archive)
        notes_of(notes, 80)
        mover = agent_call(home, chats, notes, steps="before-replace=sleep:0.8,after-replace=sleep:0.8",
                           background=True)
    with when("one line is added after the read, and another writer opens the old file before the swap"):
        wait_for_pause(notes, mover)
        with open(notes, "a") as handle:
            handle.write("- 11 Nov 23:57 a line added after the read, before the swap\n")
        first = os.stat(notes).st_ino
        with open(notes, "a") as handle:
            deadline = time.time() + 5
            while os.stat(notes).st_ino == first and time.time() < deadline:
                time.sleep(0.02)
            handle.write("- 11 Nov 23:58 a line written into the old file during the swap\n")
        mover.wait(timeout=60)
    with then("both lines are in the notes once, and the rest moved"):
        kept = read(notes)
        assert kept.count("before the swap") == 1 and kept.count("during the swap") == 1
        assert "older event 00000" in read(archive) and "older event 00000" not in kept
        assert no_leftovers(notes)
    with given("notes of 80 KB, and a move that pauses just before the swap"):
        os.remove(archive)
        notes_of(notes, 80)
        mover = agent_call(home, chats, notes, steps="before-replace=sleep:0.8", background=True)
    with when("another writer rewrites a line in the notes"):
        wait_for_pause(notes, mover)
        text = read(notes).replace("approvals finisher", "approvals finisher (edited)")
        with open(notes, "w") as handle:
            handle.write(text)
        mover.wait(timeout=60)
    with then("the edit is kept and nothing moved"):
        assert "approvals finisher (edited)" in read(notes)
        assert not os.path.exists(archive) or not read(archive)
        assert no_leftovers(notes)
    with given("notes of 80 KB"):
        notes_of(notes, 80)
        original = read(notes)
    with when("six agents start at once while 200 lines are appended"):
        movers = [agent_call(home, chats, notes, background=True) for _ in range(6)]
        for number in range(200):
            with open(notes, "a") as handle:
                handle.write("- 11 Nov 23:59 raced line %03d\n" % number)
        for mover in movers:
            mover.wait(timeout=60)
    with then("every raced line is in the notes once, and the older lines moved once"):
        kept = read(notes)
        assert all(kept.count("raced line %03d\n" % number) == 1 for number in range(200))
        assert "raced line" not in read(archive)
        split_once(original, "".join(line for line in kept.splitlines(keepends=True) if "raced line" not in line),
                   archive)
        assert no_leftovers(notes)
    assert home.errors() == ""

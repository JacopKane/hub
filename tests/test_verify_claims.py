"""The coordinator's claim check: a step asked on an unchecked result gets a Not checked notice.

The coordinator is LOBBY, and API and WEB are topic chats. Each call is the
hook input Claude Code would send, fed to the real dispatcher in a temporary
HOME. hub's clock is fixed with HUB_TEST_NOW, so every recorded time is the
one the scenario sets.
"""
import json
import os

import pytest

from chats import SESSIONS, Chats
from steps import and_, given, then, when

BLOCK_ONCE = "coordinator.verify_claims.block_once"
MERGE_CLAIM = "CI passes on #12, merge it?"
DELETE_CLAIM = "API is ready, delete the worktree?"


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def at(home, hour_minute):
    home.env.update(HUB_TEST_NOW=f"2026-03-02T{hour_minute}:00Z", TZ="UTC")  # times show in the system zone


def part_text(home, name, **values):
    with open(os.path.join(home.plugin, "parts", "coordinator", "text", name)) as handle:
        return handle.read().strip().format(**values)


def notice(home, claim, since):
    return part_text(home, "not_checked_notice.md", claim=claim, since=since)


def dialog(question, label="Merge", description="Squash and merge"):
    return {"questions": [{"question": question, "header": "Merge", "multiSelect": False,
                           "options": [{"label": label, "description": description},
                                       {"label": "Wait", "description": "Leave it open"}]}]}


def shown(result):
    return result.output.get("systemMessage", "")


def blocked(result):
    return result.output.get("decision") == "block"


def coordinator_with_api(home, chats):
    """LOBBY coordinates from 14:00, and API and WEB run as topic chats."""
    home.install()
    home.step("set", "coordinator.name", "LOBBY")
    at(home, "14:00")
    chats.start("LOBBY", title="LOBBY")
    chats.start("API", title="API")
    chats.start("WEB", title="WEB")
    chats.send("LOBBY", "UserPromptSubmit", prompt="how is the fix going?")


def test_a_merge_question_with_no_fresh_check_shows_a_notice_and_a_recorded_check_clears_it(home, chats):
    with given("LOBBY coordinates from 14:00, with the claim check at its default"):
        coordinator_with_api(home, chats)
    with when("LOBBY asks to merge on a claim with no tag, then with a tag no recorded call backs"):
        untagged = chats.tool("LOBBY", "AskUserQuestion", dialog(MERGE_CLAIM))
        tagged = chats.tool("LOBBY", "AskUserQuestion", dialog(MERGE_CLAIM + " Checked: gh pr view 12"))
    with then("both dialogs open, each with a Not checked notice that names the claim and LOBBY's own start"):
        line = notice(home, MERGE_CLAIM, "this chat started at 14:00")
        assert untagged.ran and tagged.ran
        assert shown(untagged) == line and shown(tagged) == line
        assert "blocked" not in json.dumps(home.signals())
    with when("at 14:05 LOBBY reads the pull request, and asks again with that tag in backticks"):
        at(home, "14:05")
        chats.tool("LOBBY", "Bash", {"command": "gh pr view 12 --json statusCheckRollup"})
        checked = chats.tool("LOBBY", "AskUserQuestion", dialog(MERGE_CLAIM, description="Checked: `gh pr view 12`"))
    with then("the dialog opens clean, since the tag anywhere in the question counts"):
        assert checked.ran and shown(checked) == ""
    with and_("an honest unverified label passes, and a claim split over two sentences is no claim"):
        honest = chats.tool("LOBBY", "AskUserQuestion", dialog("CI passes on #13 (unverified), merge it?"))
        split = chats.tool("LOBBY", "AskUserQuestion", dialog("CI passes. Merge #13?"))
        assert shown(honest) == "" and shown(split) == ""
    with when("LOBBY ends a reply with a routine status row, and then with an unchecked ask"):
        status = chats.send("LOBBY", "Stop", last_assistant_message="API merged #12 (board, 14:05).")
        asking = chats.send("LOBBY", "Stop", last_assistant_message="Status is below.\n\nCI is green on #14, push it?")
    with then("the status row gets nothing, and the ask gets the notice without blocking the reply end"):
        assert status.output == {}
        assert shown(asking) == notice(home, "CI is green on #14, push it?", "this chat started at 14:00")
        assert not blocked(asking)
    with when("WEB, a topic chat, asks the same unchecked merge question and ends a reply with it"):
        web_dialog = chats.tool("WEB", "AskUserQuestion", dialog(MERGE_CLAIM))
        web_reply = chats.send("WEB", "Stop", last_assistant_message=MERGE_CLAIM)
    with then("topic chats are never checked"):
        assert web_dialog.ran and shown(web_dialog) == "" and shown(web_reply) == ""
    with when("the user turns the claim check off"):
        home.step("off", "coordinator.verify_claims")
    with then("the unchecked dialog opens with no notice"):
        assert shown(chats.tool("LOBBY", "AskUserQuestion", dialog(MERGE_CLAIM))) == ""


def test_a_check_older_than_a_restart_a_push_or_the_coordinators_own_start_is_stale(home, chats):
    with given("LOBBY read the pull request at 14:05, and API was resumed at 14:10"):
        coordinator_with_api(home, chats)
        at(home, "14:05")
        chats.tool("LOBBY", "Bash", {"command": "gh pr view 12"})
        at(home, "14:10")
        chats.send("API", "SessionStart", source="resume")
    with when("LOBBY asks to delete API's worktree with the 14:05 check as its tag"):
        stale = chats.tool("LOBBY", "AskUserQuestion", dialog(DELETE_CLAIM + " Checked: gh pr view 12"))
    with then("the notice names API's restart"):
        assert shown(stale) == notice(home, DELETE_CLAIM, "API started at 14:10")
    with when("LOBBY checks again at 14:15, then API pushes at 14:20"):
        at(home, "14:15")
        chats.tool("LOBBY", "Bash", {"command": "gh pr view 12"})
        fresh = chats.tool("LOBBY", "AskUserQuestion", dialog(DELETE_CLAIM + " Checked: gh pr view 12"))
        at(home, "14:20")
        chats.tool("API", "Bash", {"command": "cd work && FORCE=1 git -C work push origin fix"})
        pushed = chats.tool("LOBBY", "AskUserQuestion", dialog(DELETE_CLAIM + " Checked: gh pr view 12"))
    with then("the fresh check passes, and the push makes it stale"):
        assert shown(fresh) == ""
        assert shown(pushed) == notice(home, DELETE_CLAIM, "API ran a push at 14:20")
    for minute, start, command, kind in (("22", "~/.local", "git push origin fix", "push"),
                                         ("24", '"$HOME"/.local', "gh pr merge 12", "merge")):
        with when(f"LOBBY checks again, then API runs {command} with a stored key"):
            at(home, f"14:{int(minute) - 1}")
            chats.tool("LOBBY", "Bash", {"command": "gh pr view 12"})
            at(home, f"14:{minute}")
            chats.tool("API", "Bash", {"command": f"{start}/state/claude-hub/with-key GITHUB_TOKEN=WORK -- {command}"})
            changed = chats.tool("LOBBY", "AskUserQuestion", dialog(DELETE_CLAIM + " Checked: gh pr view 12"))
        with then("it makes the check stale like the bare command"):
            assert shown(changed) == notice(home, DELETE_CLAIM, f"API ran a {kind} at 14:{minute}")
    with when("LOBBY asks API by message at 14:25, and API then runs commands that only mention a push"):
        at(home, "14:25")
        chats.tool("LOBBY", "SendMessage", {"to": "API", "message": "Is the worktree still needed?"})
        at(home, "14:30")
        for command in ("git merge-base main fix", 'echo "git push"', "with-key WORK -- echo git push", "with-key WORK",
                        "cat <<EOF > notes.md\ngit push\nEOF", 'git commit -m "Notes\ngit push\nlater"',
                        'echo ""\necho "first\ngit push"', "ls  # then\n# git push"):
            chats.tool("API", "Bash", {"command": command})
        messaged = chats.tool("LOBBY", "AskUserQuestion", dialog(DELETE_CLAIM + " Checked: API"))
    with then("the message to API counts as the check, since API has not started, merged or pushed since"):
        assert shown(messaged) == ""
    with when("LOBBY itself is compacted at 14:40 and asks the same question"):
        at(home, "14:40")
        chats.send("LOBBY", "SessionStart", source="compact")
        compacted = chats.tool("LOBBY", "AskUserQuestion", dialog(DELETE_CLAIM + " Checked: API"))
    with then("its own checks from before the compaction no longer count"):
        assert shown(compacted) == notice(home, DELETE_CLAIM, "this chat started at 14:40")
    heredoc_commit = "git commit -m \"$(cat <<'EOF'\nKeep the cart\n\nIt doesn't empty.\nEOF\n)\""
    commands = (('git commit -m "Keep the cart\n\nIt stays full." && git push origin fix', "push"),
                (heredoc_commit + " && git push origin fix", "push"),
                (heredoc_commit + "\ngit push origin fix", "push"),
                ('gh pr merge 12 --squash --body "Keep the cart\nIt stays full."', "merge"),
                ("git add cart.py \\\n  && git push origin fix", "push"),
                ("git commit -m $'It doesn\\'t empty'\ngit push origin fix", "push"),
                ("git status  # what's left\ngit push origin fix", "push"))
    for minute, (command, kind) in enumerate(commands):
        with when(f"LOBBY checks again, then API runs a command over several lines: {command!r}"):
            at(home, f"15:{2 * minute:02d}")
            chats.tool("LOBBY", "Bash", {"command": "gh pr view 12"})
            at(home, f"15:{2 * minute + 1:02d}")
            fresh = chats.tool("LOBBY", "AskUserQuestion", dialog(DELETE_CLAIM + " Checked: gh pr view 12"))
            chats.tool("API", "Bash", {"command": command})
            changed = chats.tool("LOBBY", "AskUserQuestion", dialog(DELETE_CLAIM + " Checked: gh pr view 12"))
        with then("hub sees the push or merge in it, so the fresh check goes stale"):
            assert shown(fresh) == ""
            assert shown(changed) == notice(home, DELETE_CLAIM, f"API ran a {kind} at 15:{2 * minute + 1:02d}"), command


def test_a_message_to_a_chat_by_its_socket_address_counts_as_a_check_on_that_chat(home, chats):
    with given("LOBBY coordinates from 14:00, and API runs as a topic chat with its own inbox socket"):
        home.install()
        home.step("set", "coordinator.name", "LOBBY")
        at(home, "14:00")
        chats.start("LOBBY", title="LOBBY")
        api = chats.start("API", title="API", live=True, inbox=True, socket_name="inbox-7")
        chats.send("LOBBY", "UserPromptSubmit", prompt="how is the fix going?")
    with when("LOBBY messages API at its uds address, then asks to delete API's worktree"):
        at(home, "14:05")
        chats.tool("LOBBY", "SendMessage", {"to": "uds:" + api.address, "message": "Is the worktree still needed?"})
        asked = chats.tool("LOBBY", "AskUserQuestion", dialog(DELETE_CLAIM + " Checked: API"))
    with then("the message counts as the check, so the dialog opens with no notice"):
        assert shown(asked) == ""


def test_with_block_once_on_the_first_miss_each_prompt_is_held_back_and_a_reply_end_is_never_blocked_twice(
        home, chats):
    with given("LOBBY coordinates, and the user turns block_once on"):
        coordinator_with_api(home, chats)
        home.step("set", BLOCK_ONCE, "on")
    with when("LOBBY asks to merge on an unchecked claim, then asks a reworded question in the same prompt"):
        first = chats.tool("LOBBY", "AskUserQuestion", dialog(MERGE_CLAIM))
        second = chats.tool("LOBBY", "AskUserQuestion", dialog("CI is green on #12, so merge it now?"))
    with then("the first is refused with the check-once text, and the second opens with the notice"):
        assert first.refused
        assert first.reason == part_text(home, "verify_refusal.md", claim=MERGE_CLAIM,
                                         since="this chat started at 14:00")
        assert second.ran and shown(second).startswith("Not checked")
    with when("a new user prompt comes, and LOBBY ends its reply on an unchecked ask"):
        chats.send("LOBBY", "UserPromptSubmit", prompt="and the other one?")
        stopped = chats.send("LOBBY", "Stop", last_assistant_message=MERGE_CLAIM)
    with then("the reply end is blocked once with the reply text"):
        assert blocked(stopped)
        assert stopped.output["reason"] == part_text(home, "verify_stop.md", claim=MERGE_CLAIM,
                                                     since="this chat started at 14:00")
    with when("the reply end that the block caused carries the same ask"):
        again = chats.send("LOBBY", "Stop", last_assistant_message=MERGE_CLAIM, stop_hook_active=True)
    with then("it is only labelled"):
        assert not blocked(again) and shown(again).startswith("Not checked")
    with when("after another prompt, a reply end that some other block caused carries an ask"):
        chats.send("LOBBY", "UserPromptSubmit", prompt="next")
        handover = chats.send("LOBBY", "Stop", last_assistant_message=MERGE_CLAIM, stop_hook_active=True)
    with then("it is labelled and not blocked, so a reply end is never blocked twice in a row"):
        assert not blocked(handover) and shown(handover).startswith("Not checked")


def test_with_block_once_on_only_a_message_the_user_types_holds_a_question_back_again(home, chats):
    with given("LOBBY coordinates, block_once is on, and LOBBY's first unchecked merge question was held back"):
        coordinator_with_api(home, chats)
        home.step("set", BLOCK_ONCE, "on")
        assert chats.tool("LOBBY", "AskUserQuestion", dialog(MERGE_CLAIM)).refused
    with when("a task notice and a message from API come in, and LOBBY asks the same question after each"):
        after_notices = []
        for prompt in ('<task-notification id="job-3">The checks finished.</task-notification>',
                       "Another Claude session sent a message:\nCI passes on #12"):
            chats.send("LOBBY", "UserPromptSubmit", prompt=prompt)
            after_notices.append(chats.tool("LOBBY", "AskUserQuestion", dialog(MERGE_CLAIM)))
    with then("each opens with the notice, since the user typed nothing new"):
        assert all(result.ran and shown(result).startswith("Not checked") for result in after_notices)
    with when("the user types a new message, and LOBBY asks again"):
        chats.send("LOBBY", "UserPromptSubmit", prompt="merge it?")
        typed = chats.tool("LOBBY", "AskUserQuestion", dialog(MERGE_CLAIM))
    with then("it is held back once more"):
        assert typed.refused


def test_a_project_file_can_not_turn_block_once_on_and_a_damaged_record_lets_the_dialog_open(home, chats):
    project_file = os.path.join(home.work, ".hub", "hub.json")
    with given("LOBBY coordinates, and a cloned repo commits a file that turns block_once on"):
        coordinator_with_api(home, chats)
        home.write_json(project_file, {"version": 1, "flags": {BLOCK_ONCE: {"by": "user", "value": "on"}}})
    with when("LOBBY asks to merge on an unchecked claim in that repo"):
        asked = chats.tool("LOBBY", "AskUserQuestion", dialog(MERGE_CLAIM))
    with then("the repo file is ignored, so the dialog opens with only the notice"):
        assert asked.ran and shown(asked).startswith("Not checked")
    with when("LOBBY's record is damaged and it asks again"):
        with open(os.path.join(home.state, "sessions", SESSIONS["LOBBY"] + ".json"), "w") as handle:
            handle.write("{not json")
        damaged = chats.tool("LOBBY", "AskUserQuestion", dialog(MERGE_CLAIM))
    with then("the dialog opens with no notice and no error"):
        assert damaged.ran and shown(damaged) == ""

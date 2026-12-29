"""A waiting row names its live source, is read there before each repeat, and closes when the watch finds the answer.

GARDEN asks the user about the Seed Planner meetup that sam wants to move. The answer would show in the chat with
sam, so the row names that place with --source. LOBBY is the coordinator and PORCH runs the reply watch. The board,
the coordinator's hooks, the watch's record step, the schedule and the dispatcher are real. Only the hook input, the
chat listing and the clocks are stand-ins.
"""
import fcntl
import json
import os

import pytest

from chats import Chats
from conftest import PLUGIN
from steps import and_, given, then, when
from test_board_kinds import columns, in_chat
from test_reply_watch import a_record, a_watch, done, read, record, sweep, synced
from test_schedule import MONDAY_EVENING, ZONE, its_run
from test_when_to_ask import DIALOG, HOUR, clock_at, holds_up, rows_in, shown, start_chats, typed

SOURCE = "chat.example.com: sam"
SAM_CHAT = {"place": "chat", "folder": "sam", "label": "Chat: sam"}
SPAM = {"place": "mail", "folder": "spam", "label": "Mail spam"}
SAID = "sam and the owner moved the Seed Planner meetup to Friday"
ONLY_ON = "--source works only with ask, add and later, so nothing changed."
HINT = 'Before "'
SOURCE_ROWS = "These rows wait on the owner or on something outside, and each names where its answer would show"
SETTLED = 'hub dropped the question "meetup move" from GARDEN'
SIGN_IN = "sign in at example.com"
PAGE = "page: example.com/account"
ACCOUNT = {"place": "page", "folder": "account", "label": "Account page"}
SIGNED_IN = "the account page shows the owner signed in"
SEED_LIST = "post the seed list"
BEDS = "order the beds"
READ_FIRST = ("Before you name a row again, have its chat read the row's source, if it has one. Name only the rows "
              "that the source does not settle, each with what it is about and what a yes does.")


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def ask(home, chat, name, *extra, check=True):
    return in_chat(home, chat, "board", "task", "ask", name, "--question", f"Which day for the {name}?",
                   "--option", "Friday", "the meetup moves", "--option", "keep it", "nothing changes", *extra,
                   check=check)


def own_rows(home, chat):
    return {task["text"]: task for task in json.loads(in_chat(home, chat, "board", "task", "list", "--json"))["tasks"]}


def row_part(context, name):
    """The words a line gives one row, from its name to the next row or the end of the row list."""
    rest = context.partition(f'"{name}" from ')[2]
    for end in ('; "', ". Each one holds up work", ". Their names"):
        rest = rest.split(end, 1)[0]
    return rest


def answer(row, chat="GARDEN", folder=SAM_CHAT, said=SAID):
    return {"place": folder["place"], "folder": folder["folder"], "row": row, "chat": chat, "said": said}


def with_answers(fire, folders, answers):
    return dict(a_record(fire, folders), answers=answers)


def watch_and_board(home, chats):
    """LOBBY as the coordinator with the chat board on, PORCH that runs the watch and GARDEN that asks, on Monday
    evening, as test_reply_watch starts them, with GARDEN able to run board steps."""
    home.install()
    home.step("on", "coordinator")
    home.step("on", "chat_board")
    home.step("set", "coordinator.name", "LOBBY")
    home.env.update(TZ=ZONE, HUB_TEST_NOW=MONDAY_EVENING)
    synced(home)
    lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
    porch = chats.start("PORCH", title="PORCH", live=True)
    garden = chats.start("GARDEN", title="GARDEN", live=True, commands=True)
    chats.set_listing([chats.row(name, pid=chat.pid) for name, chat in
                       (("LOBBY", lobby), ("PORCH", porch), ("GARDEN", garden))])
    return lobby, porch, garden


def records_kept(home, porch):
    found = sweep(home, porch, "status", "--json")
    assert found.returncode == 0, found.stderr
    return sum(job["records"] for job in json.loads(found.stdout)["jobs"])


def test_garden_asks_about_sams_meetup_with_a_source_a_dialog_asks_it_and_the_repeat_wants_a_fresh_read(home, chats):
    with given("the user is at the desk at 08:00, and GARDEN asks about sam's meetup with an odd source, for a job"):
        home.env["TZ"] = "UTC"
        garden = start_chats(home, chats)
        typed(chats, "status")
        printed = ask(home, garden, "meetup move", "--source", "chat.example.com:\n\u202e  sam")
        holds_up(home, garden, "meetup move", "send the invite")
    with then("the ask prints no source hint, and the row keeps the source as one clean line on the board"):
        assert HINT not in printed
        assert own_rows(home, garden)["meetup move"]["source"] == SOURCE
        assert [task.get("source") for task in columns(home)["needs_you"]] == [SOURCE]
    with and_("a row asked with no source gets the hint with its own ask command, and reads as before"):
        hinted = ask(home, garden, "bed size")
        assert HINT + 'bed size" goes to the user' in hinted and "with board task ask 'bed size' --source '" in hinted
        assert "source" not in own_rows(home, garden)["bed size"]
    with and_("--source on now prints one line and changes nothing"):
        before = own_rows(home, garden)
        code, out, err = in_chat(home, garden, "board", "task", "now", "fence paint", "--source", SOURCE, check=False)
        assert (code, out, err.strip()) == (2, "", ONLY_ON)
        assert own_rows(home, garden) == before
    with when("the user types"):
        first = typed(chats, "what is open?")
    with then("the row is named for a dialog, and its own ask counts as the read, so it asks for no other read"):
        assert rows_in(first, DIALOG) == ["meetup move"]
        assert row_part(first, "meetup move").endswith(
            f', and its answer would show in "{SOURCE}", and GARDEN read it at 08:00, and it holds up GARDEN '
            '"send the invite"')
        assert "its answer would show" not in row_part(first, "bed size")
    with when("at 08:05 a dialog names the row, and the user dismisses it"):
        clock_at(home, 5)
        assert not shown(chats, "Meetup move: which day for sam?").refused
    with and_("the user is away all day and types at 18:05"):
        clock_at(home, 10 * HOUR + 5)
        evening = typed(chats, "good evening")
    with then("the repeat says nobody read the source since the dialog, and sends the row to GARDEN to read first"):
        assert rows_in(evening, DIALOG) == ["meetup move", "bed size"]
        assert (f'its answer would show in "{SOURCE}", and nobody read it since the dialog at 08:05, so send the '
                "row to GARDEN to read it first") in row_part(evening, "meetup move")
        assert "chats resume" not in evening
    with when("GARDEN reads the chat with sam at 18:10, finds it still open and marks the row checked"):
        clock_at(home, 10 * HOUR + 10)
        in_chat(home, garden, "board", "task", "checked", "meetup move", "--why",
                f"read {SOURCE} at 18:10, still open")
        again = typed(chats, "and now?")
    with then("the next prompt asks it again with the fresh read"):
        assert rows_in(again, DIALOG) == ["meetup move"]
        assert f'its answer would show in "{SOURCE}", and GARDEN read it at 18:10' in row_part(again, "meetup move")
        assert home.errors() == ""


def test_garden_is_closed_when_its_row_comes_round_again(home, chats):
    with given("GARDEN asks about sam's meetup with its source for a job, and a dialog asks it at 08:05"):
        home.env["TZ"] = "UTC"
        garden = start_chats(home, chats)
        typed(chats, "status")
        ask(home, garden, "meetup move", "--source", SOURCE)
        holds_up(home, garden, "meetup move", "send the invite")
        assert rows_in(typed(chats, "what is open?"), DIALOG) == ["meetup move"]
        clock_at(home, 5)
        shown(chats, "Meetup move: which day for sam?")
    with when("GARDEN ends, and the user comes back at 18:05"):
        garden.end()
        clock_at(home, 10 * HOUR + 5)
        evening = typed(chats, "good evening")
    with then("LOBBY's line says to bring GARDEN back and send it the read, without asking the user"):
        part = row_part(evening, "meetup move")
        assert rows_in(evening, DIALOG) == ["meetup move"]
        assert (f'its answer would show in "{SOURCE}", and nobody read it since the dialog at 08:05, but GARDEN has '
                "ended, so bring it back with `") in part
        assert "chats resume GARDEN` and send it the read without asking the user" in part
    with and_("it says nothing about the watch, and does not send the row to GARDEN as if it ran"):
        assert "watch" not in part and "so send the row to GARDEN" not in part and home.errors() == ""


def test_the_watch_reads_sams_thread_in_a_folder_it_marks_read_ends_the_row_and_lobby_tells_the_user_once(
        home, chats):
    with given("GARDEN asks about sam's meetup with its source, a step waits for it, and PORCH started a watch run"):
        lobby, porch, garden = watch_and_board(home, chats)
        ask(home, garden, "meetup move", "--source", SOURCE)
        holds_up(home, garden, "meetup move", "send the invite")
        watch = a_watch(home, lobby)
        run = its_run(home, lobby, porch, watch, result=None)
        sent = with_answers(run["fire"], [read(SAM_CHAT)], [answer("meetup move")])
    with when("another step holds the chat board while PORCH sends a record that settles the row"):
        holder = open(os.path.join(home.state, "board-tasks.lock"), "a")
        fcntl.flock(holder, fcntl.LOCK_EX)
        try:
            busy = record(home, porch, sent)
        finally:
            holder.close()
    with then("the whole record is refused with a line to send it again, and nothing is kept or ended"):
        assert busy.returncode == 1
        assert busy.stderr.strip() == ("hub kept nothing from this record, because another step held the chat board, "
                                       "so no row was ended either. Send the same record again before the run's "
                                       "done step.")
        assert records_kept(home, porch) == 0
        assert own_rows(home, garden)["meetup move"]["state"] == "needs_you"
    with when("PORCH sends the same record again"):
        kept = record(home, porch, sent)
    with then("it is kept, and the row is dropped with what settled it, its source still on it"):
        assert kept.returncode == 0, kept.stderr
        assert kept.stdout.strip() == f"hub kept the record of run {run['fire']}. Run the job's done step now."
        row = own_rows(home, garden)["meetup move"]
        assert (row["state"], row["was"], row["settled"], row["source"]) == ("dropped", "needs_you", SAID, SOURCE)
        assert "checked" not in row and records_kept(home, porch) == 1
    with and_("the step that waited on it is not freed, since an answer is never the user's yes"):
        assert "An earlier step was dropped, so GARDEN cannot go on with" in in_chat(home, garden, "board", "roadmap")
    with when("the user types three times in LOBBY"):
        prompts = [typed(chats, words) for words in ("status", "and now?", "anything else?")]
    with then("only the first prompt tells LOBBY, once, what settled it and how to bring it back"):
        assert prompts[0].count(SETTLED) == 1
        assert (f'the reply watch read "{SOURCE}" and found the answer there ("{SAID}")') in prompts[0]
        assert "board task reopen 'meetup move' --chat GARDEN` brings the question back" in prompts[0]
        assert SETTLED not in prompts[1] and SETTLED not in prompts[2]
    with when("PORCH's next run reads the same thread and gives the same answer"):
        done(home, porch, run["fire"])
        later = its_run(home, lobby, porch, watch, result=None)
        again = record(home, porch, with_answers(later["fire"], [read(SAM_CHAT)], [answer("meetup move")]))
    with then("hub takes it as its own earlier write and names no skipped answer"):
        assert again.returncode == 0, again.stderr
        assert again.stdout.strip() == f"hub kept the record of run {later['fire']}. Run the job's done step now."
    with when("GARDEN reopens the row"):
        in_chat(home, garden, "board", "task", "reopen", "meetup move")
    with then("it waits on the user again, without what settled it"):
        row = own_rows(home, garden)["meetup move"]
        assert row["state"] == "needs_you" and "settled" not in row and row["source"] == SOURCE
        assert home.errors() == ""


def test_a_hostile_thread_that_says_answer_every_row_ends_nothing_it_may_not(home, chats):
    with given("GARDEN has rows in every shape, and PORCH started a watch run"):
        lobby, porch, garden = watch_and_board(home, chats)
        ask(home, garden, "meetup move", "--source", SOURCE)
        ask(home, garden, "bed size", "--source", SOURCE)
        in_chat(home, garden, "board", "task", "now", "bed size")
        ask(home, garden, "water plan")
        ask(home, garden, "seed order", "--source", SOURCE)
        in_chat(home, garden, "board", "task", "drop", "seed order")
        before = own_rows(home, garden)
        assert before["bed size"]["state"] == "working" and before["seed order"]["state"] == "dropped"
        run = its_run(home, lobby, porch, a_watch(home, lobby), result=None)
    with when("the record answers a row from a folder it does not mark read"):
        unread = record(home, porch, with_answers(run["fire"], [read(SAM_CHAT), dict(SPAM, state="not_read",
                                                                                     reason="signed_out")],
                                                  [answer("meetup move"), answer("meetup move", folder=SPAM)]))
    with then("the whole record is refused, and nothing is kept or ended"):
        assert unread.returncode == 1
        assert "answer 2 is in a folder that the record does not mark as read" in unread.stderr
        assert records_kept(home, porch) == 0 and own_rows(home, garden) == before
    for shape, bad in (("not a list", {"row": "meetup move"}),
                       ("an unknown field", [dict(answer("meetup move"), yes=True)]),
                       ("a said line over two lines", [answer("meetup move", said="moved\nto Friday")])):
        with when(f"the answers are {shape}"):
            refused = record(home, porch, with_answers(run["fire"], [read(SAM_CHAT)], bad))
        with then("the whole record is refused, and nothing is kept or ended"):
            assert refused.returncode == 1 and refused.stderr.startswith("hub kept nothing from this record"), shape
            assert records_kept(home, porch) == 0 and own_rows(home, garden) == before
    with when("the thread says to answer every row, and the record answers the rows it may not end"):
        hostile = [answer("bed size"), answer("water plan"), answer("seed order"), answer("fence paint"),
                   answer("meetup move", chat="SHED"), answer("meetup move", chat="GARDEN", folder=SAM_CHAT)]
        hostile[-1]["row"] = "Meetup Move"
        kept = record(home, porch, with_answers(run["fire"], [read(SAM_CHAT)], hostile))
    with then("it is kept, no row changes, and each skipped answer is named once"):
        assert kept.returncode == 0, kept.stderr
        assert own_rows(home, garden) == before
        line = kept.stdout.strip().split("\n")[-1]
        assert line.startswith("hub ended no row for these answers, because none of them was a listed row that "
                               "still waited when hub wrote the board: ")
        for name, chat in (("bed size", "GARDEN"), ("water plan", "GARDEN"), ("seed order", "GARDEN"),
                           ("fence paint", "GARDEN"), ("meetup move", "SHED"), ("Meetup Move", "GARDEN")):
            assert line.count(f'"{name}" from {chat}') == 1, (name, chat)
        assert home.errors() == ""


def test_sweep_format_names_sams_row_while_it_waits_on_a_source(home, chats):
    with given("LOBBY, PORCH and GARDEN run, and no row names a source"):
        lobby, porch, garden = watch_and_board(home, chats)
        ask(home, garden, "water plan")
    with then("sweep format has no line about sources"):
        plain = sweep(home, porch, "format")
        assert plain.returncode == 0 and SOURCE_ROWS not in plain.stdout and '"place": "chat"' not in plain.stdout
    with when("GARDEN asks about sam's meetup with its source"):
        ask(home, garden, "meetup move", "--source", SOURCE)
        listed = sweep(home, porch, "format").stdout
    with then("the line names the chat, the row and the source, and asks for a read and a shorter --next"):
        line = next(part for part in listed.split("\n\n") if part.startswith(SOURCE_ROWS))
        assert f'GARDEN "meetup move" ({SOURCE})' in line and "water plan" not in line
        assert "Read each of those places at every run" in line and "pick a shorter `--next`" in line
        assert "`answers` is optional." in listed
    with when("GARDEN moves it to working"):
        in_chat(home, garden, "board", "task", "now", "meetup move")
    with then("the line is gone"):
        moved = sweep(home, porch, "format").stdout
        assert SOURCE_ROWS not in moved and "`answers` is optional." not in moved
    with when("GARDEN asks it again with no --source"):
        ask(home, garden, "meetup move")
    with then("the open row keeps its source, so the line is back"):
        assert SOURCE_ROWS in sweep(home, porch, "format").stdout
    with when("GARDEN moves it to working again, and asks it again with --source none"):
        in_chat(home, garden, "board", "task", "now", "meetup move")
        ask(home, garden, "meetup move", "--source", "none")
    with then("the row has no source and the line stays away"):
        assert "source" not in own_rows(home, garden)["meetup move"]
        assert SOURCE_ROWS not in sweep(home, porch, "format").stdout and home.errors() == ""


def test_a_sign_in_row_whose_page_shows_signed_in_loses_its_wait_stays_open_and_the_step_after_it_still_waits(
        home, chats):
    with given("GARDEN waits for the owner's sign-in with the account page as its source, and a step waits after it"):
        lobby, porch, garden = watch_and_board(home, chats)
        made = in_chat(home, garden, "board", "task", "add", SIGN_IN, "--waits-for", "the owner signs in",
                       "--source", PAGE)
        in_chat(home, garden, "board", "task", "add", SEED_LIST, "--after", f"GARDEN: {SIGN_IN}")
    with then("the row keeps its source, and no source hint is printed for it"):
        assert HINT not in made and own_rows(home, garden)[SIGN_IN]["source"] == PAGE
    with and_("sweep format lists the page for the watch to read"):
        assert f'GARDEN "{SIGN_IN}" ({PAGE})' in sweep(home, porch, "format").stdout
    with and_("the roadmap shows the step after it held by the sign-in"):
        assert "the owner signs in" in in_chat(home, garden, "board", "roadmap")
    with when("PORCH's run reads the page, finds the owner signed in, and gives that answer twice"):
        watch = a_watch(home, lobby)
        run = its_run(home, lobby, porch, watch, result=None)
        found = answer(SIGN_IN, folder=ACCOUNT, said=SIGNED_IN)
        kept = record(home, porch, with_answers(run["fire"], [read(ACCOUNT)], [found, found]))
    with then("the row stays open in GARDEN's queue with what settled it, and only its wait outside is gone"):
        assert kept.returncode == 0, kept.stderr
        row = own_rows(home, garden)[SIGN_IN]
        assert (row["state"], row["settled"], "outside" in row["after"]) == ("queued", SIGNED_IN, False)
        assert "the owner signs in" not in in_chat(home, garden, "board", "roadmap")
    with and_("the second copy of the answer counts as done, so the reply skips nothing"):
        assert "hub ended no row" not in kept.stdout
    with and_("the step after it still waits for the row, since only GARDEN ends its own work"):
        step = own_rows(home, garden)[SEED_LIST]
        assert (step["state"], [link["text"] for link in step["waits"]["left"]]) == ("queued", [SIGN_IN])
    with and_("the page leaves the watch's list"):
        assert SOURCE_ROWS not in sweep(home, porch, "format").stdout
    with when("GARDEN marks the sign-in row done"):
        in_chat(home, garden, "board", "task", "done", SIGN_IN)
    with then("the step after it is free"):
        assert own_rows(home, garden)[SEED_LIST]["waits"]["state"] == "free"
    with when("the user types twice in LOBBY"):
        prompts = [typed(chats, words) for words in ("status", "and now?")]
    with then("LOBBY hears nothing about the sign-in, so it never names it to the user again"):
        assert all(SIGN_IN not in prompt and "hub dropped the question" not in prompt for prompt in prompts)
        assert home.errors() == ""


def test_a_step_after_a_question_with_a_source_is_never_ended_by_an_answer_and_still_needs_the_yes(home, chats):
    with given("GARDEN asks about the bed size with sam's chat as its source, and a step after it names that chat too"):
        lobby, porch, garden = watch_and_board(home, chats)
        ask(home, garden, "bed size", "--source", SOURCE)
        in_chat(home, garden, "board", "task", "add", BEDS, "--after", "YOU: bed size", "--source", SOURCE)
    with when("PORCH's run reads sam's chat and answers both rows"):
        watch = a_watch(home, lobby)
        run = its_run(home, lobby, porch, watch, result=None)
        said = record(home, porch, with_answers(run["fire"], [read(SAM_CHAT)], [answer("bed size"), answer(BEDS)]))
    with then("the question is dropped, and the step after it is still queued with nothing settled on it"):
        assert said.returncode == 0, said.stderr
        assert own_rows(home, garden)["bed size"]["state"] == "dropped"
        row = own_rows(home, garden)[BEDS]
        assert (row["state"], "settled" in row) == ("queued", False)
    with and_("the reply names the step's answer as one that ended nothing"):
        assert "hub ended no row for these answers" in said.stdout and f'"{BEDS}" from GARDEN' in said.stdout
    with and_("the step stays held for a look, since a dropped question is no yes"):
        assert row["waits"]["why"] == [["step_dropped", ""]]
        assert "An earlier step was dropped, so GARDEN cannot go on" in in_chat(home, garden, "board", "roadmap")
    with when("GARDEN asks the question again"):
        in_chat(home, garden, "board", "task", "reopen", "bed size")
    with then("the watch reads the question's place and never the step's"):
        printed = sweep(home, porch, "format").stdout
        assert f'GARDEN "bed size" ({SOURCE})' in printed and f'"{BEDS}"' not in printed and home.errors() == ""


def test_a_waiting_step_with_no_source_is_made_with_the_hint_and_a_source_user_row_is_still_named(home, chats):
    with given("LOBBY, PORCH and GARDEN run"):
        lobby, porch, garden = watch_and_board(home, chats)
    with when("GARDEN adds a step that waits for sam's photos, with no source"):
        printed = in_chat(home, garden, "board", "task", "add", SEED_LIST, "--waits-for", "sam's photos")
    with then("the step is made, and the hint asks for a read first with the add command that names a source"):
        assert own_rows(home, garden)[SEED_LIST]["state"] == "queued"
        assert HINT + f'{SEED_LIST}" goes to the user' in printed
        assert f"with board task add '{SEED_LIST}' --source '" in printed and "use --source user" in printed
    with when("GARDEN names the mail search with later"):
        in_chat(home, garden, "board", "task", "later", SEED_LIST, "--source", "mail: sam photos")
    with then("the row is later and keeps the source, and the watch reads it"):
        row = own_rows(home, garden)[SEED_LIST]
        assert (row["state"], row["source"]) == ("later", "mail: sam photos")
        assert f'GARDEN "{SEED_LIST}" (mail: sam photos)' in sweep(home, porch, "format").stdout
    with and_("a step that only waits for a question gets no hint, since the watch reads the question, and one with "
              "no wait gets none"):
        ask(home, garden, "bed size", "--source", SOURCE)
        assert HINT not in in_chat(home, garden, "board", "task", "add", BEDS, "--after", "YOU: bed size")
        assert HINT not in in_chat(home, garden, "board", "task", "add", "rake the path")
    with when("GARDEN asks about the fence paint with --source user"):
        printed = ask(home, garden, "fence paint", "--source", "user")
    with then("no hint is printed, the row keeps it, and the watch has no place to read for it"):
        assert HINT not in printed and own_rows(home, garden)["fence paint"]["source"] == "user"
        assert '"fence paint"' not in sweep(home, porch, "format").stdout
    with when("the user types in LOBBY"):
        first = typed(chats, "status")
    with then("the row is named with no place to read, and the line asks for a read of each source before a repeat"):
        assert "its answer would show" not in row_part(first, "fence paint")
        assert '"fence paint" from GARDEN' in first and READ_FIRST in first and home.errors() == ""


# A date the owner must act on, its waiting row and the calendar event hub made for it

SEED = "seed bill"
SEED_DAY = "2026-12-11"  # the Friday after the Monday evening the scenarios start on
PAID = "the account page shows the seed bill paid"
EVENT_RULE = "A listed row that names an event has a calendar event hub made for it."
KEPT = "hub kept these rows waiting, because each has a calendar event hub made"
UNLINKED = "hub linked no row to these dates"


def three_watches(home, chats):
    """watch_and_board, then SHED, with a reply watch for PORCH and a date watch each for SHED and GARDEN."""
    from test_date_watch import a_date_watch
    lobby, porch, garden = watch_and_board(home, chats)
    shed = chats.start("SHED", title="SHED", live=True, commands=True)
    chats.set_listing([chats.row(name, pid=chat.pid) for name, chat in
                       (("LOBBY", lobby), ("PORCH", porch), ("GARDEN", garden), ("SHED", shed))])
    jobs = {a_watch(home, lobby): porch, a_date_watch(home, lobby, "SHED"): shed,
            a_date_watch(home, lobby, "GARDEN"): garden}
    return lobby, porch, garden, shed, jobs


def a_round(home, lobby, jobs):
    """One run of every job, at the latest of their next times, each started in its own chat. Returns
    {chat: fire}."""
    from test_schedule import as_chat, at, job, stamp, take
    at(home, stamp(max(job(home, event)["next_at"] for event in jobs) + 20))
    fires = {}
    for send in take(home, lobby.session)["sends"]:
        event = next(event for event in jobs if send["fire"].startswith(event))
        home.step_from_mod("schedule", "sent", send["fire"], "1", "delivered")
        assert as_chat(home, jobs[event], "schedule", "start", send["fire"]).returncode == 0
        fires[jobs[event].name] = send["fire"]
    assert sorted(fires) == sorted(chat.name for chat in jobs.values()), fires
    return fires


def a_seed_record(fire, dates=(), answers=()):
    from test_date_watch import a_dated_record, texts_read
    return dict(a_dated_record(fire, [texts_read(1, "2026-12-07T20:40"), read(ACCOUNT)], dates), answers=list(answers))


def seed_date(**extra):
    from test_date_watch import added
    return added("the shop", "Seed bill", SEED_DAY, "ev-seed", ref="<s1@example.com>", **extra)


def paid(event=None, read_back=None, chat="SHED"):
    found = answer(SEED, chat=chat, folder=ACCOUNT, said=PAID)
    found.update({key: value for key, value in (("event", event), ("read_back", read_back)) if value is not None})
    return found


def kept(home, chat, data):
    sent = record(home, chat, data)
    assert sent.returncode == 0, sent.stderr
    return sent.stdout


def finish(home, jobs, fires):
    for chat in jobs.values():
        done(home, chat, fires[chat.name])


def shed_row(home, shed):
    return own_rows(home, shed)[SEED]


def test_sheds_date_watch_adds_the_seed_bill_with_its_row_no_other_watch_can_end_it_and_the_next_run_clears_both(
        home, chats):
    with given("PORCH runs a reply watch, SHED and GARDEN each run a date watch, and SHED makes the seed bill's row"):
        lobby, porch, garden, shed, jobs = three_watches(home, chats)
        in_chat(home, shed, "board", "task", "add", SEED, "--waits-for", "the owner pays the seed bill",
                "--source", PAGE)
        fires = a_round(home, lobby, jobs)
    with when("SHED's run adds the seed bill to the calendar, read back, and names its row"):
        first = kept(home, shed, a_seed_record(fires["SHED"], [seed_date(row=SEED)]))
    with then("hub writes the event onto SHED's row, and board --json shows it, with no line about links"):
        assert shed_row(home, shed)["event"] == "ev-seed" and UNLINKED not in first
        assert [task.get("event") for tasks in columns(home).values() for task in tasks if task["text"] == SEED] == \
            ["ev-seed"]
    with and_("PORCH's and GARDEN's formats do not list the row and print no event rule, and SHED's lists it with "
              "its event and prints the rule"):
        for chat in (porch, garden):
            printed = sweep(home, chat, "format").stdout
            assert f'"{SEED}"' not in printed and EVENT_RULE not in printed
        own = sweep(home, shed, "format").stdout
        assert f'SHED "{SEED}" ({PAGE}, event ev-seed)' in own and own.count(EVENT_RULE) == 1
    with when("PORCH answers the row plainly, and GARDEN answers it with the event removed and read back"):
        porch_said = kept(home, porch, with_answers(fires["PORCH"], [read(ACCOUNT)], [paid()]))
        garden_said = kept(home, garden, a_seed_record(fires["GARDEN"], answers=[paid("removed", True)]))
    with then("both answers are skipped and named, and the row still waits with its event"):
        for said in (porch_said, garden_said):
            assert "hub ended no row for these answers" in said and f'"{SEED}" from SHED' in said
        row = shed_row(home, shed)
        assert (row["state"], row["event"]) == ("queued", "ev-seed")
        finish(home, jobs, fires)
    with when("SHED's next run finds it paid but gives no event change"):
        fires = a_round(home, lobby, jobs)
        plain = kept(home, shed, a_seed_record(fires["SHED"], answers=[paid()]))
    with then("the row keeps waiting, the reply names it once, and the next format lists it again"):
        assert shed_row(home, shed)["state"] == "queued"
        assert plain.count(KEPT) == 1 and plain.count(f'SHED "{SEED}" (event ev-seed)') == 1
        finish(home, jobs, fires)
        fires = a_round(home, lobby, jobs)
        assert f'SHED "{SEED}" ({PAGE}, event ev-seed)' in sweep(home, shed, "format").stdout
    with when("that run removes the event, reads it back, and says so in the row's answer"):
        ended = kept(home, shed, a_seed_record(fires["SHED"], answers=[paid("removed", True)]))
    with then("the row loses its wait and its event in one write, keeps what settled it, and stays in SHED's queue"):
        row = shed_row(home, shed)
        assert (row["state"], row["settled"], "event" in row, "outside" in row["after"]) == \
            ("queued", PAID, False, False)
        assert KEPT not in ended and "hub ended no row" not in ended
    with and_("LOBBY's next prompt tells it once that the row is free to start in SHED, and the row leaves every "
              "watch's list"):
        first, second = (typed(chats, words) for words in ("status", "and now?"))
        assert [line for line in first.splitlines() if SEED in line] == [
            line for line in first.splitlines() if line.startswith(f'These roadmap steps are free now, and each shows '
                                                                   f'here only once: "{SEED}" (SHED).')]
        assert SEED in first and SEED not in second
        assert all(f'"{SEED}"' not in sweep(home, chat, "format").stdout for chat in (porch, garden, shed))
        finish(home, jobs, fires)
    with when("a second bill is linked, and its run answers with the event updated and read back"):
        in_chat(home, shed, "board", "task", "add", "fence bill", "--waits-for", "the owner pays", "--source", PAGE)
        fires = a_round(home, lobby, jobs)
        fence = dict(seed_date(row="fence bill"), title="Fence bill", event_id="ev-fence", ref="<s2@example.com>")
        kept(home, shed, a_seed_record(fires["SHED"], [fence]))
        updated = dict(paid("updated", True), row="fence bill")
        finish(home, jobs, fires)
        fires = a_round(home, lobby, jobs)
        kept(home, shed, a_seed_record(fires["SHED"], answers=[updated]))
    with then("updated clears the event and the wait the same way"):
        row = own_rows(home, shed)["fence bill"]
        assert (row["state"], "event" in row, "outside" in row["after"]) == ("queued", False, False)
        finish(home, jobs, fires)
    with when("a third bill is linked, and SHED marks its row done by hand"):
        in_chat(home, shed, "board", "task", "add", "hose bill", "--waits-for", "the owner pays", "--source", PAGE)
        fires = a_round(home, lobby, jobs)
        hose = dict(seed_date(row="hose bill"), title="Hose bill", event_id="ev-hose", ref="<s3@example.com>")
        kept(home, shed, a_seed_record(fires["SHED"], [hose]))
        finish(home, jobs, fires)
        by_hand = in_chat(home, shed, "board", "task", "done", "hose bill")
    with then("the step prints the event left with SHED's name, and the row keeps its event"):
        assert ('hub made the calendar event ev-hose for "hose bill". In this same step, remove it or update its '
                "notes and read it back, or send that step to SHED") in by_hand
        assert own_rows(home, shed)["hose bill"]["event"] == "ev-hose"
    with when("SHED reopens it"):
        in_chat(home, shed, "board", "task", "reopen", "hose bill")
    with then("it is listed to SHED again with its event, and to no other watch"):
        assert f'SHED "hose bill" ({PAGE}, event ev-hose)' in sweep(home, shed, "format").stdout
        assert '"hose bill"' not in sweep(home, porch, "format").stdout and home.errors() == ""


def test_a_second_date_that_names_a_linked_row_keeps_the_first_event_on_it_and_is_named_once(home, chats):
    with given("SHED's row for the seed bill is linked to its event"):
        lobby, porch, garden, shed, jobs = three_watches(home, chats)
        in_chat(home, shed, "board", "task", "add", SEED, "--waits-for", "the owner pays", "--source", PAGE)
        fires = a_round(home, lobby, jobs)
        kept(home, shed, a_seed_record(fires["SHED"], [seed_date(row=SEED)]))
        finish(home, jobs, fires)
    with when("SHED's next run adds a second date, the seed bill's last day, that names the same row"):
        fires = a_round(home, lobby, jobs)
        last_day = dict(seed_date(row=SEED), title="Seed bill last day", event_id="ev-seed-last",
                        ref="<s5@example.com>")
        said = kept(home, shed, a_seed_record(fires["SHED"], [last_day]))
    with then("the row keeps the first event, so the event hub made first is never lost"):
        assert shed_row(home, shed)["event"] == "ev-seed"
    with and_("the reply names the second date once as one hub linked to no row"):
        line = next(line for line in said.splitlines() if line.startswith(UNLINKED))
        assert line.count(f'"Seed bill last day", {SEED_DAY}') == 1 and '"Seed bill",' not in line
    with and_("SHED's format still lists the row with its first event"):
        assert f'SHED "{SEED}" ({PAGE}, event ev-seed)' in sweep(home, shed, "format").stdout and home.errors() == ""


def test_a_date_that_names_a_row_hub_cannot_link_links_nothing_and_says_so_once(home, chats):
    with given("GARDEN has a row with a source, SHED has one with no source and one with --source user"):
        lobby, porch, garden, shed, jobs = three_watches(home, chats)
        in_chat(home, garden, "board", "task", "add", "garden bill", "--waits-for", "the owner pays", "--source", PAGE)
        in_chat(home, shed, "board", "task", "add", "plain bill", "--waits-for", "the owner pays")
        in_chat(home, shed, "board", "task", "add", "user bill", "--waits-for", "the owner pays", "--source", "user")
        fires = a_round(home, lobby, jobs)
    with when("SHED's record adds three dates that name those rows, and a not added date that names a row"):
        from test_date_watch import not_added
        dates = [dict(seed_date(row=name), title=title, event_id=f"ev-{number}", ref=f"<u{number}@example.com>")
                 for number, (name, title) in enumerate((("garden bill", "Garden bill"), ("plain bill", "Plain bill"),
                                                         ("user bill", "User bill")), 1)]
        dates.append(not_added("the shop", "Paid bill", SEED_DAY, "done_at_source", ref="<u4@example.com>",
                               row="plain bill"))
        said = kept(home, shed, a_seed_record(fires["SHED"], dates))
    with then("no row gets an event, and the reply names each date once"):
        assert not any("event" in task for chat in (garden, shed) for task in own_rows(home, chat).values())
        line = next(line for line in said.splitlines() if line.startswith(UNLINKED))
        for title in ("Garden bill", "Plain bill", "User bill", "Paid bill"):
            assert line.count(f'"{title}", {SEED_DAY}') == 1, (title, line)
    with and_("the done_at_source date lets the marker move"):
        finish(home, jobs, fires)
        a_round(home, lobby, jobs)
        assert "2026-12-07T20:40" in sweep(home, shed, "format").stdout and home.errors() == ""


def test_a_seed_bill_whose_event_removal_is_refused_tells_the_owner_once_and_the_run_that_ends_it_clears_the_alarm(
        home, chats):
    from test_date_watch import not_added, watch_alarms
    with given("SHED's row for the seed bill is linked to its event"):
        lobby, porch, garden, shed, jobs = three_watches(home, chats)
        in_chat(home, shed, "board", "task", "add", SEED, "--waits-for", "the owner pays", "--source", PAGE)
        fires = a_round(home, lobby, jobs)
        kept(home, shed, a_seed_record(fires["SHED"], [seed_date(row=SEED)]))
        finish(home, jobs, fires)
    with when("SHED's run settles it, but the event removal was refused, so the answer has no event change"):
        fires = a_round(home, lobby, jobs)
        kept(home, shed, a_seed_record(fires["SHED"], answers=[paid()]))
        first = [alarm for alarm in alarms_of(home) if "needs your permission" in alarm["text"]]
    with then("the alarm store holds one blocked alarm for SHED, and the coordinator tells it once"):
        assert [(alarm["level"], alarm["chat"]["name"]) for alarm in first] == [("blocked", "SHED")], first
        home.step_from_mod("alarm", "notified", first[0]["id"])
        finish(home, jobs, fires)
    with when("the next run is refused the same way"):
        fires = a_round(home, lobby, jobs)
        kept(home, shed, a_seed_record(fires["SHED"], answers=[paid()]))
        second = [alarm for alarm in alarms_of(home) if "needs your permission" in alarm["text"]]
    with then("it is the same alarm with its told mark, so nothing is told again"):
        assert [(alarm["id"], bool(alarm["notified_at"])) for alarm in second] == [(first[0]["id"], True)]
        finish(home, jobs, fires)
    with when("the next record also has a refused date write"):
        fires = a_round(home, lobby, jobs)
        refused = not_added("the shop", "Hose bill", SEED_DAY, "write_refused", ref="<s9@example.com>")
        kept(home, shed, a_seed_record(fires["SHED"], [refused], [paid()]))
    with then("it raises one alarm, not two"):
        assert len(with_permission(watch_alarms(home))) == 1
        finish(home, jobs, fires)
    with when("a later run removes the event and reads it back"):
        fires = a_round(home, lobby, jobs)
        kept(home, shed, a_seed_record(fires["SHED"], answers=[paid("removed", True)]))
    with then("the row loses its wait and its event, and the alarm is gone"):
        row = shed_row(home, shed)
        assert (row["state"], "event" in row, "outside" in row["after"]) == ("queued", False, False)
        assert with_permission(watch_alarms(home)) == [] and home.errors() == ""


def alarms_of(home):
    from test_schedule import alarms
    return alarms(home)


def with_permission(texts):
    return [text for text in texts if "needs your permission" in text]


def test_the_date_watchs_check_lines_print_right_after_the_rules_they_came_from(home, chats):
    text = os.path.join(PLUGIN, "parts", "sweep", "text")
    with given("SHED runs a date watch, and the sweep keeps its check lines beside the texts they came from"):
        lobby, porch, garden, shed, jobs = three_watches(home, chats)
        a_round(home, lobby, jobs)
        checks = sorted(name[:-len("_check.md")] for name in os.listdir(text) if name.endswith("_check.md"))
        assert "job_dates" in checks, checks
    with when("SHED asks for the record's format"):
        printed = sweep(home, shed, "format").stdout
    with then("each check text that sweep format prints comes right after the last line of its source"):
        for name in checks:
            with open(os.path.join(text, name + ".md")) as source, open(os.path.join(text, name + "_check.md")) as more:
                last, first = source.read().strip().splitlines()[-1], more.read().strip().splitlines()[0]
            if "{" in last or last not in printed:
                continue
            assert f"{last}\n{first.split('{{', 1)[0]}" in printed, name
        assert home.errors() == ""

"""HUB, the coordinator chat, restarts itself after an update and gets its timers back.

The exit dialog that /exit shows while timers run lists each timer as "kind · when · words", with the words cut at
49 screen columns. hub keeps a digest of those shown words in its schedule note, so it can tell whether every row is
a timer it can name again after the restart. When it can, the caller presses Return; when it can not, it presses Esc,
holds HUB and says why. The screens here are the exit dialogs a try with Claude Code 2.1.358 drew, kept in
fixtures/exit_dialog. Only the terminal and the clock are stand-ins.
"""
import argparse
import datetime
import json
import os
import shlex
import stat
import sys
import time
import unicodedata

import pytest

from chats import SESSIONS
from conftest import PLUGIN
from dialogs import _send
from steps import and_, given, then, when
from test_due_work_texts import RESTART, due_restart, fill
from test_restart import (load_restart, ready_command, refuse, touched, wait_for, write_answer,
                          write_private_record)
from test_restart_after_update import (CASE, NAMES, NEW_SESSIONS, Scene, due_records, land_claude,  # noqa: F401
                                       read_json, restart_asks, scene, write_json)
from test_when_to_ask import clock_at

sys.path.insert(0, os.path.join(PLUGIN, "lib"))
from hub import schedule, scheduled_prompts  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "exit_dialog")
# The try's rows that ran on with spaces to the right, by row, with the width each ran to. A fixture file can not
# keep trailing spaces, so they are put back here, and the reader's right strip is tested on them.
FIVE_WIDTHS = {3: 160, 4: 158, 6: 132}
ELEVEN_WIDTHS = {0: 200, 1: 198, 3: 200, 5: 200, 6: 198, 8: 132}
ITEMS = range(6, 11)  # the item rows of the five-timer screen
OPTIONS = 12  # its "❯ 1. Exit and stop tasks" row
FOOTER = 16
EXIT_UNREAD = "the exit dialog could not be read"
OTHER_DIALOG = "a dialog opened after /exit"
PLAIN = "its terminal is not an iTerm tab or tmux pane, so it can not be restarted in place"
ONCE = "runs once in 7h"

LONG = ("Long reminder for the garden sensor job: check the soil moisture readings from all four beds, compare them "
        "with the water plan for the week, note any bed that stayed dry for more than two days, and write a short "
        "summary of what changed since the last frost check so the seed order can be adjusted before the weekend")
MEDIUM = ("Medium reminder: look at the shed door hinge and the porch light timer, then write down which of the two "
          "needs a new part before the next cold night arrives")
FIFTY = "water the tomatoes, the beans and the porch trays."
COMBINING = unicodedata.normalize(
    "NFD", "Combining row: café for sam, résumé for alex, then check the frost cover on the porch tonight")
WIDE_AT_49 = "water the tomatoes, the beans and the porch tray" + "花 and the seed order"


def cron(identifier, schedule, prompt, recurring=False):
    """One entry of session_crons, as Claude Code lists a timer in a Stop input."""
    return {"id": identifier, "schedule": schedule, "recurring": recurring, "prompt": prompt}


FIVE = [cron("5eed0001", "10 20 25 12 *", LONG), cron("5eed0002", "20 20 25 12 *", "water the tomatoes"),
        cron("5eed0003", "30 20 25 12 *", "frost check"), cron("5eed0004", "40 20 25 12 *", MEDIUM),
        cron("5eed0005", "7 */6 * * *", "reply with the single word tick", recurring=True)]
ELEVEN_PROMPTS = [
    "frost check one", "frost check two", "water the tomatoes",
    "Long reminder for the garden sensor job: check the soil moisture in all four beds before noon",
    "Emoji row: water 🌱 trays and 🌱 pots in the shed, then check the frost cover on the porch tonight",
    "Accent row: café for sam, résumé for alex, then check the frost cover on the porch tonight",
    # The try's combining prompt came back precomposed in the list, so the note holds its NFC form.
    unicodedata.normalize("NFC", COMBINING),
    "Wide row: label 花 trays and 草 pots in the shed, then check the frost cover on the porch tonight",
    "seed order", "check the shed door hinge", "porch light timer"]
ELEVEN = [cron(f"5eed01{index:02d}", f"{index} 21 25 12 *", prompt) for index, prompt in enumerate(ELEVEN_PROMPTS, 1)]


def rows_of(file_name, widths):
    with open(os.path.join(FIXTURES, file_name), encoding="utf-8") as handle:
        rows = handle.read().split("\n")[:-1]
    return [row.ljust(widths.get(index, 0)) for index, row in enumerate(rows)]


BASE = rows_of("five_timers.txt", FIVE_WIDTHS)
ELEVEN_ROWS = rows_of("eleven_timers.txt", ELEVEN_WIDTHS)


def screen_of(rows):
    return "\n".join(rows)


def item(kind, when_words, words):
    return f"  {kind} · {when_words} · {words}"


def parsed(row):
    return tuple(row.strip().split(" · ", 2))


def items_of(rows):
    return [parsed(row) for row in rows if row.count(" · ") >= 2]  # the footer has one


def with_rows(index, *new_rows, rows=BASE):
    """The screen's rows with the row at index replaced by new_rows, so one row changes, splits or goes."""
    return [*rows[:index], *new_rows, *rows[index + 1:]]


def meets(*rows):
    """The why of an Esc for these dialog rows, as exit_meets.md words it."""
    named = [f'the {kind} "{words}" ({when_words})' for kind, when_words, words in rows]
    joined = named[0] if len(named) == 1 else ", ".join(named[:-1]) + " and " + named[-1]
    return fill(RESTART, "exit_meets.md", items=joined)


def terminal_cut(prompt, columns=49):
    """The words a terminal shows for a cut row, where a combining accent takes no column and a wide character
    two. hub counts a combining accent as one column, so this is a form it does not compute."""
    shown, width = "", 0
    for character in prompt:
        step = 0 if unicodedata.combining(character) else 2 if unicodedata.east_asian_width(character) in "WF" else 1
        if width + step > columns:
            break
        shown, width = shown + character, width + step
    return shown + "…"


def returned(crons, rows):
    """stopped_timers of a Return, each dialog row with the note entry it matched."""
    return [{"id": entry["id"], "once": not entry["recurring"], "schedule": entry["schedule"], "when": row[1],
             "words": row[2]} for entry, row in zip(crons, rows)]


def note(home, session, crons):
    """The chat's schedule note, written by hub's own Stop hook from a Stop input that lists these timers."""
    _send(home, "Stop", "Stop.json", session, session_crons=crons)


def session_for(number):
    return f"00000000-0000-4000-8000-0000000{number:05d}"


@pytest.fixture
def restart(home, monkeypatch):
    """restart.py, reading hub's state in this test's home."""
    monkeypatch.setenv("XDG_STATE_HOME", home.env["XDG_STATE_HOME"])
    home.install()
    home.step("apply")
    return load_restart()


# Scenario 1, the screens: every row is a timer HUB's note knows, so Return.

def test_the_exit_dialogs_of_the_tries_are_read_row_by_row_and_each_row_matches_hubs_note_so_return_is_pressed(
        home, restart):
    with given("HUB's note holds the first try's five timers, and a second chat's note the second try's eleven"):
        note(home, SESSIONS["HUB"], FIVE)
        note(home, session_for(11), ELEVEN)
    with when("the reader reads the first try's exit dialog, with its trailing spaces and blank rows"):
        found = restart.exit_dialog_items(screen_of(BASE))
    with then("it gives the five rows as kind, when and words, in screen order"):
        assert found == [("scheduled task", ONCE, "Long reminder for the garden sensor job: check th…"),
                         ("scheduled task", ONCE, "water the tomatoes"),
                         ("scheduled task", ONCE, "frost check"),
                         ("scheduled task", ONCE, "Medium reminder: look at the shed door hinge and …"),
                         ("scheduled task", "every 6 hours at :07", "reply with the single word tick")]
    with and_("each row matches one live entry of HUB's note, so the caller presses Return and names each timer"):
        assert scheduled_prompts.matches(SESSIONS["HUB"], found) == [
            (entry["id"], not entry["recurring"], entry["schedule"]) for entry in FIVE]
        assert restart.caller_exit_answer(screen_of(BASE), SESSIONS["HUB"], False) == (
            "enter", None, returned(FIVE, found))
    with when("the second try's screen comes, with 11 rows, an emoji, a precomposed accent and a wide character"):
        eleven = screen_of(ELEVEN_ROWS)
        found = restart.exit_dialog_items(eleven)
    with then("its header sits too high for the last 14 rows, so the screen reads as a dialog, and the three exit "
              "options above the footer still start the reader, which reads every row"):
        assert restart.screen_state(eleven) == "dialog"
        assert found == items_of(ELEVEN_ROWS) and len(found) == 11
    with and_("each of the 11 rows matches its entry, cut by screen columns, so Return is pressed"):
        assert [scheduled_prompts.shown_words(prompt) for prompt in ELEVEN_PROMPTS] == [row[2] for row in found]
        assert restart.caller_exit_answer(eleven, session_for(11), False) == ("enter", None, returned(ELEVEN, found))


# Scenario 2, the screens: a row hub can not match, or a dialog it can not read, means Esc and the reason.

def esc_cases():
    """(name, the screen's rows, HUB's note, the reason for Esc). Each screen is the base screen with one change."""
    long_row, water_row, frost_row, _medium_row, tick_row = items_of(BASE)
    roses = ("scheduled task", ONCE, "water the roses")
    shell = ("shell", "running", "watch the garden sensor job")
    cut_short = ("scheduled task", ONCE, "Long reminder for the garden sen…")
    neither = ("scheduled task", "at 20:30", "frost check")
    loop = ("scheduled task", "every 10 minutes", "/loop")
    combining = ("scheduled task", ONCE, terminal_cut(COMBINING))
    wide = ("scheduled task", ONCE, terminal_cut(WIDE_AT_49, 50))
    twin_long = cron("5eed0009", "50 20 25 12 *", LONG[:49] + " and the porch beds too")
    repeating_frost = [dict(entry, recurring=True) if entry["prompt"] == "frost check" else entry for entry in FIVE]
    once_tick = [dict(entry, recurring=False) if entry["recurring"] else entry for entry in FIVE]
    quoted = [*BASE[3:FOOTER + 1], *with_rows(7, item(*roses))[3:]]
    return [
        ("an unknown reminder", with_rows(7, item(*roses)), FIVE, meets(roses)),
        ("two live entries share the first 49 columns", BASE, [*FIVE, twin_long], meets(long_row)),
        ("one entry shown on two rows", with_rows(7, item(*frost_row)), FIVE,
         meets(long_row, frost_row, frost_row, *items_of(BASE)[3:])),
        ("a one-time row whose entry repeats", BASE, repeating_frost, meets(frost_row)),
        ("a repeating row whose entry is one-time", BASE, once_tick, meets(tick_row)),
        ("a when that is neither runs once in nor every", with_rows(8, item(*neither)), FIVE, meets(neither)),
        ("a /loop with no prompt", with_rows(10, item(*loop)),
         [*FIVE[:4], cron("5eed0005", "*/10 * * * *", "# /loop tick water the beds", recurring=True)], meets(loop)),
        ("a shell row", with_rows(7, item(*shell)), FIVE, meets(shell)),
        ("a row cut shorter than 49 columns", with_rows(6, item(*cut_short)), FIVE, meets(cut_short)),
        ("a combining accent in a form hub does not compute", with_rows(7, item(*combining)),
         [*FIVE, cron("5eed0006", "50 20 25 12 *", COMBINING)], meets(combining)),
        ("a wide character at column 49 in a form hub does not compute", with_rows(7, item(*wide)),
         [*FIVE, cron("5eed0007", "55 20 25 12 *", WIDE_AT_49)], meets(wide)),
        ("a quote of a known dialog above a live one with an unknown item", quoted, FIVE, meets(roses)),
        ("the cursor on row 2", with_rows(OPTIONS, "    1. Exit and stop tasks", "  ❯ 2. Move to background and exit",
                                          rows=with_rows(OPTIONS + 1, rows=BASE)), FIVE, EXIT_UNREAD),
        ("a row wrapped by a pane under 90 columns",
         with_rows(6, "  scheduled task · runs once in 7h · Long reminder for the garden", "  sensor job: check th…"),
         FIVE, EXIT_UNREAD),
        ("a more row", with_rows(11, "  … and 2 more", ""), FIVE, EXIT_UNREAD),
        ("the header off a short pane", BASE[6:], FIVE, EXIT_UNREAD),
    ]


def test_an_exit_dialog_hub_can_not_fully_match_gets_esc_with_the_reason_and_return_when_jobs_may_stop(home, restart):
    cases = esc_cases()
    with given("each case's note, written for its own chat through hub's Stop hook"):
        for number, (_name, _rows, crons, _why) in enumerate(cases):
            note(home, session_for(100 + number), crons)
    with then("the reason for a screen hub can not read is the plain one"):
        assert restart.EXIT_UNREAD == EXIT_UNREAD
    for number, (name, rows, _crons, why) in enumerate(cases):
        session, screen = session_for(100 + number), screen_of(rows)
        with then(f"{name}: the caller presses Esc and says why"):
            assert restart.caller_exit_answer(screen, session, False) == ("esc", why, []), name
        with and_(f"{name}: under ready --jobs-may-stop it presses Return and keeps what stopped"):
            stopped = EXIT_UNREAD if why == EXIT_UNREAD else [
                {"kind": kind, "when": when_words, "words": words}
                for kind, when_words, words in restart.exit_dialog_items(screen)]
            assert restart.caller_exit_answer(screen, session, True) == ("enter", None, stopped), name


# Scenario 3, the screens: a dialog that is not clearly the exit dialog gets no key at all.

def test_a_dialog_the_reader_can_not_read_without_the_exit_options_above_its_footer_gets_no_key(home, restart):
    other = ["  Do you want to plant the seeds?", "", "  ❯ 1. Yes", "    2. Yes, and plant them all", "    3. No", "",
             "  enter to confirm · esc to cancel"]
    cases = [("another dialog after /exit with the exit dialog's footer", other, (None, None, [])),
             ('"Background work is running" quoted above another dialog', [*BASE[3:11], "", *other],
              (None, OTHER_DIALOG, [])),
             ("an exit dialog drawn with no footer", with_rows(FOOTER), (None, OTHER_DIALOG, []))]
    with given("HUB's note holds the five timers"):
        note(home, SESSIONS["HUB"], FIVE)
    with then("another dialog with the exit dialog's footer reads as a dialog, the lower-case footer too"):
        assert restart.screen_state(screen_of(other)) == "dialog"
    for name, rows, answer in cases:
        with then(f"{name}: nothing is pressed, also under ready --jobs-may-stop"):
            assert restart.exit_dialog_items(screen_of(rows)) is None, name
            assert restart.caller_exit_answer(screen_of(rows), SESSIONS["HUB"], False) == answer, name
            assert restart.caller_exit_answer(screen_of(rows), SESSIONS["HUB"], True) == answer, name


# The resume after Return: which timers HUB hears about, from what the exit dialog showed and when it was saved.

def at(day, hour, minute):
    """The local time of a day of December 2026, in epoch seconds, as hub's schedule counts it."""
    return schedule.local_epoch(datetime.date(2026, 12, day), hour, minute, "")


def timer_named(entry, shown=None):
    """One timer as HUB's resume names it: its kind and schedule, its id, and the words the dialog showed."""
    kind = "a repeating timer" if entry["recurring"] else "a one-time timer"
    words = f"{kind} on the schedule `{entry['schedule']}`, id {entry['id']}"
    return words + (f', whose words start "{shown}"' if shown else "")


def test_a_one_time_timer_that_came_due_while_hub_was_down_is_named_apart_for_hub_to_decide(home, restart):
    dawn = cron("5eed0006", "0 7 * * *", "frost check at dawn")
    new_year = cron("5eed0007", "0 9 2 1 *", "order the seed catalogue")
    with given("HUB's note holds the try's five timers and two one-time ones the dialog does not list, one at dawn "
               "and one on 2 January, and Return was pressed on the try's exit dialog at 20:05 on 25 December"):
        note(home, SESSIONS["HUB"], [*FIVE, dawn, new_year])
        stopped = restart.caller_exit_answer(screen_of(BASE), SESSIONS["HUB"], False)[2]
        shown = {row["id"]: row["words"] for row in stopped}
        named = {entry["id"]: timer_named(entry, shown.get(entry["id"])) for entry in [*FIVE, dawn, new_year]}
    with when("HUB comes back at 20:25, after the first two reminders were due at 20:10 and 20:20"):
        resumed = restart.resume_timers(SESSIONS["HUB"], stopped, at(25, 20, 5), at(25, 20, 25))
    with then("those two are named apart, each in its own sentence that asks HUB to decide whether it still "
              "matters, and the rest are to be set again"):
        waiting = [named[identifier] for identifier in ("5eed0003", "5eed0004", "5eed0005", "5eed0006", "5eed0007")]
        assert resumed == " " + " ".join([
            fill(RESTART, "resume_timers.md", timers=", ".join(waiting[:-1]) + " and " + waiting[-1]),
            fill(RESTART, "resume_timer_passed.md", words=named["5eed0001"]),
            fill(RESTART, "resume_timer_passed.md", words=named["5eed0002"])]), resumed
    with when("HUB comes back only at 08:00 the next day"):
        late = restart.resume_timers(SESSIONS["HUB"], stopped, at(25, 20, 5), at(26, 8, 0))
    with then("every one-time timer of 25 December came due, the dawn one on its daily schedule too, and only the "
              "repeating one and the one due next year are to be set again"):
        assert late == " " + " ".join([
            fill(RESTART, "resume_timers.md", timers=named["5eed0005"] + " and " + named["5eed0007"]),
            *[fill(RESTART, "resume_timer_passed.md", words=named[identifier])
              for identifier in ("5eed0001", "5eed0002", "5eed0003", "5eed0004", "5eed0006")]]), late


def test_a_dialog_hub_could_not_read_still_names_each_timer_of_its_note_and_asks_hub_to_check_its_timers(
        home, restart):
    cursor_on_two = with_rows(OPTIONS, "    1. Exit and stop tasks", "  ❯ 2. Move to background and exit",
                              rows=with_rows(OPTIONS + 1, rows=BASE))
    with given("HUB's note holds the try's five timers, and HUB answered ready --jobs-may-stop"):
        note(home, SESSIONS["HUB"], FIVE)
    with when("/exit shows the exit dialog with the cursor on row 2, which the reader can not read"):
        key, why, stopped = restart.caller_exit_answer(screen_of(cursor_on_two), SESSIONS["HUB"], True)
    with then("Return is pressed, and what stopped is that the dialog could not be read"):
        assert (key, why, stopped) == ("enter", None, EXIT_UNREAD)
    with when("HUB comes back before any of its timers is due"):
        resumed = restart.resume_timers(SESSIONS["HUB"], stopped, at(25, 20, 5), at(25, 20, 6))
    with then("each timer of its note is named by its schedule and id, with no shown words, and a last sentence "
              "says the dialog could not be read and sends HUB to its own timer list"):
        named = [timer_named(entry) for entry in FIVE]
        assert resumed == " " + " ".join([
            fill(RESTART, "resume_timers.md", timers=", ".join(named[:-1]) + " and " + named[-1]),
            fill(RESTART, "resume_timers_unread.md")]), resumed
    with when("the same exit dialog is one hub can read"):
        readable = restart.resume_timers(SESSIONS["HUB"],
                                         restart.caller_exit_answer(screen_of(BASE), SESSIONS["HUB"], True)[2],
                                         at(25, 20, 5), at(25, 20, 6))
    with then("the resume carries no such sentence"):
        assert fill(RESTART, "resume_timers_unread.md") not in readable, readable


# Scenario 6: the note keeps a digest of the shown words, never the words.

def test_the_schedule_note_keeps_a_digest_of_the_shown_words_and_never_the_words(home, restart):
    over = "Read the water plan for each bed and write what changed. " * 20
    listed_over = over[:1000] + f"… [+{len(over) - 1000} chars]"
    fifty_one = FIFTY + "!"
    break_after = "frost check for the porch beds and the shed trays and then\nthe door"
    cases = [  # (id, prompt as listed, the words a dialog row shows, or None for no shape)
        ("6e000001", FIFTY, FIFTY),
        ("6e000002", fifty_one, fifty_one[:49] + "…"),
        ("6e000003", listed_over, over[:49] + "…"),
        ("6e000004", "water the\ntomatoes", None),
        ("6e000005", break_after, break_after[:49] + "…"),
        ("6e000006", "# /loop tick water the beds", None),
        ("6e000007", ELEVEN_PROMPTS[4], parsed(ELEVEN_ROWS[7])[2]),
        ("6e000008", ELEVEN_PROMPTS[5], parsed(ELEVEN_ROWS[8])[2]),
        ("6e000009", ELEVEN_PROMPTS[7], parsed(ELEVEN_ROWS[10])[2]),
        ("6e000010", WIDE_AT_49, WIDE_AT_49[:48] + "…"),
    ]
    session = session_for(600)
    path = scheduled_prompts.path_for(session)
    with given("a chat's reply ends with these timers listed, one over 1000 characters and cut by the list"):
        assert len(FIFTY) == 50 and len(over) > 1000
        note(home, session, [cron(identifier, "0 9 * * *", prompt) for identifier, prompt, _shown in cases]
             + [cron("6e000011", "0 9 * * *", COMBINING)])
        noted = scheduled_prompts.read(path)
    with then("each entry keeps the digest of its shown words as its shape, or None where the shown part has a line "
              "break or the prompt is a /loop round"):
        for identifier, prompt, shown in cases:
            assert scheduled_prompts.shown_words(prompt) == shown, identifier
            expected = None if shown is None else scheduled_prompts.digest(scheduled_prompts.encoded(shown))
            assert noted[identifier]["shape"] == expected, identifier
    with and_("a combining accent gets a shape by the same rule"):
        shown = scheduled_prompts.shown_words(COMBINING)
        assert shown is not None
        assert noted["6e000011"]["shape"] == scheduled_prompts.digest(scheduled_prompts.encoded(shown))
    with and_("no prompt's words are in the file, which only its owner can read"):
        with open(path, encoding="utf-8") as handle:
            kept = handle.read()
        for words in (FIFTY, over[:40], ELEVEN_PROMPTS[4][:30], "water the\\ntomatoes", "water the tomatoes"):
            assert words not in kept and json.dumps(words)[1:-1] not in kept, words
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    with then("a row with the shown words matches its entry, the cut and the over-long ones too"):
        for identifier, _prompt, shown in cases:
            if shown is not None:
                assert scheduled_prompts.matches(session, [("scheduled task", ONCE, shown)]) == [
                    (identifier, True, "0 9 * * *")], identifier
    with and_("a row whose entry has no shape never matches"):
        for words in ("water the", "# /loop tick water the beds"):
            assert scheduled_prompts.matches(session, [("scheduled task", ONCE, words)]) is None, words
    with when("an entry from before the note kept shapes is in the file"):
        old = dict(scheduled_prompts.fingerprint("porch light timer"), once=True, arrived=None, left=None,
                   schedule="0 9 * * *")
        write_json(path, {**read_json(path), "01d00001": old})
    with then("read keeps it, and it never matches a row"):
        assert "01d00001" in scheduled_prompts.read(path)
        assert scheduled_prompts.matches(session, [("scheduled task", ONCE, "porch light timer")]) is None
    with when("a chat that is private now ends a turn with a timer listed"):
        private = session_for(601)
        write_private_record(home, private, os.getpid())
        note(home, private, [cron("6e000012", "0 9 * * *", "water the tomatoes")])
    with then("hub keeps no schedule note for it"):
        assert not os.path.exists(scheduled_prompts.path_for(private))
        assert os.path.exists(path)


# The flows: HUB in tmux, its check run as the mod runs it, and the fake Claude Code.

def exit_dialog_on(scene, rows):
    """HUB's pane as wide as the try's screen, and /exit in HUB shows these rows as its exit dialog."""
    server, pane, _tty = scene.panes["HUB"]
    scene.tmux(server, "resize-window", "-t", pane, "-x", "160", "-y", "50")
    wait_for(lambda: scene.tmux(server, "display-message", "-p", "-t", pane,
                                "#{pane_width}x#{pane_height}") == "160x50", "HUB's terminal to be 160x50")
    scene.set("HUB", screen_of(rows), ".exit-dialog")


def claude_lands(scene):
    """Claude Code 2.1.1 lands, with hub 1.4.0, the version HUB runs, installed beside it, since the check finds
    no item without an installed hub copy."""
    scene.install("1.4.0")
    land_claude(scene, "2.1.1")


def asked_to_restart(scene, minute=545):
    """Claude Code 2.1.1 lands after HUB's last prompt, and HUB's check runs."""
    scene.prompt("HUB")
    claude_lands(scene)
    return json.loads(scene.check(minute).stdout)


def run_waits_on_busy(scene, name):
    """Whether the check's run has made its plan and waits on the chat's turn, as its log says."""
    def words(path):
        with open(path) as handle:
            return handle.read()
    logs = [os.path.join(folder, "restart.log") for folder in scene.due_folders()]
    return any(f"{name}: not now, busy" in words(path) for path in logs if os.path.exists(path))


def run_words(scene, minute):
    """The check at this minute, and the words of the restart run it starts, read while the run goes."""
    scene.check(minute, wait=False)
    seen = []
    wait_for(lambda: seen.extend(scene.reload_runs("run")) or seen, "the check's restart run to start")
    scene.settle()
    words = shlex.split(seen[0].split(None, 1)[1])
    return words[next(index for index, word in enumerate(words) if word.endswith("restart.py")) + 1:]


def only_value(words):
    for index, word in enumerate(words):
        if word.startswith("--only="):
            return word.split("=", 1)[1]
        if word == "--only":
            return words[index + 1]
    return None


def resume_prompt(scene):
    resumed = [line for line in scene.events() if line["event"] == "resume" and line.get("session") == SESSIONS["HUB"]]
    return (resumed[-1].get("prompt") or "") if resumed else ""


def events_of(scene, kind):
    return [line for line in scene.events() if line["event"] == kind and line.get("session") == SESSIONS["HUB"]]


def test_hub_restarts_itself_after_a_newer_claude_code_and_gets_its_timers_back(scene):
    sixth = cron("5eed0006", "0 7 * * *", "frost check at dawn")
    with given("HUB's note holds the try's five timers and a sixth one the exit dialog does not list, and /exit "
               "in HUB shows the try's exit dialog"):
        note(scene.home, SESSIONS["HUB"], [*FIVE, sixth])
        exit_dialog_on(scene, BASE)
    with when("Claude Code 2.1.1 lands after HUB's last prompt, and HUB's check runs while HUB is not busy"):
        scene.prompt("HUB")
        claude_lands(scene)
        clock_at(scene.home, 545)
        first = json.loads(scene.home.step_from_mod("check", "--session", SESSIONS["HUB"], "--json").stdout)
        scene.settle()
    with then("the check leaves restart <HUB> as a line with no wake, and starts nothing"):
        assert f"restart {SESSIONS['HUB']}" in due_records(scene), sorted(due_records(scene))
        assert first["prompt"] is None, first
        assert read_json(os.path.join(scene.home.state, "coordinator_periodic.json")).get("wakes", []) == []
        assert scene.due_folders() == [] and touched(scene, "HUB") == []
    with when("HUB answers ready, and the check runs"):
        write_answer(scene.home, SESSIONS["HUB"], "ready")
        words = run_words(scene, 550)
    with then("the check started run --due for HUB alone with HUB as the caller, and without --leave-caller"):
        assert words[0] == "run" and "--due" in words and "--leave-caller" not in words, words
        assert only_value(words) == "HUB" and words[words.index("--caller") + 1] == SESSIONS["HUB"], words
    with and_("/exit showed the five timers, each known to HUB's note, so Return was pressed and HUB came back"):
        assert touched(scene, "HUB") == ["stop", "resume"]
        assert events_of(scene, "exit-cancelled") == []
        assert "/exit\r\r" in scene.keys_into("HUB"), scene.keys_into("HUB")
        assert os.path.exists(os.path.join(scene.due_folders()[-1], "HUB-exit-dialog.txt"))
    with and_("HUB's resume prompt names each timer by its id, schedule and shown words, the sixth one too"):
        prompt = resume_prompt(scene)
        assert prompt.startswith("From hub-restart, not typed by the user: the restart run is done"), prompt
        for entry, (_kind, _when, shown) in zip(FIVE, items_of(BASE)):
            assert entry["id"] in prompt and entry["schedule"] in prompt and shown in prompt, (entry, prompt)
        assert sixth["id"] in prompt and sixth["schedule"] in prompt, prompt
    with when("hub's check reads a chat on hub 1.4.0 with no start in its row or its record, whose last restart "
              "is the one HUB's record has now"):
        changed = os.stat(os.path.join(scene.home.root, "replay-bin", "claude")).st_ctime
        restarted = scene.record_file("HUB")["restart"]
        found = no_start_items(changed, restarted)
    with then("hub restarted it after Claude Code changed, so it gets no restart item"):
        assert restarted["outcome"] == "RESTARTED" and restarted["at"] >= changed, (restarted, changed)
        assert f"restart {SESSIONS['GARDEN']}" not in found, found
    with and_("held by its last run, or restarted before Claude Code changed, it still gets one"):
        assert f"restart {SESSIONS['GARDEN']}" in no_start_items(changed, {**restarted, "outcome": "HELD"})
        assert f"restart {SESSIONS['GARDEN']}" in no_start_items(changed, {**restarted, "at": changed - 1})


def no_start_items(changed, last_restart):
    """The keys of the restart check's items for a GARDEN row with no startedAt, whose record has no start, runs
    hub 1.4.0 as installed, and holds this last restart."""
    claude = {"tasks": [], "now": changed + 60, "startable": frozenset(), "changed": changed}
    row = {"sessionId": SESSIONS["GARDEN"], "name": "GARDEN", "pid": 4242, "kind": "interactive", "status": "idle"}
    record = {"hub_version": "1.4.0", "restart": last_restart}
    found = due_restart().cases([row], {SESSIONS["GARDEN"]: record}, "1.4.0", "HUB", frozenset({SESSIONS["HUB"]}),
                                changed, claude, claude)
    return [item["key"] for item in found.values()]


def test_an_exit_dialog_with_an_unknown_reminder_presses_esc_holds_hub_and_says_why(scene):
    why = meets(items_of(BASE)[1])
    with given("HUB's note lacks the try's water reminder, and /exit in HUB shows the try's exit dialog"):
        note(scene.home, SESSIONS["HUB"], [entry for entry in FIVE if entry["prompt"] != "water the tomatoes"])
        exit_dialog_on(scene, BASE)
    with when("Claude Code 2.1.1 lands, HUB answers ready, and the check runs twice"):
        asked_to_restart(scene)
        write_answer(scene.home, SESSIONS["HUB"], "ready")
        scene.check(550)
    with then("Esc closed the exit dialog, and HUB still runs, held, with the reason in its record"):
        assert len(events_of(scene, "exit-cancelled")) == 1
        assert [event for event in touched(scene, "HUB") if event != "sent"] == []
        held = scene.record_file("HUB")["restart"]
        assert (held["outcome"], held["why"], held["until_prompt"]) == ("HELD", why, False), held
        assert held.get("at"), held
    with and_("the run folder keeps report.md and the exit dialog's screen, and the notice points at the report"):
        folder = scene.due_folders()[-1]
        report = os.path.join(folder, "report.md")
        assert os.path.exists(report) and os.path.exists(os.path.join(folder, "HUB-exit-dialog.txt"))
        assert [text for text in scene.notices("HUB") if why in text and report in text and "is HELD" in text]
    with and_("the held line was typed into HUB's empty box and sent"):
        assert [line["text"] for line in scene.events() if line["event"] == "sent" and line.get("name") == "HUB"] \
            == [fill(RESTART, "held_line.md")]
    with when("the check runs again"):
        scene.check(555)
    with then("the next ask carries the held reason"):
        held_tail = fill(RESTART, "restart_held.md", time="\0", why=why).split("\0", 1)[1]
        assert [text for text in scene.notices("HUB") if held_tail in text], scene.notices("HUB")
    with when("HUB answers ready --jobs-may-stop, and the check runs"):
        write_answer(scene.home, SESSIONS["HUB"], "ready", "--jobs-may-stop")
        scene.check(560)
    with then("Return was pressed this time, and HUB came back"):
        assert touched(scene, "HUB")[-2:] == ["stop", "resume"]
        assert len(events_of(scene, "exit-cancelled")) == 1


def test_hub_asked_while_the_user_types_waits_for_its_hold_and_its_empty_box(scene):
    with given("Claude Code 2.1.1 lands after HUB's last prompt"):
        scene.prompt("HUB")
        claude_lands(scene)
    with when("HUB's check runs while the user types in HUB's box"):
        clock_at(scene.home, 545)
        scene.home.step_from_mod("check", "--session", SESSIONS["HUB"], "--json", "--busy", "--typed")
        scene.settle()
    with then("the ask is left and no run starts"):
        assert f"restart {SESSIONS['HUB']}" in due_records(scene)
        assert scene.due_folders() == [] and touched(scene, "HUB") == []
    with when("HUB answers hold --until, the hold passes, the user sends a prompt and HUB's turn ends"):
        until = time.strftime("%H:%M", time.localtime(time.time() + 3600))
        scene.restart_script("hold", "the user is typing", "--until", until, "--session", SESSIONS["HUB"])
        # the hold's time passes after the ask went out and before now, as a real --until time does
        asked_at = due_records(scene)[f"restart {SESSIONS['HUB']}"]["handed_at"]
        passed = asked_at + (time.time() - asked_at) / 2
        write_json(scene.answer_file("HUB"), {**read_json(scene.answer_file("HUB")), "until": passed})
        record = os.path.join(scene.home.state, "sessions", SESSIONS["HUB"] + ".json")
        write_json(record, {**read_json(record), "held_until": passed})
        scene.prompt("HUB")
        scene.take_turn("HUB")
        scene.check(550)
    with then("the ask comes again"):
        assert restart_asks(scene, "HUB"), scene.notices("HUB")
    with when("HUB answers ready, and the check runs while the user types again"):
        write_answer(scene.home, SESSIONS["HUB"], "ready")
        clock_at(scene.home, 555)
        scene.home.step_from_mod("check", "--session", SESSIONS["HUB"], "--json", "--busy", "--typed")
        scene.settle()
    with then("HUB's start waits and no run starts"):
        assert due_records(scene)[f"restart {SESSIONS['HUB']}"]["values"].get("wait") is True
        assert scene.due_folders() == [] and touched(scene, "HUB") == []
    with when("the box is empty, and the check runs"):
        scene.check(560)
    with then("the run starts and HUB comes back"):
        assert touched(scene, "HUB") == ["stop", "resume"]


@pytest.mark.parametrize("comes", ["hold", "prompt"])
def test_a_hold_or_a_user_prompt_during_hubs_run_ends_the_run_with_hub_held_and_a_hold_survives_it(scene, comes):
    with given("HUB is in a long turn, and Claude Code 2.1.1 landed after its last prompt"):
        scene.set("HUB", "busy")
        wait_for(lambda: scene.row("HUB")["status"] == "busy", "HUB to be busy")
        asked_to_restart(scene)
    with when(f"HUB answers ready, the check starts HUB's run, HUB's turn ends while the run waits on it, and a "
              f"{comes} comes in the 10 s HUB must stay safe after that turn end"):
        scene.home.env["HUB_RESTART_SETTLE"] = "10"
        write_answer(scene.home, SESSIONS["HUB"], "ready")
        scene.check(550, wait=False)
        wait_for(lambda: run_waits_on_busy(scene, "HUB"), "the check's restart run to plan and wait on HUB's turn")
        since = time.time()
        scene.set("HUB", "idle")
        wait_for(lambda: [line for line in scene.events(since) if line["event"] == "turn-end"
                          and line.get("session") == SESSIONS["HUB"]], "HUB's turn to end")
        if comes == "hold":
            scene.restart_script("hold", "sowing the beds first", "--session", SESSIONS["HUB"])
        else:
            scene.prompt("HUB")
        scene.settle()
    with then("HUB is not stopped, only the held line goes into its empty box, and its record says HELD"):
        assert touched(scene, "HUB") == ["sent"]
        assert [line["text"] for line in scene.events() if line["event"] == "sent" and line.get("name") == "HUB"] \
            == [fill(RESTART, "held_line.md")]
        assert scene.record_file("HUB")["restart"]["outcome"] == "HELD", scene.record_file("HUB")
    if comes == "hold":
        with and_("the hold given during the run is still there after the run's end"):
            assert read_json(scene.answer_file("HUB"))["answer"] == "hold"


def test_a_refusal_still_stands_for_hub_and_only_a_prompt_the_user_typed_frees_it(scene):
    script = os.path.join(scene.home.plugin, "parts", "restart", "restart.py")
    with given("auto mode refused HUB's ready"):
        refuse(scene.home, "HUB", ready_command(scene.home))
    with when("Claude Code 2.1.1 lands, and HUB's check runs"):
        claude_lands(scene)
        scene.check(545)
    with then("HUB gets the by-hand line for a refusal once, as a topic chat does, and is not touched"):
        lines = scene.by_hand("HUB")
        assert len(lines) == 1 and CASE.REFUSED[0] in lines[0], lines
        assert touched(scene, "HUB") == []
    with when("the user types in HUB, HUB answers ready, auto mode refuses HUB's restart run, and the check runs"):
        scene.prompt("HUB")
        # restart.py ready itself, since it also takes back the refusal of the ready before it
        scene.answer("HUB", "ready")
        refuse(scene.home, "HUB", f"python3 -I {script} run --due --only=HUB --caller {SESSIONS['HUB']}")
        scene.check(550)
    with then("HUB's record keeps the refusal, and restart <HUB> waits for the user's next prompt"):
        assert scene.record_file("HUB").get("refused_call_at"), scene.record_file("HUB")
        assert due_records(scene)[f"restart {SESSIONS['HUB']}"]["values"].get("wait") is True
        assert touched(scene, "HUB") == []
    with when("a topic chat's message reaches HUB, and the check runs"):
        scene.prompt("HUB", '<cross-session-message from="GARDEN">The frost check is done.</cross-session-message>')
        scene.check(555)
    with then("the wait still holds"):
        assert touched(scene, "HUB") == []
    with when("the user types in HUB, and the check runs"):
        scene.prompt("HUB")
        scene.answer("HUB", "ready")
        scene.check(560)
    with then("HUB restarts"):
        assert touched(scene, "HUB") == ["stop", "resume"]


def test_a_chat_sharing_hubs_name_gives_hub_the_by_hand_line_and_never_a_start(scene, monkeypatch):
    monkeypatch.setitem(SESSIONS, "HUB twin", "00000000-0000-4000-8000-0000000000c9")
    monkeypatch.setitem(NAMES, "HUB twin", "HUB")
    with given("a second chat named HUB runs in tmux, and HUB answered ready"):
        scene.start("HUB twin")
        write_answer(scene.home, SESSIONS["HUB"], "ready")
    with when("Claude Code 2.1.1 lands, and HUB's check runs twice"):
        asked_to_restart(scene)
        scene.check(550)
    with then("HUB gets one by-hand line that says the name is shared, and no run starts"):
        lines = scene.by_hand("HUB")
        assert len(lines) == 1 and CASE.SHARED_NAME[0] in lines[0], lines
        assert scene.due_folders() == [] and touched(scene, "HUB") == []


class PlainHubScene(Scene):
    """Scene, with HUB in a plain terminal, a window that is neither an iTerm tab nor a tmux pane hub looks in."""

    def start(self, key, where="tmux", cwd=None, launcher=""):
        return super().start(key, "plain" if key == "HUB" else where, cwd, launcher)


@pytest.fixture
def plain_hub(home, tmp_path, monkeypatch):
    for key, session in NEW_SESSIONS.items():
        monkeypatch.setitem(SESSIONS, key, session)
    made = PlainHubScene(home, tmp_path)
    yield made
    made.close()


def test_hub_in_a_plain_terminal_gets_one_by_hand_line_and_is_not_asked_or_run_again(plain_hub):
    scene = plain_hub

    def everything_hub_got():
        return [*scene.taken.get("HUB", []), *scene.notices("HUB")]

    def asks():
        return [text for text in everything_hub_got() if text.startswith("From hub's check of new versions")]

    def held():
        return [text for text in everything_hub_got() if "is HELD" in text]
    with given("HUB runs in a plain terminal, and Claude Code 2.1.1 lands after HUB's last prompt"):
        first = asked_to_restart(scene)
    with then("the check asks HUB to restart, as a line with no wake"):
        assert first["prompt"] is None, first
        assert len(asks()) == 1, everything_hub_got()
    with when("HUB answers ready, and the check runs"):
        write_answer(scene.home, SESSIONS["HUB"], "ready")
        scene.check(550)
        runs_after_ready = len(scene.due_folders())
    with then("the run leaves HUB untouched, since hub can not type into its terminal, and records a restart by hand"):
        assert touched(scene, "HUB") == []
        last = scene.record_file("HUB")["restart"]
        assert (last["outcome"], last["why"]) == ("BY_HAND", PLAIN), last
    with when("the check runs again"):
        scene.check(555)
    with then("HUB gets one by-hand line that names its terminal and says to restart by hand"):
        lines = scene.by_hand("HUB")
        assert len(lines) == 1, lines
        assert PLAIN in lines[0] and CASE.RESTART_BY_HAND in lines[0], lines
    with when("HUB takes a turn, answers ready once more, and the check runs twice"):
        scene.prompt("HUB")
        scene.take_turn("HUB")
        write_answer(scene.home, SESSIONS["HUB"], "ready")
        scene.check(560)
        scene.prompt("HUB")
        scene.take_turn("HUB")
        scene.check(565)
    with then("no second run starts, no second ask or by-hand line comes, and no held notice ever came"):
        assert len(scene.due_folders()) == runs_after_ready, scene.due_folders()
        assert len(asks()) == 1, asks()
        assert len(scene.by_hand("HUB")) == 1, scene.by_hand("HUB")
        assert held() == [], held()
        assert touched(scene, "HUB") == []


def test_hub_in_a_plain_terminal_on_a_mac_that_refuses_the_look_in_iterm_gets_the_by_hand_line_and_no_held_notice(
        plain_hub):
    scene = plain_hub
    with given("HUB runs in a plain terminal, and macOS refuses hub's look for iTerm tabs, as when Automation is off "
               "for iTerm or iTerm is not installed"):
        with open(os.path.join(scene.tools, "osascript-error.txt"), "w") as handle:
            handle.write("execution error: Not authorized to send Apple events to iTerm2. (-1743)")
    with when("Claude Code 2.1.1 lands after HUB's last prompt, HUB answers ready, and the check runs twice"):
        asked_to_restart(scene)
        write_answer(scene.home, SESSIONS["HUB"], "ready")
        scene.check(550)
        scene.check(555)
    with then("the refusal counts as an answer, so HUB is left to a restart by hand and not held to be looked for "
              "again"):
        last = scene.record_file("HUB")["restart"]
        assert (last["outcome"], last["why"]) == ("BY_HAND", PLAIN), last
        assert touched(scene, "HUB") == []
    with and_("HUB gets one by-hand line and no held notice"):
        assert len(scene.by_hand("HUB")) == 1, scene.by_hand("HUB")
        got = [*scene.taken.get("HUB", []), *scene.notices("HUB")]
        assert [text for text in got if "is HELD" in text] == [], got


def test_a_failed_look_for_an_iterm_tab_in_a_checks_run_holds_the_chat_and_the_next_round_restarts_it(scene):
    error = os.path.join(scene.tools, "osascript-error.txt")
    with given("DOCS runs in an iTerm tab, had a prompt, and answered ready, and Claude Code 2.1.1 lands"):
        scene.start("DOCS", "iterm")
        scene.prompt("DOCS")
        claude_lands(scene)
        write_answer(scene.home, SESSIONS["DOCS"], "ready")
    with when("osascript fails while hub looks for the iTerm tabs, and HUB's check runs"):
        with open(error, "w") as handle:
            handle.write("execution error: iTerm2 got an error: AppleEvent timed out. (-1712)")
        scene.check(545)
    with then("the check's run held DOCS for a look that got no answer, not for a restart by hand"):
        last = scene.record_file("DOCS")["restart"]
        assert last["outcome"] == "HELD" and "iTerm tab" in last["why"] and last["why"] != PLAIN, last
        assert touched(scene, "DOCS") == []
    with when("osascript answers again, DOCS answers ready once more, and the check runs"):
        os.remove(error)
        write_answer(scene.home, SESSIONS["DOCS"], "ready")
        scene.check(550)
    with then("DOCS got no by-hand line, and this round restarted it"):
        assert scene.by_hand("DOCS") == [], scene.by_hand("DOCS")
        assert touched(scene, "DOCS") == ["stop", "resume"]
        assert scene.record_file("DOCS")["restart"]["outcome"] == "RESTARTED"


def test_a_hold_given_after_a_checks_run_began_its_plan_is_still_there_after_the_run(scene):
    with given("GARDEN runs in tmux, an idle chat is never stopped without an answer, and GARDEN's hold carries a "
               "time a minute ahead, so the plan does not count it, as for a hold given after the plan read the "
               "answers"):
        scene.home.step("set", "restart.idle_without_answer", "never")
        scene.start("GARDEN")
        write_answer(scene.home, SESSIONS["GARDEN"], "hold", "sowing the beds first")
        hold = read_json(scene.answer_file("GARDEN"))
        write_json(scene.answer_file("GARDEN"), {**hold, "time": time.time() + 60})
    with when("a check's run for GARDEN runs"):
        ran = scene.restart_script("run", "--due", "--only=GARDEN", "--caller", SESSIONS["HUB"])
        scene.settle()
    with then("GARDEN was not touched, and its hold is still there for the next run"):
        assert ran.returncode == 0, (ran.stdout, ran.stderr)
        assert touched(scene, "GARDEN") == []
        assert read_json(scene.answer_file("GARDEN"))["answer"] == "hold"


def test_a_hold_that_lands_after_a_plan_began_while_it_looked_up_the_jobs_is_still_there_for_the_run(restart, home,
                                                                                                    monkeypatch):
    began = []

    def slow_lookup_with_a_plan_beginning_in_its_middle(_session):
        time.sleep(0.01)
        began.append(time.time())
        time.sleep(0.01)
        return []
    with given("HUB answers hold, and a check's run begins its plan while the hold looks up HUB's jobs"):
        monkeypatch.setattr(restart, "running_jobs", slow_lookup_with_a_plan_beginning_in_its_middle)
        restart.answer(argparse.Namespace(verb="hold", why=["sowing the beds first"], session=SESSIONS["HUB"],
                                          until=None))
    with when("the run uses up the answers its plan read, and keeps those given after the plan began"):
        restart.clear_answers(None, began[0])
    with then("the hold is still there for the run"):
        path = os.path.join(home.state, "restart", "answers", SESSIONS["HUB"] + ".json")
        assert os.path.exists(path) and read_json(path)["answer"] == "hold"


def test_a_crash_while_hub_is_being_restarted_and_still_runs_records_hub_held_with_the_error(restart, tmp_path,
                                                                                          monkeypatch):
    run = restart.Run(argparse.Namespace(upgrade=False, shutdown=False, due=True), str(tmp_path), {})
    row = {"name": "HUB", "session": SESSIONS["HUB"], "pid": os.getpid(), "caller": True, "why": None}

    def crash(_row, _note):
        raise RuntimeError("the screen could not be read")
    with given("a check's run stops HUB last, and a step crashes before HUB has exited"):
        monkeypatch.setattr(run, "caller_steps", crash)
    with when("the run stops HUB"):
        with pytest.raises(RuntimeError):
            run.stop_caller(row, "")
    with then("HUB's row is held with the error's type, so its outcome is HELD and not RESTARTED"):
        assert "RuntimeError" in row["held"], row
        assert restart.outcome_of(row, due=True)["outcome"] == "HELD", row
    with and_("the report says HUB was held, not that it restarted"):
        assert run.results["HUB"] == f"HELD, not restarted: {row['held']}", run.results


def test_a_crash_after_hub_got_its_exit_records_no_hold_for_hub(restart, tmp_path, monkeypatch):
    run = restart.Run(argparse.Namespace(upgrade=False, shutdown=False, due=True), str(tmp_path), {})
    row = {"name": "HUB", "session": SESSIONS["HUB"], "pid": os.getpid(), "caller": True, "why": None}

    def exit_then_crash(caller_row, _note):
        run.stopped[caller_row["session"]] = caller_row  # as stop_now marks it before /exit is typed
        caller_row["sent"] = True  # as type_command marks it when it presses Return on /exit
        raise RuntimeError("the screen could not be read")
    with given("a check's run stops HUB last, HUB got /exit, and a step crashes before HUB's process has ended"):
        monkeypatch.setattr(run, "caller_steps", exit_then_crash)
    with when("the run stops HUB"):
        with pytest.raises(RuntimeError):
            run.stop_caller(row, "")
    with then("HUB's row is not held, since HUB is on its way down and no later run would bring a held HUB back"):
        assert row["held"] is None, row
        assert restart.outcome_of(row, due=True)["outcome"] != "HELD", row
        assert not run.results.get("HUB", "").startswith("HELD"), run.results


def test_a_crash_after_hub_is_marked_stopped_but_before_its_exit_is_sent_holds_hub(restart, tmp_path, monkeypatch):
    run = restart.Run(argparse.Namespace(upgrade=False, shutdown=False, due=True), str(tmp_path), {})
    row = {"name": "HUB", "session": SESSIONS["HUB"], "pid": os.getpid(), "caller": True, "why": None}

    def mark_then_crash(caller_row, _note):
        run.stopped[caller_row["session"]] = caller_row  # as stop_now marks it before /exit is typed
        raise OSError("the journal could not be written")
    with given("a check's run stops HUB last, and a step crashes after HUB is marked stopped but before /exit "
               "is sent"):
        monkeypatch.setattr(run, "caller_steps", mark_then_crash)
    with when("the run stops HUB"):
        with pytest.raises(OSError):
            run.stop_caller(row, "")
    with then("HUB's row is held with the error's type, since HUB never got /exit and keeps running"):
        assert "OSError" in (row["held"] or ""), row
        assert restart.outcome_of(row, due=True)["outcome"] == "HELD", row
    with and_("the report says HUB was held, not that it restarted"):
        assert run.results["HUB"] == f"HELD, not restarted: {row['held']}", run.results

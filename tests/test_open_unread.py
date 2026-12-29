"""The date watch opens unread chats, groups too, and marks each one unread again where the app can.

LOBBY is the coordinator chat and PORCH the small chat that runs the watch. robin writes in Star Pilot, an app that
can mark a chat unread again, and sam in Moon Rover, which cannot. alex sends a message that needs the owner soon.
The schedule, mail, the state, the alarm store and the switches are real. Only the hook input, the chat listing, the
test clock and the watch's records are stand-ins.
"""
import json
import os
import sys
import types

from conftest import PLUGIN
from steps import and_, given, then, when
from test_date_watch import a_date_watch, a_dated_record, format_for, newest_note, state_text, watch_alarms
from test_reply_watch import done, read, record, row, started, user_notes
from test_schedule import alarms, as_chat, chats, its_run
from test_sweep_texts import CARRIED_RULES

assert chats  # the fixture, used by name

STAR_PILOT = {"place": "star-pilot", "folder": "chats", "label": "Star Pilot"}
MOON_ROVER = {"place": "moon-rover", "folder": "chats", "label": "Moon Rover"}
ROBIN = {"who": "robin", "marked_unread": True, "voice_unheard": False}
SAM = {"who": "sam", "marked_unread": False, "voice_unheard": True}
STILL_READ = ("In Moon Rover, these chats were opened and now show as read, because the app could not mark them "
              "unread again: sam.")
UNHEARD = "In Moon Rover, \"sam\" sent a voice message that the watch did not play, so it still shows as unheard."
OPEN_WORDS = "groups too, even though the other person may then see that it was read"
CLOSED_WORDS = "Read an unread group chat from its preview only"
SKILL = os.path.join(PLUGIN, "parts", "sweep", "skill", "SKILL.md")
AGENT = os.path.join(PLUGIN, "parts", "sweeper", "agent.md")
URGENT_WHY = "asks for the shed key before noon"


# the records

def opened(folder, seen, threads):
    """A folder read and proven, with the unread chats the watch opened in it."""
    return dict(read(folder, seen, empty=False), opened_threads=list(threads))


def both_apps(robin=ROBIN, sam=SAM):
    return [opened(STAR_PILOT, 1, [robin]), opened(MOON_ROVER, 1, [sam])]


# the steps

def a_watch_with_one_good_run(home, chats):
    lobby, porch, _ = started(home, chats)
    watch = a_date_watch(home, lobby)
    run = its_run(home, lobby, porch, watch, result=None)
    sent = record(home, porch, a_dated_record(run["fire"], [read(STAR_PILOT, 0), read(MOON_ROVER, 0)]))
    assert sent.returncode == 0, sent.stderr
    done(home, porch, run["fire"])
    return lobby, porch, watch


def sent_run(home, lobby, porch, watch, folders, rows=()):
    """One run of the watch that sends this record, and its done step. Returns the record step's result."""
    run = its_run(home, lobby, porch, watch, result=None)
    sent = record(home, porch, a_dated_record(run["fire"], folders, rows=rows))
    done(home, porch, run["fire"])
    return sent


def missing(printed, name):
    return [rule for rule in CARRIED_RULES[name] if rule not in printed]


def read_file(path):
    with open(path) as handle:
        return handle.read()


def built_copy(home, path, part_id):
    """A shipped file as hub's own build makes it with this home's flags. Neither the sweep skill nor the sweeper
    agent is installed yet, so the scenario builds the copy the way hub builds every skill and agent file."""
    sys.path.insert(0, os.path.join(PLUGIN, "lib"))
    from hub import build
    built, _changed = build.build(read_file(path), types.SimpleNamespace(id=part_id), home.show("--all")["flags"],
                                  path)
    return built


def built_agent(home):
    return built_copy(home, AGENT, "sweeper")


def built_skill(home):
    return built_copy(home, SKILL, "sweep")


# scenarios

def test_an_unread_star_pilot_chat_is_opened_and_marked_unread_again_a_moon_rover_chat_that_cannot_be_marked_is_named_once_a_voice_message_stays_unheard_and_odd_fields_are_refused(  # noqa: E501
        home, chats):
    with given("a date watch for PORCH whose first run read Star Pilot and Moon Rover with nothing unread"):
        lobby, porch, watch = a_watch_with_one_good_run(home, chats)
        first_notes = len(user_notes(home))
    with when("PORCH asks for the format, with sweep.open_unread at its default"):
        printed = format_for(home, porch)
    with then("it prints the open rules, with the line that replaces the stored leave unread line, and the "
              "opened chats' fields"):
        assert missing(printed, "unread_open.md") == [] and missing(printed, "format_opened.md") == []
        assert "They replace any older line in this job's work that says to leave unread threads unread." in printed
    with and_("not the preview only rules"):
        assert CLOSED_WORDS not in printed
        assert "Open an unread one-to-one thread only where" not in printed
    with when("the run opens robin's chat in Star Pilot and marks it unread again, and opens sam's chat in Moon "
              "Rover, which cannot be marked, and does not play sam's voice message"):
        sent = sent_run(home, lobby, porch, watch, both_apps())
    with then("the record is kept, and one note names sam under Moon Rover as read and with an unheard voice "
              "message"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == first_notes + 1
        body = newest_note(home)["body"]
        assert STILL_READ in body.splitlines(), body
        assert UNHEARD in body.splitlines(), body
    with and_("it does not name robin, whose chat looks to the owner as before"):
        assert "robin" not in body
    with and_("the state holds neither name"):
        assert "sam" not in state_text(home) and "robin" not in state_text(home)
    with when("the next run sends the same chats again"):
        sent = sent_run(home, lobby, porch, watch, both_apps())
    with then("no new note goes out"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == first_notes + 1
    with when("a run says marked_unread is \"yes\", and another names 201 opened chats in one folder"):
        not_bool = sent_run(home, lobby, porch, watch, both_apps(robin=dict(ROBIN, marked_unread="yes")))
        many = [dict(ROBIN, who=f"robin {number}") for number in range(201)]
        too_many = sent_run(home, lobby, porch, watch, [opened(STAR_PILOT, 1, many), opened(MOON_ROVER, 1, [SAM])])
    with then("hub keeps neither, and says which field is wrong"):
        assert not_bool.returncode == 1
        assert "marked_unread of thread 1 of opened_threads of folder 1 is not true or false" in not_bool.stderr
        assert too_many.returncode == 1
        assert "opened_threads of folder 1 is not a list of 0 to 200 entries" in too_many.stderr
        assert len(user_notes(home)) == first_notes + 1
        assert home.errors() == ""


def test_switched_off_from_the_coordinator_chat_the_watch_and_the_on_demand_sweep_are_back_to_previews_only(
        home, chats):
    with given("a date watch for PORCH with one good run, and the open rules in the built sweep skill and agent"):
        lobby, porch, watch = a_watch_with_one_good_run(home, chats)
        assert OPEN_WORDS in built_skill(home) and OPEN_WORDS in built_agent(home)
    with when("LOBBY switches sweep.open_unread off"):
        switched = as_chat(home, lobby, "off", "sweep.open_unread")
    with then("the format prints the preview only rules and not the open ones"):
        assert switched.returncode == 0, switched.stderr
        printed = format_for(home, porch)
        assert missing(printed, "unread_closed.md") == []
        assert OPEN_WORDS not in printed and "`opened_threads`" not in printed
    with and_("the built sweep skill and sweeper agent drop the open section and keep today's sentences"):
        skill, agent = built_skill(home), built_agent(home)
        assert OPEN_WORDS not in skill and OPEN_WORDS not in agent
        assert "An unread group chat is read from its preview only." in skill
        assert "Read an unread group chat from its preview only" in agent
    with when("a run still sends opened chats"):
        first_notes = len(user_notes(home))
        sent = sent_run(home, lobby, porch, watch, both_apps())
    with then("the record is kept, and sam is still named"):
        assert sent.returncode == 0, sent.stderr
        assert len(user_notes(home)) == first_notes + 1
        assert STILL_READ in newest_note(home)["body"].splitlines()
    with when("LOBBY switches it on again"):
        switched = as_chat(home, lobby, "on", "sweep.open_unread")
    with then("the format, the skill and the agent carry the open rules again"):
        assert switched.returncode == 0, switched.stderr
        printed = format_for(home, porch)
        assert missing(printed, "unread_open.md") == [] and CLOSED_WORDS not in printed
        assert OPEN_WORDS in built_skill(home) and OPEN_WORDS in built_agent(home)
        assert home.errors() == ""


def test_a_message_that_needs_the_user_soon_raises_a_band_alarm_at_once_and_leads_the_note_with_no_words_from_the_message_in_the_alarm(  # noqa: E501
        home, chats):
    with given("a date watch for PORCH with one good run"):
        lobby, porch, watch = a_watch_with_one_good_run(home, chats)
    with when("the next run finds a plain message from robin and, after it, one from alex that needs the owner soon"):
        plain = row(STAR_PILOT, "robin", about="the seed order", ref="m1")
        soon = dict(row(STAR_PILOT, "alex", about="the shed key", ref="m2"), urgent=True, why=URGENT_WHY)
        sent = sent_run(home, lobby, porch, watch, [read(STAR_PILOT, 2, empty=False), read(MOON_ROVER, 0)],
                        rows=[plain, soon])
    with then("one urgent alarm is up at once, with the source only"):
        assert sent.returncode == 0, sent.stderr
        urgent = [alarm for alarm in alarms(home) if alarm["kind"] == "urgent"]
        assert len(urgent) == 1, urgent
        assert urgent[0]["text"] == ("The watch \"Date watch\" in PORCH found a message in Star Pilot that "
                                     "needs you soon."), urgent[0]["text"]
    with and_("no word from the message or the reason is in any alarm"):
        texts = json.dumps(watch_alarms(home))
        assert all(words not in texts for words in ("alex", "shed key", URGENT_WHY))
    with and_("the note leads with it: the headline counts it first, and alex's row comes before robin's"):
        lines = newest_note(home)["body"].splitlines()
        assert lines[0].startswith("1 needs you soon, 2 new replies"), lines[0]
        rows = [line for line in lines if line.startswith(("\"alex\"", "\"robin\""))]
        assert [line.split("\"")[1] for line in rows] == ["alex", "robin"], lines
    with when("the next run sends a record with no urgent row"):
        sent = sent_run(home, lobby, porch, watch, [read(STAR_PILOT, 0), read(MOON_ROVER, 0)])
    with then("the urgent alarm is gone"):
        assert sent.returncode == 0, sent.stderr
        assert [alarm for alarm in alarms(home) if alarm["kind"] == "urgent"] == []
    with when("a run says urgent is \"yes\""):
        odd = sent_run(home, lobby, porch, watch, [read(STAR_PILOT, 1, empty=False), read(MOON_ROVER, 0)],
                       rows=[dict(row(STAR_PILOT, "alex", ref="m3"), urgent="yes")])
    with then("hub keeps nothing and names the field"):
        assert odd.returncode == 1
        assert "urgent of row 1 is not true or false" in odd.stderr
        assert home.errors() == ""


def urgent_alarms(home):
    return [alarm for alarm in alarms(home) if alarm["kind"] == "urgent"]


def test_each_new_urgent_message_alerts_once_and_a_message_the_owner_was_told_about_never_alerts_again_even_beside_a_new_one_with_no_ref(  # noqa: E501
        home, chats):
    with given("a date watch for PORCH whose run found alex's urgent message, and the owner was told about it"):
        lobby, porch, watch = a_watch_with_one_good_run(home, chats)
        alex = dict(row(STAR_PILOT, "alex", about="the shed key", ref="m2"), urgent=True, why=URGENT_WHY)
        sent = sent_run(home, lobby, porch, watch, [read(STAR_PILOT, 1, empty=False), read(MOON_ROVER, 0)],
                        rows=[alex])
        assert sent.returncode == 0, sent.stderr
        [told] = urgent_alarms(home)
        home.step_from_mod("alarm", "notified", told["id"])
    with when("the next run finds the same message again"):
        sent = sent_run(home, lobby, porch, watch, [read(STAR_PILOT, 1, empty=False), read(MOON_ROVER, 0)],
                        rows=[alex])
    with then("the alarm is the same one, still told, so the owner is not alerted twice"):
        assert sent.returncode == 0, sent.stderr
        [again] = urgent_alarms(home)
        assert again["id"] == told["id"] and again["notified_at"] is not None, again
    with when("the next run finds alex's message and a new urgent one from sam in Moon Rover, with a time and no ref"):
        sam = dict(row(MOON_ROVER, "sam", about="the gate code", time="10:15"), urgent=True, why="needs the code today")
        sent = sent_run(home, lobby, porch, watch, [read(STAR_PILOT, 1, empty=False),
                                                    read(MOON_ROVER, 1, empty=False)], rows=[alex, sam])
    with then("sam's message gets its own alarm, not told yet, and alex's stays told"):
        assert sent.returncode == 0, sent.stderr
        both = {alarm["id"]: alarm for alarm in urgent_alarms(home)}
        assert len(both) == 2 and both[told["id"]]["notified_at"] is not None, both
        [new] = [alarm for alarm in both.values() if alarm["id"] != told["id"]]
        assert new["notified_at"] is None and new["level"] == "blocked", new
        assert new["text"] == ("The watch \"Date watch\" in PORCH found a message in Moon Rover that "
                               "needs you soon."), new["text"]
    with and_("no alarm id or text holds a name, a ref, a time or words from either message"):
        stored = json.dumps([[alarm["id"], alarm["text"]] for alarm in urgent_alarms(home)])
        assert all(words not in stored for words in ("alex", "sam", "m2", "10:15", "shed key", "gate code"))
    with when("alex's message is answered, so the next run finds only sam's"):
        sent = sent_run(home, lobby, porch, watch, [read(STAR_PILOT, 0), read(MOON_ROVER, 1, empty=False)],
                        rows=[sam])
    with then("alex's alarm is gone and sam's is the same one, so it does not alert again"):
        assert sent.returncode == 0, sent.stderr
        [left] = urgent_alarms(home)
        assert left["id"] == new["id"] and left["raised_at"] == new["raised_at"], left
        assert home.errors() == ""

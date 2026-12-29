"""The words for reading voice messages, written before the logic that uses them.

A later change adds the voice part, whose `voice <file>` step turns an audio file into text on this computer, and a
change after it lets the reply watch read voice messages. Playing a voice message shows its sender a "played" mark
even where read receipts are off, so the watch reads one only in ways that play nothing. Nothing loads these words
yet. These scenarios fill each line with a made-up example, so the words can be reviewed before the logic. PORCH's
watch reads "the garden club" folder, where sam's voice message moves "Dinner at the shed".
"""
import json
import os
import re
import subprocess
import sys

from conftest import DASH, PLUGIN
from steps import and_, given, then, when

VOICE_TEXT = os.path.join(PLUGIN, "parts", "voice", "text")
SWEEP_TEXT = os.path.join(PLUGIN, "parts", "sweep", "text")
STEP = "python3 -I hub_switch.py"
VALUE = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")
# A home or temp folder path, which the privacy scan refuses. Written in pieces, as in scrub_scan.py, so the scan
# does not find its own pattern.
PRIVATE_PATH = re.compile(r"~/|/Users/|/home/|/tmp/|/var/(?:folders)/")
# A sentence that opens with a short label and a colon, such as "Note: text", which the writing rules refuse.
LABEL_COLON = re.compile(r"(?:^|[.!?] )[A-Za-z][A-Za-z ]{0,30}: ")
OFF_TAIL = ("If it is off for you, say \"turn on voice reading\" in the coordinator chat. If this project's "
            ".hub/hub.json turns it off, turn it on in that file, or for you alone in a .hub/hub.local.json that git "
            "does not track.")
# What the voice step prints, with the values each line fills in order and the whole line.
VOICE_LINES = {
    "no_engine.md": (
        [],
        "No transcriber is installed on this computer, so the voice file was not read."),
    "install.md": (
        ["command", "size", "remove"],
        "Install it as your own local step with `{command}`, which downloads about {size}. Then read the file again, "
        "and tell the user in one line what you installed and that `{remove}` removes it."),
    "installed.md": (
        ["what", "size", "remove"],
        "Installed {what}, about {size} in all. To remove it, run `{remove}`."),
    "transcript.md": (
        ["language", "text"],
        "In {language}, the voice file says \"{text}\""),
    "unreadable.md": (
        [],
        "This file could not be read as audio, so there is no transcript. Check that it is a voice file, that it is "
        "not empty and that it downloaded in full."),
    "off.md": (
        [],
        "Voice reading is off, so hub reads no voice file. " + OFF_TAIL),
}
# The two note lines the watch's note gets, next to note_voice_after.md, which they replace once the watch reads
# voice messages.
NOTE_LINES = {
    "note_voice_read.md": (
        ["label", "title", "who"],
        "In {label}, the date \"{title}\" from \"{who}\" was read from a voice message. A transcript can mishear "
        "words, so check that the date is right."),
    "note_voice_not_read.md": (
        ["label", "who", "title", "reason"],
        "In {label}, the thread with \"{who}\" has a voice message after \"{title}\" that the watch could not read, "
        "because {reason}. Check that the date still stands."),
}
VOICE_REASONS = {
    "only_playing": "only playing it could read it",
    "unreadable": "its file could not be read",
    "no_engine": "no transcriber is installed on this computer",
}
VOICE_RULES = [
    "Voice message rules. Playing a voice message shows its sender a \"played\" mark, even where read receipts are "
    "off, so never play one the owner has not played. Read each voice message by the first of these steps that works.",
    "- When the app shows its transcript without a tap, read that text.",
    f"- When the app saved its file by itself, run `{STEP} voice '<that file>'`, with any single quote in the path "
    "written as '\\'', and read the text it prints.",
    "- When it already shows as played, download its file, read it the same way, then delete only the copy you "
    "downloaded, by its exact path.",
    "- When none of these works, leave it unplayed and name it in the record with the reason only_playing. Give "
    "unreadable instead when `voice` could not read its file, and no_engine when no transcriber is installed.",
    "- A transcript counts as message text, so the date rules read it as they read a typed message.",
    "- A one-time code spoken in a voice message never goes into the record, a note, an event or anything you write "
    "in this chat.",
]


def read(*path):
    with open(os.path.join(*path), encoding="utf-8") as handle:
        return handle.read()


def one_line(text):
    return text.endswith("\n") and "\n" not in text[:-1]


def plain(line):
    """No dash, no private path, no label with a colon, and no double space."""
    return (DASH not in line and not PRIVATE_PATH.search(line) and not LABEL_COLON.search(line)
            and "  " not in line)


def filled_by_hub(home, script):
    """Run a few lines against hub's own lib in the installed copy, as the watch's note step runs them."""
    process = home.run([sys.executable, "-I", "-c",
                        f"import json, sys\nsys.path.insert(0, {os.path.join(home.plugin, 'lib')!r})\n" + script])
    return json.loads(process.stdout)


def test_each_line_the_voice_step_prints_is_one_plain_line_that_fills_exactly_its_values():
    with given("the voice part's text folder"):
        names = sorted(name for name in os.listdir(VOICE_TEXT) if name.endswith(".md"))
    with then("it holds exactly the agreed lines"):
        assert names == sorted(VOICE_LINES)
    for name, (values, agreed) in VOICE_LINES.items():
        with when(f"{name} is read"):
            text = read(VOICE_TEXT, name)
        with then(f"{name} is one plain line that fills exactly its values and reads as agreed"):
            assert one_line(text), name
            assert VALUE.findall(text) == values, name
            assert plain(text), name
            assert text.rstrip("\n").replace("{{step}}", STEP) == agreed, name


def test_a_file_that_cannot_be_read_names_no_file_since_senders_choose_the_names():
    with given("the line for a broken or empty file, and the transcript line"):
        broken = read(VOICE_TEXT, "unreadable.md")
        transcript = read(VOICE_TEXT, "transcript.md")
    with then("the broken file's line fills no value, so no sender's file name reaches the chat"):
        assert VALUE.findall(broken) == []
    with and_("it says plainly that there is no transcript, so the chat does not read it as one"):
        assert "there is no transcript" in broken
    with and_("the transcript line fills only the language and the text, never the file"):
        assert VALUE.findall(transcript) == ["language", "text"]


def test_the_install_line_names_its_size_and_how_to_remove_it_and_the_off_line_works_from_the_coordinator_chat():
    with given("the line printed with no transcriber, the install line and the off line"):
        install = " ".join(read(VOICE_TEXT, "install.md").split())
        off = read(VOICE_TEXT, "off.md")
    with when("the install line is filled with a made-up install and its size"):
        line = install.format(command="brew install whisper-cpp ffmpeg", size="0.5 GB",
                              remove="brew uninstall whisper-cpp ffmpeg")
    with then("it says the chat installs it as its own local step, and how much it downloads"):
        assert line.startswith("Install it as your own local step with `brew install whisper-cpp ffmpeg`")
        assert "which downloads about 0.5 GB" in line
    with and_("the chat tells the user what it installed and how to remove it"):
        assert "tell the user in one line what you installed and that `brew uninstall whisper-cpp ffmpeg` removes it" \
            in line
    with and_("the off line says how to turn it on from the coordinator chat"):
        assert "in the coordinator chat" in off and "turn on voice reading" in off


def test_the_watch_reads_a_voice_message_only_in_ways_that_play_nothing_and_keeps_spoken_codes_out():
    with given("the watch's voice rules"):
        text = read(SWEEP_TEXT, "voice_rules.md")
    with then("it ends in one newline and fills no value, so `sweep format` can print it as it is"):
        assert text.endswith("\n") and not text.endswith("\n\n")
        assert VALUE.findall(text) == []
    with and_("it reads as the agreed lines once the step is filled, and each line is plain"):
        lines = text.rstrip("\n").replace("{{step}}", STEP).split("\n")
        assert lines == VOICE_RULES
        assert all(plain(line) for line in lines)
    with and_("it says why, and never plays a voice message the owner has not played"):
        assert "even where read receipts are off" in lines[0]
        assert "never play one the owner has not played" in lines[0]
    with and_("the ladder goes from the app's own transcript, to its saved file, to a message already played"):
        ladder = [lines.index(line) for line in lines if line.startswith("- When ")]
        assert [lines[number].split(",")[0] for number in ladder] == [
            "- When the app shows its transcript without a tap", "- When the app saved its file by itself",
            "- When it already shows as played", "- When none of these works"]
    with and_("a file path is quoted for the shell, since senders choose file names"):
        assert f"`{STEP} voice '<that file>'`" in lines[2] and "written as '\\''" in lines[2]
    with and_("only the copy the watch downloaded is deleted, by its exact path"):
        assert "delete only the copy you downloaded, by its exact path" in lines[3]
    with and_("each reason it names is a key of the reasons table"):
        named = re.findall(r"\b(only_playing|unreadable|no_engine)\b", lines[4])
        assert sorted(set(named)) == sorted(VOICE_REASONS)
    with and_("a transcript is read by the date rules, and a spoken one-time code never goes into anything"):
        assert "the date rules read it as they read a typed message" in lines[5]
        assert lines[6].startswith("- A one-time code spoken in a voice message never goes into the record, a note")


def test_porchs_note_tells_a_date_read_from_sams_voice_message_and_one_left_unread_with_each_reason(home):
    with given("hub installed in a fresh HOME, and the watch's reasons table"):
        home.install()
        table = read(SWEEP_TEXT, "voice_reasons.md")
    with then("the table holds each reason once, each one plain and with no value to fill"):
        rows = [line.split("=", 1) for line in table.rstrip("\n").split("\n")]
        assert dict(rows) == VOICE_REASONS and len(rows) == len(VOICE_REASONS)
        assert VALUE.findall(table) == [] and plain(table)
    for name, (values, agreed) in NOTE_LINES.items():
        with when(f"{name} is read"):
            text = read(SWEEP_TEXT, name)
        with then(f"{name} is one plain line that fills exactly its values and reads as agreed"):
            assert one_line(text), name
            assert VALUE.findall(text) == values, name
            assert plain(text) and text.rstrip("\n") == agreed, name
    with when("hub's own note step fills both lines for sam's thread in the garden club, once for each reason"):
        filled = filled_by_hub(home, (
            "from hub import replies\n"
            "shown = dict(label='the garden club', who='sam', title='Dinner at the shed')\n"
            "print(json.dumps({'read': replies.say('note_voice_read', **shown), 'not_read': {key: replies.say("
            "'note_voice_not_read', reason=replies.table_row('voice_reasons', key), **shown) for key in "
            "replies.table_keys('voice_reasons')}}))\n"))
    with then("the read line names the date, the sender and that a transcript can mishear"):
        assert filled["read"] == ("In the garden club, the date \"Dinner at the shed\" from \"sam\" was read from a "
                                  "voice message. A transcript can mishear words, so check that the date is right.")
    with and_("the unread line names the thread, the date and each reason, so the owner knows why"):
        assert sorted(filled["not_read"]) == sorted(VOICE_REASONS)
        for key, line in filled["not_read"].items():
            assert line == (f"In the garden club, the thread with \"sam\" has a voice message after \"Dinner at the "
                            f"shed\" that the watch could not read, because {VOICE_REASONS[key]}. Check that the date "
                            "still stands."), key
    with and_("the voice rules come out of hub's own step filler with the installed copy's step command"):
        rules = filled_by_hub(home, (
            "from hub import files\n"
            f"print(json.dumps(files.fill_step(open({os.path.join(SWEEP_TEXT, 'voice_rules.md')!r}).read())))\n"))
        step = filled_by_hub(home, "from hub import files\nprint(json.dumps(files.step_command()))\n")
        assert f"`{step} voice '<that file>'`" in rules and "{{step}}" not in rules

"""Slice 4: the text doors.

the step and the /hub command print one screen model, built by screen.py and
printed by textview.py. Every scenario runs the real step in a temporary
HOME, on the made-up day 9 fixture where it needs one.
"""
import calendar
import json
import os
import re
import shutil
import sys
import time

from conftest import FIXTURES, PLUGIN
from dialogs import ask, question
from test_board_instructions import start_text, step_words
from steps import and_, given, then, when

DAY9 = os.path.join(FIXTURES, "day9")
DASHES = "demo_gate.dashes"
DASH_LINE = "d9dash000001"
OLD_LINE = "d9old0000001"


def utc(minutes_ago):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - minutes_ago * 60))


def read_day9(name):
    with open(os.path.join(DAY9, name)) as handle:
        return json.load(handle)


def day9(home):
    """Install hub and lay the day 9 settings, history and offer over it."""
    home.install()
    researcher = os.path.join(home.plugin, "parts", "researcher")
    if not os.path.exists(researcher):
        shutil.copytree(os.path.join(DAY9, "researcher"), researcher)
    # An offer needs a part that starts off, and on this made-up day that part is researcher.
    home.edit_manifest("researcher", lambda part: part.update(default="off"))
    # That edit is an update to hub. Its summary line is no part of this day.
    home.step("apply")
    home.write_json(os.path.join(home.state, "update-summary.json"), {"changes": []})
    offers = read_day9("offers.json")
    for offer in offers["offers"]:
        offer["since"] = utc(offer.pop("minutes_ago"))
    home.write_json(os.path.join(home.state, "offers.json"), offers)
    home.write_json(home.user_file, read_day9("hub.json"))
    with open(os.path.join(home.state, "history.jsonl"), "w") as handle:
        for line in read_day9("history.json"):
            line["time"] = utc(line.pop("minutes_ago"))
            handle.write(json.dumps(line) + "\n")
    home.step("apply")


def screen(home, *args, cwd=None):
    return json.loads(home.step("screen", "--json", *args, cwd=cwd).stdout)


def is_hub_module(name):
    return name == "hub" or name.startswith("hub.")


def textview(home):
    """The copy's own text view, imported from its lib folder. Afterwards hub's own modules go back in place, so
    later tests in the same run fill their texts with the repo's step."""
    lib = os.path.join(home.plugin, "lib")
    repo_modules = {name: sys.modules.pop(name) for name in list(sys.modules) if is_hub_module(name)}
    sys.path.insert(0, lib)
    try:
        from hub import textview as module
        return module
    finally:
        sys.path.remove(lib)
        for name in [name for name in sys.modules if is_hub_module(name)]:
            del sys.modules[name]
        sys.modules.update(repo_modules)


def strip_line(model, line_id):
    found = [line for line in model["strip"] if line["id"] == line_id]
    assert found, f"{line_id} is not in the strip: {[line['id'] for line in model['strip']]}"
    return found[0]


def buttons(line):
    return {button["label"]: button["args"] for button in line["buttons"]}


def test_show_and_the_screen_model_print_the_same_tree_and_strip_on_day_9(home):
    with given("the day 9 fixture, with dashes off by the tuner and researcher offered"):
        day9(home)
    with when("hub show and hub screen --json run"):
        shown = home.step("show").stdout
        model = screen(home)
    with then("show prints the text the text view makes from the screen model"):
        assert shown == textview(home).render(model)
    with and_("the header counts the parts on out of every manifest, without core, and the start text"):
        manifests = [name for name in os.listdir(os.path.join(home.plugin, "parts"))
                     if os.path.isfile(os.path.join(home.plugin, "parts", name, "part.json")) and name != "core"]
        header = model["header"]
        assert header["parts_total"] == len(manifests)
        every = home.show("--all")["flags"]
        on = [name for name in manifests if every[name]["runs"]]
        assert header["parts_on"] == len(on) and "researcher" not in on
        cost = home.state_file("cost.json")["claude_code"]["total"]["start_text"]
        assert header["start_text"] == cost and f"{cost:,}" in shown
    with and_("core has no family row, and every family row has a part"):
        families = [family["family"] for family in model["families"]]
        assert "core" not in families and all(family["parts"] for family in model["families"])
    with and_("the strip shows the dash line with undo and the researcher line with on and no"):
        dash = strip_line(model, DASH_LINE)
        assert buttons(dash) == {"Undo": ["undo", DASH_LINE]}
        assert "4 of 5 dash warnings" in dash["reason"]
        offer = strip_line(model, "offer:researcher")
        assert buttons(offer) == {"Turn on": ["on", "researcher"], "No": ["no", "researcher"]}
        assert f'say "undo {DASH_LINE}"' in shown and 'say "no to researcher"' in shown
    with and_("the text has no buttons, and the dash row shows who set it"):
        assert "[" not in shown.replace("[undo]", "")
        assert DASHES in shown and "tuner" in shown
    with and_("a line older than status_band.notices.keep_minutes stays out of the strip"):
        assert OLD_LINE not in [line["id"] for line in model["strip"]]
    with when("the user keeps notices for 60 minutes"):
        home.step("set", "status_band.notices.keep_minutes", "60")
    with then("the older line is back in the strip"):
        assert OLD_LINE in [line["id"] for line in screen(home)["strip"]]


def test_an_undo_from_the_strip_restores_the_old_value_and_pins_it(home):
    with given("the day 9 fixture, and a later change by the user"):
        day9(home)
        home.step("set", "scout.model", "sonnet")
    with when("the user runs hub undo with the dash line's id"):
        result = home.step("undo", DASH_LINE)
    with then("demo_gate.dashes is on by user, and scout keeps the later change"):
        flags = home.settings()["flags"]
        assert flags[DASHES] == {"by": "user", "value": "on"}
        assert flags["scout.model"]["value"] == "sonnet"
        assert DASHES in result.stdout
    with and_("the undo is the newest strip line, and the dash line is gone"):
        strip = screen(home)["strip"]
        assert strip[0]["undoes"] == DASH_LINE and DASH_LINE not in [line["id"] for line in strip]
    with when("the user undoes the same line again"):
        again = home.step("undo", DASH_LINE, check=False)
    with then("the step says it is undone already and changes nothing"):
        assert again.returncode == 1 and "already" in again.stderr
        assert home.settings()["flags"][DASHES] == {"by": "user", "value": "on"}


def test_an_offer_goes_when_the_user_says_on_or_no_and_pin_keeps_a_value(home):
    with given("the day 9 fixture"):
        day9(home)
    with when("the user says no to the researcher offer"):
        home.step("no", "researcher")
    with then("the offer leaves the strip and the part stays off"):
        model = screen(home)
        assert "offer:researcher" not in [line["id"] for line in model["strip"]]
        assert home.show("--all")["flags"]["researcher"]["runs"] is False
    with when("the user undoes the no"):
        home.step("undo")
    with then("the offer is back"):
        assert "offer:researcher" in [line["id"] for line in screen(home)["strip"]]
    with when("the user turns researcher on"):
        home.step("on", "researcher")
    with then("it runs and the offer is gone"):
        assert home.show("--all")["flags"]["researcher"]["runs"] is True
        assert "offer:researcher" not in [line["id"] for line in screen(home)["strip"]]
    with when("the user pins scout.model, which nobody set"):
        result = json.loads(home.step("pin", "scout.model", "--json").stdout)
    with then("the file holds the default, set by the user, so the tuner leaves it"):
        assert home.settings()["flags"]["scout.model"] == {"by": "user", "value": "haiku"}
        assert result["change"]["flag"] == "scout.model"
        home.set_by("tuner", "scout.model", "opus")
        assert home.settings()["flags"]["scout.model"]["value"] == "haiku"


def test_an_undo_of_an_older_no_never_drops_the_on_the_user_chose_after_it(home):
    with given("the user said no to the offered hub_style, and later turned it on"):
        home.install()
        home.write_json(os.path.join(home.state, "offers.json"),
                        {"offers": [{"id": "hub_style", "since": utc(60), "does": "Gives Claude hub's style."}]})
        home.step("no", "hub_style")
        declined = home.history()[-1]["id"]
        home.step("on", "hub_style")
    with when("the user undoes the older no by its id"):
        refused = home.step("undo", declined, check=False)
    with then("hub says the part changed since, and their on and the offers stay as they are"):
        assert refused.returncode != 0 and "hub_style changed since" in refused.stderr, refused.stderr
        assert home.settings()["flags"]["hub_style"] == {"by": "user", "value": "on"}
        assert home.state_file("offers.json")["offers"] == []
    with when("the user turns it off again and undoes the no"):
        home.step("off", "hub_style")
        home.step("undo", declined)
    with then("the offer is back"):
        assert "hub_style" not in home.settings()["flags"]
        assert [offer["id"] for offer in home.state_file("offers.json")["offers"]] == ["hub_style"]


def test_project_and_local_write_their_own_files(home):
    with given("a git repo"):
        home.install()
        before = home.settings() if os.path.exists(home.user_file) else None
    with when("the user switches dashes off in the project and on in the local file"):
        home.step("off", DASHES, "--project")
        home.step("on", DASHES, "--local")
    with then(".hub/hub.json and .hub/hub.local.json each hold their entry, and the user file is unchanged"):
        def flags(name):
            with open(os.path.join(home.work, ".hub", name)) as handle:
                return json.load(handle)["flags"]
        assert flags("hub.json")[DASHES]["value"] == "off"
        assert flags("hub.local.json")[DASHES]["value"] == "on"
        after = home.settings() if os.path.exists(home.user_file) else None
        assert after == before
    with and_("hub show in that repo shows the local value and its scope"):
        row = [line for line in home.step("show").stdout.splitlines() if line.strip().startswith("dashes")]
        assert row and "on" in row[0] and "local" in row[0]
    with when("the user asks for JSON from a change"):
        result = json.loads(home.step("off", "scout", "--json").stdout)
    with then("it prints the history line and the row"):
        assert result["change"]["flag"] == "scout" and result["change"]["new"] == "off"
        assert result["row"]["id"] == "scout" and result["row"]["runs"] is False


def test_status_band_first_digit_takes_1_to_7(home):
    with given("hub is installed"):
        home.install()
    with when("the user sets the band's first digit to 4, and then to 8"):
        home.step("set", "status_band.first_digit", "4")
        too_big = home.step("set", "status_band.first_digit", "8", check=False)
    with then("4 is kept, and 8 is refused with the range"):
        assert home.settings()["flags"]["status_band.first_digit"]["value"] == 4
        assert too_big.returncode == 1 and "1 to 7" in too_big.stderr


def test_an_older_line_keeps_its_undo_only_while_its_flag_holds_the_value_it_set(home):
    with given("the day 9 fixture, where the tuner turned demo_gate.dashes off"):
        day9(home)
    with and_("the dash line offers undo while dashes is still off"):
        assert buttons(strip_line(screen(home), DASH_LINE)) == {"Undo": ["undo", DASH_LINE]}
    with when("the user turns dashes on again by hand, a newer change to the same flag"):
        home.step("on", DASHES)
    with then("the older dash line stays in the strip without its undo, in the model and the text"):
        assert strip_line(screen(home), DASH_LINE)["buttons"] == []
        assert f'say "undo {DASH_LINE}"' not in home.step("show").stdout
    with when("the user still runs hub undo with the older line's id"):
        refused = home.step("undo", DASH_LINE, check=False)
    with then("the step refuses, says the flag changed since, and keeps the newer value"):
        assert refused.returncode == 1 and "changed since" in refused.stderr
        assert home.settings()["flags"][DASHES] == {"by": "user", "value": "on"}
    with when("the user turns dashes off again, so it holds the value the dash line set"):
        home.step("off", DASHES)
    with then("the dash line has its undo again, and the undo goes through"):
        assert buttons(strip_line(screen(home), DASH_LINE)) == {"Undo": ["undo", DASH_LINE]}
        home.step("undo", DASH_LINE)
        assert home.settings()["flags"][DASHES] == {"by": "user", "value": "on"}


def test_an_undo_of_a_project_value_checks_the_project_file_not_the_user_file(home):
    with given("the day 9 fixture, dashes on in this repo's project file, and later off in the user file"):
        day9(home)
        home.step("on", DASHES, "--project")
        project_line = screen(home)["strip"][0]
        home.step("off", DASHES)
    with then("the project line keeps its undo, since the project file still holds on"):
        assert buttons(strip_line(screen(home), project_line["id"])) == {"Undo": ["undo", project_line["id"]]}
    with when("the user undoes the project line"):
        home.step("undo", project_line["id"])
    with then("the project file holds the old value again, pinned"):
        with open(os.path.join(home.work, ".hub", "hub.json")) as handle:
            assert json.load(handle)["flags"][DASHES] == {"by": "user", "value": "off"}


def test_the_band_reads_its_flags_and_each_line_mark_from_the_screen_model(home):
    with given("the day 9 fixture"):
        day9(home)
        model = screen(home)
    with then("the band section holds the status_band flags at their defaults"):
        assert model["band"] == {"runs": True, "notices": True, "offers": True,
                                 "chats": True, "tasks": True, "problems": True, "unread": True, "pages": True, "first_digit": 1,
                                 "keep_minutes": 5, "offer_keep_minutes": 24 * 60, "collapse_minutes": 3}
    with and_("the dash line that turned a flag off is marked -, and the offer +"):
        assert strip_line(model, DASH_LINE)["mark"] == "-"
        assert strip_line(model, "offer:researcher")["mark"] == "+"
    with when("the user moves the digits to 4, keeps lines 60 minutes and switches notices off"):
        home.step("set", "status_band.first_digit", "4")
        home.step("set", "status_band.notices.keep_minutes", "60")
        home.step("off", "status_band.notices")
        model = screen(home)
    with then("the band section follows, and the setting lines are marked ~ and -"):
        assert model["band"] == {"runs": True, "notices": False, "offers": True,
                                 "chats": True, "tasks": True, "problems": True, "unread": True, "pages": True, "first_digit": 4,
                                 "keep_minutes": 60, "offer_keep_minutes": 24 * 60, "collapse_minutes": 3}
        marks = [line["mark"] for line in model["strip"] if line["kind"] == "change"]
        assert marks[:3] == ["-", "~", "~"]
    with when("the user turns scout off and on again, and undoes the dash line"):
        home.step("off", "scout")
        home.step("on", "scout")
        home.step("undo", DASH_LINE)
        model = screen(home)
    with then("turning a part on is marked +, and the undo ~"):
        assert model["strip"][0]["kind"] == "undo" and model["strip"][0]["mark"] == "~"
        assert model["strip"][1]["text"].endswith("turned scout on") and model["strip"][1]["mark"] == "+"
    with when("the user switches the band off"):
        home.step("off", "status_band")
    with then("the band section says it does not run"):
        assert screen(home)["band"]["runs"] is False


def age_day9_lines(home, minutes_ago):
    """Make the dash line and the researcher offer older, as if the user had looked away."""
    path = os.path.join(home.state, "history.jsonl")
    with open(path) as handle:
        lines = [json.loads(text) for text in handle if text.strip()]
    for line in lines:
        if line["id"] == DASH_LINE:
            line["time"] = utc(minutes_ago)
    with open(path, "w") as handle:
        handle.writelines(json.dumps(line) + "\n" for line in lines)
    offers = home.state_file("offers.json")
    for offer in offers["offers"]:
        offer["since"] = utc(minutes_ago)
    home.write_json(os.path.join(home.state, "offers.json"), offers)


def test_a_change_line_leaves_the_strip_after_a_few_minutes_and_its_undo_still_works(home):
    with given("the day 9 fixture, where the tuner turned dashes off, and the user looked away for 6 minutes"):
        day9(home)
        age_day9_lines(home, 6)
    with and_("then the user changes scout's model"):
        home.step("set", "scout.model", "sonnet")
        strip = screen(home)["strip"]
    with then("the 6 minute old dash line has left the strip, past the default 5 minutes"):
        assert DASH_LINE not in [line["id"] for line in strip]
        assert f'say "undo {DASH_LINE}"' not in home.step("show").stdout
    with and_("the fresh scout line is the newest line, with its undo"):
        assert strip[0]["text"].endswith("set scout.model to sonnet")
        assert buttons(strip[0]) == {"Undo": ["undo", strip[0]["id"]]}
    with and_("the researcher offer of the same age stays, since an offer keeps a day"):
        assert buttons(strip_line(screen(home), "offer:researcher")) == {
            "Turn on": ["on", "researcher"], "No": ["no", "researcher"]}
    with when("the user still undoes the dash line by its id, as \"undo that\" does"):
        home.step("undo", DASH_LINE)
    with then("dashes is on again, pinned by the user"):
        assert home.settings()["flags"][DASHES] == {"by": "user", "value": "on"}


def test_history_lists_a_change_that_left_the_band_so_undo_by_its_id_still_reaches_it(home):
    with given("the day 9 fixture, where the tuner turned dashes off 6 minutes ago, past the band's 5 minutes"):
        day9(home)
        age_day9_lines(home, 6)
    with and_("then the user changes scout's model"):
        home.step("set", "scout.model", "sonnet")
    with then("the dash line has left the strip"):
        assert DASH_LINE not in [line["id"] for line in screen(home)["strip"]]
    with when("the user asks what hub changed"):
        listed = json.loads(home.step("history", "--json").stdout)["changes"]
        printed = home.step("history").stdout.splitlines()
    with then("history lists the changes newest first, the scout change, then dashes, then setup's line"):
        assert [line["flag"] for line in listed] == ["scout.model", DASHES, "scout.model"]
    with and_("the dash change shows its id, flag, old and new value, who made it, when, and that it is not undone"):
        dash = listed[1]
        assert {key: dash[key] for key in ("id", "flag", "old", "new", "by", "undone")} == {
            "id": DASH_LINE, "flag": DASHES, "old": "on", "new": "off", "by": "tuner", "undone": False}
        stored = [line for line in home.history() if line["id"] == DASH_LINE][0]["time"]
        assert dash["time"] == stored
        assert printed[1] == f"{DASH_LINE}  {stored}  {DASHES} on -> off  by tuner"
    with when("the user undoes it with the id history gave"):
        home.step("undo", dash["id"])
    with then("dashes is on again, pinned by the user"):
        assert home.settings()["flags"][DASHES] == {"by": "user", "value": "on"}
    with and_("history marks the dash change undone, and the undo itself is not listed as a change"):
        listed = json.loads(home.step("history", "--json").stdout)["changes"]
        assert [(line["id"] == DASH_LINE, line["undone"]) for line in listed] == [(False, False), (True, True), (False, False)]
        assert home.step("history").stdout.splitlines()[1].endswith("by tuner  (undone)")


def test_a_change_after_a_cut_off_history_line_is_kept_and_undo_takes_back_that_one(home):
    with given("the user changed scout's model, and the next write to the history was cut off, as by a full disk"):
        home.install()
        home.step("set", "scout.model", "sonnet")
        with open(os.path.join(home.state, "history.jsonl"), "a") as handle:
            handle.write('{"by": "user", "door": "step", "flag": "ma')
    with when("the user turns mail off, and then undoes the newest change"):
        home.step("off", "mail")
        listed = json.loads(home.step("history", "--json").stdout)["changes"]
        home.step("undo")
    with then("the history holds both changes, and the undo turned mail on and left scout's model"):
        assert [line["flag"] for line in listed] == ["mail", "scout.model"]
        assert home.show()["flags"]["mail"]["runs"]
        assert home.settings()["flags"]["scout.model"]["value"] == "sonnet"


def test_history_shows_the_last_20_changes_and_says_so_when_there_are_none(home):
    with given("a new machine where nothing changed yet"):
        home.install()
    with then("history says there are no changes"):
        assert home.step("history").stdout.strip() == "no changes yet"
        assert json.loads(home.step("history", "--json").stdout) == {"changes": []}
    with when("the user makes 22 changes"):
        for count in range(22):
            home.step("set", "status_band.notices.keep_minutes", str(count + 1))
    with then("history lists the newest 20, newest first"):
        listed = json.loads(home.step("history", "--json").stdout)["changes"]
        assert [line["new"] for line in listed] == list(range(22, 2, -1))


def test_a_line_time_in_hours_from_an_older_hub_is_dropped_and_the_minutes_default_holds(home):
    with given("a settings file from an older hub that kept band lines 48 hours"):
        home.install()
        data = home.settings() if os.path.exists(home.user_file) else {"version": 1, "flags": {}}
        data.setdefault("flags", {})["status_band.notices.keep_hours"] = {"by": "user", "value": 48}
        home.write_json(home.user_file, data)
    with then("the band keeps change lines the default 5 minutes, and no step lists the old flag"):
        assert screen(home)["band"]["keep_minutes"] == 5
        assert "status_band.notices.keep_hours" not in home.show("--all")["flags"]
        assert "keep_hours" not in home.step("doctor", check=False).stdout
    with and_("the old flag can not be set any more"):
        refused = home.step("set", "status_band.notices.keep_hours", "48", check=False)
        assert refused.returncode == 1 and "no flag named" in refused.stderr
    with when("the user changes any value, so hub writes the settings file"):
        home.step("set", "status_band.notices.keep_minutes", "10")
    with then("the file holds the new minutes and no longer names the hours"):
        flags = home.settings()["flags"]
        assert flags["status_band.notices.keep_minutes"]["value"] == 10
        assert "status_band.notices.keep_hours" not in flags
        assert screen(home)["band"]["keep_minutes"] == 10


def test_an_older_settings_file_that_names_the_state_line_loses_it_on_the_next_write(home):
    with given("a settings file from an older hub that turned the band's state line off"):
        home.install()
        data = home.settings() if os.path.exists(home.user_file) else {"version": 1, "flags": {}}
        data.setdefault("flags", {})["status_band.state"] = {"by": "user", "value": "off"}
        home.write_json(home.user_file, data)
    with then("no step lists the old flag, and it can not be set any more"):
        assert "status_band.state" not in home.show("--all")["flags"]
        assert "state" not in screen(home)["band"]
        refused = home.step("set", "status_band.state", "on", check=False)
        assert refused.returncode == 1 and "no flag named" in refused.stderr
    with when("the user changes any value, so hub writes the settings file"):
        home.step("set", "status_band.collapse_minutes", "10")
    with then("the file holds the new minutes and no longer names the state line"):
        flags = home.settings()["flags"]
        assert flags["status_band.collapse_minutes"]["value"] == 10
        assert "status_band.state" not in flags
        assert screen(home)["band"]["collapse_minutes"] == 10


def test_while_away_guard_counts_the_user_away_a_change_stays_in_the_strip_until_they_are_back(home):
    with given("away_guard is off, and its state file still says the user is on a train"):
        home.install_without("away_guard")
        home.env["HUB_TEST_NOW"] = "2026-03-02T11:00:00Z"
        home.write_json(os.path.join(home.state, "away.json"),
                        {"since": calendar.timegm((2026, 3, 2, 10, 0, 0)), "until": calendar.timegm((2026, 3, 2, 18, 0, 0)),
                         "reason": "train"})
    with then("the band reads no away state, since away_guard does not run"):
        assert screen(home)["away"] is None
    with given("away_guard is on, change lines keep the default 5 minutes, and the user leaves for lunch"):
        home.step("on", "away_guard")
        home.env["HUB_TEST_NOW"] = "2026-03-02T12:00:00Z"
        home.step("away", "set", "at lunch", "--hours", "2")
    with when("a chat turns scout off while the user is out"):
        home.env["HUB_TEST_NOW"] = "2026-03-02T12:10:00Z"
        home.step("off", "scout")
        changed = screen(home)
    with then("the screen says since when the user is away, and the change shows"):
        assert changed["away"] == calendar.timegm((2026, 3, 2, 12, 0, 0))
        assert any("scout" in line["text"] for line in changed["strip"])
    with when("30 minutes pass, which is past the 5 minutes a change line keeps"):
        home.env["HUB_TEST_NOW"] = "2026-03-02T12:40:00Z"
        later = screen(home)
    with then("the change is still there for the user to see when back"):
        assert later["away"] == changed["away"]
        assert any("scout" in line["text"] for line in later["strip"])
    with when("the user is back and a chat clears the away state"):
        home.step("away", "clear")
        back = screen(home)
    with then("the screen counts the user here, and the old change leaves the strip"):
        assert back["away"] is None
        assert not any("scout" in line["text"] for line in back["strip"])


NEVER_READ_FLAGS = {"tuner.tune.soften_gates": "off", "tuner.tune.profile_facts": "off",
                    "tuner.tune.unused_days": 60, "status_band.setup_ready": "off"}


def test_flags_no_code_ever_read_are_dropped_from_an_older_settings_file(home):
    with given("a settings file from an older hub that set four flags no code ever read"):
        home.install()
        data = home.settings() if os.path.exists(home.user_file) else {"version": 1, "flags": {}}
        data.setdefault("flags", {}).update({name: {"by": "user", "value": value}
                                             for name, value in NEVER_READ_FLAGS.items()})
        home.write_json(home.user_file, data)
    with then("the settings load, and neither the flag list nor the doctor names them"):
        shown = home.show("--all")["flags"]
        assert not [name for name in NEVER_READ_FLAGS if name in shown]
        assert "tuner.tune.every_hours" in shown and "status_band.offers" in shown
        doctor = home.step("doctor", check=False).stdout
        assert not [name for name in NEVER_READ_FLAGS if name.rsplit(".", 1)[1] in doctor]
    with and_("the band still draws its zones from the screen model"):
        band = screen(home)["band"]
        assert band["offers"] and band["notices"] and "setup_ready" not in band
    with and_("none of them can be set any more"):
        for name in NEVER_READ_FLAGS:
            refused = home.step("set", name, "on", check=False)
            assert refused.returncode == 1 and "no flag named" in refused.stderr, name
    with when("the user changes any value, so hub writes the settings file"):
        home.step("set", "tuner.tune.every_hours", "48")
    with then("the file holds the new value and no longer names the four flags"):
        flags = home.settings()["flags"]
        assert flags["tuner.tune.every_hours"]["value"] == 48
        assert not [name for name in NEVER_READ_FLAGS if name in flags]


# One flag of each part hub removed, a nested one among them, as an older hub wrote them.
REMOVED_PART_FLAGS = {"pr_test_gate": "on", "public_text_gate.targets.commit": "off", "review_loop": "on",
                      "review_loop.stop_after.rounds": 3, "self_protection.lowering": "on"}


def test_an_older_install_loses_what_the_removed_parts_left_behind(home):
    with given("a settings file that still sets flags of the removed parts, beside a flag of a part that ships"):
        home.install()
        data = home.settings() if os.path.exists(home.user_file) else {"version": 1, "flags": {}}
        data.setdefault("flags", {}).update({name: {"by": "user", "value": value}
                                             for name, value in REMOVED_PART_FLAGS.items()})
        data["flags"]["pr_gif"] = {"by": "user", "value": "off"}
        home.write_json(home.user_file, data)
    with and_("the state folders the review loop and the public text gate wrote, with their lock files"):
        leftovers = [os.path.join(home.state, "review_loop", "main.json"),
                     os.path.join(home.state, "review_loop", "main.lock"),
                     os.path.join(home.state, "gate", "0123456789abcdef.json"),
                     os.path.join(home.state, "gate", "0123456789abcdef.json.lock")]
        for path in leftovers:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            home.write_json(path, {})
    with and_("the urgent log away_guard kept while it still held questions"):
        home.write_json(os.path.join(home.state, "away_urgent.jsonl"), {})
    with when("hub applies"):
        applied = home.step("apply", check=False)
    with then("apply works, and both state folders and the urgent log are gone while the rest of the state stays"):
        assert applied.returncode == 0, applied.stderr
        assert not os.path.exists(os.path.join(home.state, "review_loop"))
        assert not os.path.exists(os.path.join(home.state, "gate"))
        assert not os.path.exists(os.path.join(home.state, "away_urgent.jsonl"))
        assert os.path.exists(os.path.join(home.state, "resolved.json"))
        assert home.errors() == ""
    with when("the user changes any value, so hub writes the settings file"):
        home.step("set", "tuner.tune.every_hours", "48")
    with then("the file no longer names a flag of a removed part, and keeps the user's value for pr_gif"):
        flags = home.settings()["flags"]
        assert not [name for name in REMOVED_PART_FLAGS if name in flags]
        assert flags["pr_gif"]["value"] == "off"
        assert flags["tuner.tune.every_hours"]["value"] == 48
    with and_("no shipped part.json names a dropped flag or a removed part, so a new flag can not reuse one"):
        sys.path.insert(0, os.path.join(PLUGIN, "lib"))
        try:
            from hub import files, tree
            shipped = tree.load(os.path.join(PLUGIN, "parts")).nodes
        finally:
            sys.path.remove(os.path.join(PLUGIN, "lib"))
        assert "tuner.tune.every_hours" in shipped
        assert not [name for name in shipped if files.is_dropped_flag(name)]


def mod_fixture():
    with open(os.path.join(PLUGIN, "mod", "tests", "day9.ts"), encoding="utf-8") as handle:
        text = handle.read()
    return json.loads(text.split("/* json */", 1)[1])


def test_the_mod_tests_draw_the_band_from_the_real_day_9_model(home):
    with given("the day 9 fixture"):
        day9(home)
    with when("hub screen --json runs, and the mod tests' copy of the model is read"):
        real, copy = screen(home), mod_fixture()
    with then("they are the same, but for the machine name, the times, the length of the step's path and "
              "the state folder in the alarm paths and the restart's stopping folder"):
        step = step_words(home)
        real["header"]["start_text"] -= start_text(home).count(step) * (len(step) - len("{{step}}"))
        for key in ("file", "heartbeat"):
            real["alarms"][key] = real["alarms"][key].replace(home.state, "/state", 1)
        real["restart_stopping"] = real["restart_stopping"].replace(home.state, "/state", 1)
        for model in (real, copy):
            model["header"]["machine"] = "laptop"
            for line in model["strip"]:
                line["time"] = "-"
        assert copy == real


def hello_part(home, name="hello"):
    folder = os.path.join(home.plugin, "parts", name)
    os.makedirs(folder)
    home.write_json(os.path.join(folder, "part.json"), {
        "id": name, "family": "tools", "kind": "extra", "default": "on", "does": "Says hello.",
        "commands": {"hello": {"script": "hello.py", "does": "Prints hello and its words."}}})
    with open(os.path.join(folder, "hello.py"), "w") as handle:
        handle.write("import sys\nprint('hello', *sys.argv[1:])\n")


def snapshot(home):
    found = {}
    for folder in (home.config, home.state):
        for root, _dirs, names in os.walk(folder):
            for name in names:
                if name.endswith(".lock"):
                    continue
                path = os.path.join(root, name)
                with open(path, "rb") as handle:
                    found[path] = handle.read()
    return found


def test_a_part_command_named_in_part_json_runs_through_the_step(home):
    with given("a fixture part whose part.json names the command hello and its script"):
        home.install()
        hello_part(home)
        home.step("apply")
        home.step("on", "hello")
        before = snapshot(home)
    with when("the user runs hub hello"):
        result = home.step("hello", "there")
    with then("the part's script runs, and no hub file changed"):
        assert result.stdout.strip() == "hello there"
        assert snapshot(home) == before
    with when("the part is off"):
        home.step("off", "hello")
        stopped = home.step("hello", check=False)
    with then("the step says how to switch it on"):
        assert stopped.returncode == 1 and 'turn on hello' in stopped.stderr
    with when("a part names a command that is a core verb"):
        home.edit_manifest("hello", lambda data: data["commands"].update(
            {"undo": {"script": "hello.py", "does": "Clashes."}}))
        clash = home.step("show", check=False)
    with then("the tree fails and names the clash"):
        assert clash.returncode == 1 and "undo" in clash.stderr and "core" in clash.stderr
    with when("a command's off_text names a file outside the part's folder"):
        home.edit_manifest("hello", lambda data: data.update(commands={"hello": {
            "script": "hello.py", "off_text": "../hello/../../gone.md", "does": "Prints hello and its words."}}))
        outside = home.step("show", check=False)
    with then("the tree fails and names the off_text"):
        assert outside.returncode == 1 and "the off_text '../hello/../../gone.md' is not a file" in outside.stderr
    with when("a command without an off_text names a script that is gone"):
        home.edit_manifest("hello", lambda data: data.update(commands={"hello": {
            "script": "gone.py", "does": "Prints hello and its words."}}))
        gone = home.step("show", check=False)
    with then("the tree fails and names the script, and says nothing of an off_text"):
        assert gone.returncode == 1 and "the script 'gone.py' is not a file" in gone.stderr
        assert "off_text" not in gone.stderr and "Traceback" not in gone.stderr


def test_the_doctor_names_broken_links_the_cost_an_untested_version_and_disable_all_hooks(home):
    with given("a broken hub link, a claude --version missing from the tested list, and disableAllHooks"):
        home.install()
        link = os.path.join(home.root, ".claude", "agents", "hub-scout.md")
        assert os.path.islink(link)
        os.remove(link)
        os.symlink(os.path.join(home.root, "gone.md"), link)
        home.write_json(os.path.join(home.plugin, "tested-versions.json"),
                        {"claude_code": ["2.1.287"]})
        home.write_json(os.path.join(home.root, ".claude", "settings.json"), {"disableAllHooks": True})
    with when("the user runs hub doctor and hub doctor --json"):
        text = home.step("doctor").stdout
        report = json.loads(home.step("doctor", "--json").stdout)
    with then("each problem is one line that says what to do"):
        problems = report["problems"]
        kinds = {problem["kind"] for problem in problems}
        assert {"broken_link", "hooks_disabled"} <= kinds and "untested_version" not in kinds
        for problem in problems:
            assert "\n" not in problem["text"] and problem["text"] in text
        assert link in text
    with and_("the untested version is a note, and the count the band shows leaves it out"):
        [note] = [line for line in report["part_lines"] if "is tested with Claude Code 2.1.287" in line["text"]]
        assert note["level"] == "note" and "not with 2.1.346" in note["text"]
        assert f"note: {note['text']}" in text
        warnings = [line for line in report["part_lines"] if line["level"] == "warning"]
        assert home.state_file("doctor-last.json")["failed"] == len(problems) + len(warnings)
    with and_("the text says hooks, slots and the band are quiet, while links, the switch skill and the web page still work"):
        line = [problem["text"] for problem in problems if problem["kind"] == "hooks_disabled"][0]
        for word in ("hooks", "slots", "band", "links", "switch skill", "web page"):
            assert word in line
    with and_("the doctor names what runs and the start text cost"):
        assert report["runs"] and "scout" in report["runs"]
        assert report["start_text"] == home.state_file("cost.json")["claude_code"]["total"]["start_text"]


def test_an_update_lists_new_behaviors_with_an_undo_and_new_parts_as_offers(home):
    with given("apply has seen a first plugin copy"):
        home.install()
        calls = home.record_claude()
    with when("a second copy with a new part and a new gate behavior is installed and hub update runs"):
        home.edit_manifest("demo_gate", lambda data: data["children"].append(
            {"id": "shouting", "default": "on", "privacy": "none", "does": "Stops a title in capitals."}))
        hello_part(home, "greeter")
        home.edit_manifest("greeter", lambda part: part.update(default="off"))
        result = home.step("update")
    with then("hub update asked Claude Code to update the plugin, then applied"):
        assert ["plugin", "update", "hub@hub"] in home.claude_calls()
        assert os.path.exists(calls)
        assert result.returncode == 0
    with and_("hub show prints one update line with the new behavior and its undo"):
        shown = home.step("show").stdout
        assert shown.count("demo_gate.shouting") >= 1
        assert 'say "turn off demo_gate.shouting"' in shown
    with and_("the strip lists the new part as an offer"):
        model = screen(home)
        update = strip_line(model, "update:demo_gate.shouting")
        assert buttons(update) == {"Turn off": ["off", "demo_gate.shouting"]}
        assert buttons(strip_line(model, "offer:greeter")) == {"Turn on": ["on", "greeter"], "No": ["no", "greeter"]}
    with when("the user turns the new behavior off"):
        home.step("off", "demo_gate.shouting")
    with then("its update line is gone"):
        assert "update:demo_gate.shouting" not in [line["id"] for line in screen(home)["strip"]]


def test_the_core_verbs_and_the_part_commands_are_listed_in_help(home):
    with given("hub is installed, with a part that names a command"):
        home.install()
        hello_part(home)
        home.step("apply")
    with when("the user runs hub --help"):
        listed = home.step("--help").stdout
    with then("it lists the core verbs and the part's command with what it does"):
        for verb in ("show", "screen", "on", "off", "set", "pin", "no", "undo", "apply", "doctor", "update",
                     "uninstall"):
            assert verb in listed
        assert "hello" in listed and "Prints hello" in listed


def mod_command(home, record):
    return home.run([sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"), "mod-command", "--json"],
                    stdin=json.dumps(record))


def clash_lines(home):
    return [problem["text"] for problem in json.loads(home.step("doctor", "--json").stdout)["problems"]
            if problem["kind"] == "command_clash"]


def test_when_claude_code_refuses_hub_the_doctor_names_the_clash_and_the_name_the_mod_took(home):
    with given("hub is installed, and the mod found that the user has a /hub of their own"):
        home.install()
        mod_command(home, {"used": "hub-flags", "refused": {"hub": "it is the user's /hub"}})
    with when("the user runs hub doctor"):
        lines = clash_lines(home)
    with then("one line names the clash, Claude Code's reason, the folder and the name the mod took"):
        assert len(lines) == 1
        assert "/hub" in lines[0] and "it is the user's /hub" in lines[0] and "/hub-flags" in lines[0]
        assert home.work in lines[0]
    with and_("the screen model holds the clash, so the mod can clear it later"):
        assert screen(home)["command_clash"]["used"] == "hub-flags"
    with and_("the record says the band has not drawn the clash line yet, so the next band shows it"):
        assert screen(home)["command_clash"]["shown"] is False
    with when("the band draws the line, and a later session finds the same clash"):
        mod_command(home, {"used": "hub-flags", "refused": {"hub": "it is the user's /hub"}, "shown": True})
        mod_command(home, {"used": "hub-flags", "refused": {"hub": "it is the user's /hub"}})
    with then("the record keeps the mark, so that session's band stays quiet, and the doctor still names it"):
        assert screen(home)["command_clash"]["shown"] is True
        assert len(clash_lines(home)) == 1 and "/hub-flags" in clash_lines(home)[0]
    with when("a session finds the clash with another reason"):
        mod_command(home, {"used": "hub-flags", "refused": {"hub": "it is the project's /hub"}})
    with then("the changed clash starts without the mark, so the band shows it again"):
        assert screen(home)["command_clash"]["shown"] is False
    with when("the fallback name is taken too"):
        mod_command(home, {"used": None, "refused": {"hub": "it is the user's /hub",
                                                    "hub-flags": "it is the user's /hub-flags"}})
    with then("the doctor line says hub has no slash command and points to /hub in Claude Code"):
        lines = clash_lines(home)
        assert len(lines) == 1 and "no slash command" in lines[0] and "then use /hub in Claude Code" in lines[0]
        assert "it is the user's /hub-flags" in lines[0]
    with when("a later session gets /hub again"):
        mod_command(home, {"used": "hub", "refused": {}})
    with then("the clash is gone from the doctor and the screen model"):
        assert clash_lines(home) == []
        assert screen(home)["command_clash"] is None


def test_mod_command_refuses_input_that_is_not_its_record(home):
    with given("hub is installed"):
        home.install()
    with when("mod-command gets text that is not the record"):
        bad = home.run([sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"), "mod-command", "--json"],
                       stdin="[1, 2]", check=False)
    with then("it exits 1, says what it takes, and writes nothing"):
        assert bad.returncode == 1 and "used" in bad.stderr
        assert screen(home)["command_clash"] is None
    with when("the shown mark is not true or false"):
        odd = home.run([sys.executable, os.path.join(home.plugin, "lib", "hub_switch.py"), "mod-command", "--json"],
                       stdin=json.dumps({"used": "hub-flags", "refused": {"hub": "taken"}, "shown": "yes"}), check=False)
    with then("it is refused the same way"):
        assert odd.returncode == 1 and "shown" in odd.stderr
        assert screen(home)["command_clash"] is None


def test_the_shipped_tested_versions_file_lists_the_recorded_claude_version():
    with open(os.path.join(PLUGIN, "tested-versions.json")) as handle:
        tested = json.load(handle)
    with open(os.path.join(FIXTURES, "claude_replay", "index.json")) as handle:
        index = json.load(handle)
    with open(os.path.join(FIXTURES, "claude_replay", index["--version"])) as handle:
        recorded = handle.read().split()[0]
    assert recorded in tested["claude_code"]


# The switch skill. In Claude Code /hub is the mod's command, and a skill named hub would
# block it (slice 0 fact 14), so the plugin's skill is switch.

CLAUDE_SKILL = os.path.join(PLUGIN, "skills", "switch", "SKILL.md")
COMMAND = re.compile(r"^python3 -I (\S+/lib/hub_switch\.py) <words>$", re.MULTILINE)


def skill_parts(text):
    """(front matter as a dict, body) of a SKILL.md."""
    assert text.startswith("---\n"), "a SKILL.md starts with front matter"
    head, _, body = text[4:].partition("\n---\n")
    return dict(line.split(": ", 1) for line in head.splitlines()), body


def run_skill_command(home, text, words):
    """Run the one command a skill's text names, with the user's words, as the model would."""
    found = COMMAND.findall(text)
    assert len(found) == 1, f"the skill names one command for hub's step, found {found}"
    return home.run(["python3", "-I", found[0], *words])


def test_the_hub_skill_is_named_switch_so_the_mods_hub_command_can_register():
    with given("the plugin's skills folder"):
        names = sorted(os.listdir(os.path.join(PLUGIN, "skills")))
    with then("no skill there is named hub, so the mod's /hub can register"):
        assert "hub" not in names
        for name in names:
            with open(os.path.join(PLUGIN, "skills", name, "SKILL.md")) as handle:
                assert skill_parts(handle.read())[0]["name"] == name != "hub"
    with and_("Claude may load the switch skill from plain words, and run its one command without a prompt"):
        with open(CLAUDE_SKILL) as handle:
            head, body = skill_parts(handle.read())
        assert "disable-model-invocation" not in head
        assert COMMAND.findall(body) == ["${CLAUDE_PLUGIN_ROOT}/lib/hub_switch.py"]
        assert head["allowed-tools"] == "Bash(python3 -I ${CLAUDE_PLUGIN_ROOT}/lib/hub_switch.py *)"


def test_the_command_the_switch_skill_names_changes_a_flag_and_prints_the_row(home):
    with given("hub is installed"):
        home.install()
        with open(CLAUDE_SKILL) as handle:
            claude_text = handle.read().replace("${CLAUDE_PLUGIN_ROOT}", home.plugin)
    with when('Claude Code runs its skill\'s command with the words "off demo_gate.dashes"'):
        done = run_skill_command(home, claude_text, ["off", DASHES])
    with then("hub.json holds the change, and hub's step printed the changed row"):
        assert home.settings()["flags"][DASHES] == {"by": "user", "value": "off"}
        assert DASHES in done.stdout and "off" in done.stdout.split(DASHES, 1)[1]
    with when('Claude Code runs the same command with the words "on demo_gate.dashes"'):
        done = run_skill_command(home, claude_text, ["on", DASHES])
    with then("the same hub.json changes back, because the skill starts the installed step"):
        assert home.settings()["flags"][DASHES]["value"] == "on"
        assert DASHES in done.stdout
    with and_("apply put no skill named hub in ~/.claude/skills"):
        assert not os.path.lexists(os.path.join(home.root, ".claude", "skills", "hub"))


# Flags of the dialog check, a nested one among them, as an older hub wrote them.
DIALOG_CHECK_FLAGS = {"question_check": "on", "question_check.context.question_min": 300,
                      "question_check.plain_names": "off"}


def test_an_install_that_set_the_dialog_check_loads_clean_and_a_thin_dialog_opens(home):
    with given("a settings file from an older hub that turned the dialog check on with its own values"):
        home.install()
        data = home.settings() if os.path.exists(home.user_file) else {"version": 1, "flags": {}}
        data.setdefault("flags", {}).update({name: {"by": "user", "value": value}
                                             for name, value in DIALOG_CHECK_FLAGS.items()})
        home.write_json(home.user_file, data)
    with then("the settings load, and neither the flag list nor the doctor names the check"):
        shown = home.show("--all")["flags"]
        assert not [name for name in shown if name.startswith("question_check")]
        assert "away_guard" in shown
        assert "question_check" not in home.step("doctor", check=False).stdout
    with and_("the check can not be turned on again"):
        refused = home.step("on", "question_check", check=False)
        assert refused.returncode == 1 and "no flag named" in refused.stderr
    with when("a chat opens a dialog with a two-word question and bare options"):
        thin = ask(home, [question("Ship it?", [{"label": "Yes", "description": ""},
                                                {"label": "No", "description": ""}])])
    with then("it opens with no refusal, no ask and no note, and hub records no signal for it"):
        assert thin.ran and not thin.refused and thin.reason == "" and thin.context == ""
        assert not thin.output.get("hookSpecificOutput", {}).get("permissionDecision")
        assert not [line for line in home.signals() if "question_check" in json.dumps(line)]
        assert home.errors() == ""
    with when("the user changes any value, so hub writes the settings file"):
        home.step("set", "tuner.tune.every_hours", "48")
    with then("the file holds the new value and no longer names the check"):
        flags = home.settings()["flags"]
        assert flags["tuner.tune.every_hours"]["value"] == 48
        assert not [name for name in flags if name.startswith("question_check")]

"""A click the driver could not confirm, and the size of a window read.

The driver sometimes sends a click and then cannot read back a stable AXSelected
change, so it answers the click as failed even when the window changed. hub then
reads the window again and says whether it changed, with the driver's words as a
note. hub asks the driver for each read's tree and its elements both, since only
the elements mark a password field. Once hub has checked them, the chat gets only
the form of the tree it asked for.

The outermost seam is the fake cua-driver in tests/fakes/cua_driver.py, as in
test_computer_control.py. With FAKE_CUA_CLICK_UNSTABLE set, it answers every click
in the driver's words for an unconfirmed click, and still counts the press, so
Calculator shows 5 after 2 + 3 =.
"""
import json

from steps import and_, given, then, when
from test_computer_control import (ADD, BLOCKS, CALCULATOR, EQUALS, PASSWORD_FIELDS, TEXTEDIT, TEXTEDIT_TARGET, THREE,
                                   TWO, assert_nothing_left, assert_refused, fake_driver, records, started_launcher,
                                   text)

DRIVER_WORDS = "did not produce a stable AXSelected transition"
SEND_BUTTONS = BLOCKS + "send_buttons"


def reads_sent(home):
    return [call["arguments"] for call in records(home, "calls.jsonl") if call["name"] == "get_window_state"]


def size(result):
    return len(json.dumps(result))


def test_a_click_the_driver_could_not_confirm_reads_as_done_when_the_window_changed(home):
    with given("hub is installed with cua-driver, which cannot confirm its clicks, the send block on, and the chat "
               "has read Calculator"):
        home.switch_on(SEND_BUTTONS, PASSWORD_FIELDS)
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_CLICK_UNSTABLE="1")
        assert not launcher.call("get_window_state", **CALCULATOR).get("isError")
    with when("the chat presses 2, which shows 2"):
        two = launcher.call("click", element_token=TWO, **CALCULATOR)
    with then("the click reads as done, with the rows that changed and the driver's words"):
        assert not two.get("isError"), two
        assert "The window changed, so the click probably worked" in text(two) and DRIVER_WORDS in text(two), text(two)
        assert 'AXStaticText = "\u200e2"' in text(two) and 'gone: AXStaticText = "\u200e0"' in text(two), text(two)
    with when("the chat presses + and 3 from the read hub made after 2, and + leaves the window as it was"):
        add = launcher.call("click", element_token=ADD, **CALCULATOR)
        launcher.call("click", element_token=THREE, **CALCULATOR)
    with then("+ still reads as failed, with the driver's words and hub's word that the window did not change"):
        assert add.get("isError") is True, add
        assert DRIVER_WORDS in text(add) and "did not change" in text(add), text(add)
    with and_("hub read the window again after each click, as text with its elements, by the click's pid and window"):
        again = reads_sent(home)[1:]
        assert again == [{**CALCULATOR, "include_screenshot": False, "tree_format": "both"}] * 3, again
    with when("the chat presses =, which shows 5"):
        changed = launcher.call("click", element_token=EQUALS, **CALCULATOR)
    with then("the click reads as done, names the rows that changed, keeps the driver's words and brings the new rows"):
        assert not changed.get("isError"), changed
        said = text(changed)
        assert "The window changed" in said and DRIVER_WORDS in said, said
        assert ('AXScrollArea (Last Expression) [id=StandardResultView actions=[scrollleftbypage,scrollrightbypage,'
                'scrollupbypage,scrolldownbypage] custom_actions=["Copy"]]; AXStaticText = "\u200e2\u200e+\u200e3"; '
                'AXStaticText = "\u200e5"; gone: AXStaticText = "\u200e3". hub read') in said, said
        assert "s00000004" in said
        assert changed["structuredContent"]["snapshot_id"] == "s00000004"
        assert changed["structuredContent"]["window_changed"] is True
        assert "elements" not in changed["structuredContent"]
    with and_("hub remembers the new read, so a click on one of its rows goes on to the driver"):
        calls_before = len(records(home, "calls.jsonl"))
        on_new_row = launcher.call("click", element_token="s00000004:23", **CALCULATOR)
        assert DRIVER_WORDS in text(on_new_row)
        assert records(home, "calls.jsonl")[calls_before]["name"] == "click"
        assert launcher.end() == 0
    with given("the chat has read a TextEdit window with a Send button"):
        launcher = started_launcher(home, FAKE_CUA_CLICK_UNSTABLE="1", FAKE_CUA_TEXTEDIT="made_up_rows")
        assert not launcher.call("get_window_state", **TEXTEDIT).get("isError")
        calls_before = len(records(home, "calls.jsonl"))
    with when("the chat presses Send, which the user's send block refuses"):
        send = launcher.call("click", element_token="s00000009:91", **TEXTEDIT)
    with then("the refusal is the same as before, and hub reads nothing again"):
        assert_refused(send, "sends or posts", "Send")
        assert DRIVER_WORDS not in text(send) and "changed" not in text(send)
        assert len(records(home, "calls.jsonl")) == calls_before
        assert launcher.end() == 0
        assert_nothing_left(home)


def assert_driver_answer_kept(result):
    """The driver's own answer to a click it could not confirm, with no word from hub on whether the window changed."""
    assert result.get("isError") is True, result
    assert DRIVER_WORDS in text(result), text(result)
    assert "changed" not in text(result) and "did not change" not in text(result), text(result)


def test_a_click_after_typing_from_the_same_read_keeps_the_driver_answer(home):
    with given("hub is installed with cua-driver, which cannot confirm its clicks, and the chat has read a TextEdit "
               "window with a field and a Send button"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_CLICK_UNSTABLE="1", FAKE_CUA_TEXTEDIT="made_up_rows")
        assert not launcher.call("get_window_state", **TEXTEDIT).get("isError")
    with when("the chat types into the field, then presses Send from the same read, and Send does nothing"):
        typed = launcher.call("type_text", element_token="s00000009:90", text="seed order", **TEXTEDIT)
        send = launcher.call("click", element_token="s00000009:91", **TEXTEDIT)
    with then("the typing went through, and Send keeps the driver's answer, since the typing changed the window too"):
        assert not typed.get("isError"), typed
        assert_driver_answer_kept(send)
    with and_("hub read nothing again"):
        assert len(reads_sent(home)) == 1, reads_sent(home)
    with when("the chat reads the window again and presses Send from that read"):
        launcher.call("get_window_state", **TEXTEDIT)
        send = launcher.call("click", element_token="s00000009:91", **TEXTEDIT)
    with then("hub checks the window again and says it did not change"):
        assert send.get("isError") is True and "did not change" in text(send), text(send)
        assert len(reads_sent(home)) == 3, reads_sent(home)
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_typing_or_keys_with_no_row_count_as_a_step_from_every_read_they_may_reach(home):
    with given("hub is installed with cua-driver, which cannot confirm its clicks, and the chat has read a TextEdit "
               "window with a text area and a Send button"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_CLICK_UNSTABLE="1", FAKE_CUA_TEXTEDIT="made_up_rows")
        assert not launcher.call("get_window_state", **TEXTEDIT).get("isError")
    with when("the chat types with no row, naming TextEdit by its pid alone, then presses Send from the same read, "
              "and Send does nothing"):
        typed = launcher.call("type_text", text="seed order", pid=TEXTEDIT["pid"])
        send = launcher.call("click", element_token="s00000009:91", **TEXTEDIT)
    with then("the typing went into the text area, and Send keeps the driver's answer, since the typed text changed "
              "the window too"):
        assert not typed.get("isError"), typed
        assert_driver_answer_kept(send)
        assert len(reads_sent(home)) == 1, reads_sent(home)
    with when("the chat reads the window again, presses a key with its pid and the window in its target, then "
              "presses Send from that read"):
        launcher.call("get_window_state", **TEXTEDIT)
        key = launcher.call("press_key", key="return", pid=TEXTEDIT["pid"], target=TEXTEDIT_TARGET)
        send = launcher.call("click", element_token="s00000009:91", **TEXTEDIT)
    with then("the key went through, and Send keeps the driver's answer"):
        assert not key.get("isError"), key
        assert_driver_answer_kept(send)
    with when("the chat reads the window again, sends a key combination that names no app, then presses Send from "
              "that read"):
        launcher.call("get_window_state", **TEXTEDIT)
        launcher.call("hotkey", keys=["cmd", "v"], target={"kind": "desktop", "display_id": "primary"})
        send = launcher.call("click", element_token="s00000009:91", **TEXTEDIT)
    with then("Send keeps the driver's answer, since a step with no pid may reach any window"):
        assert_driver_answer_kept(send)
    with and_("hub read nothing again, so the only reads are the chat's own three"):
        assert len(reads_sent(home)) == 3, reads_sent(home)
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_a_click_hub_cannot_check_keeps_the_driver_answer(home):
    with given("hub is installed with cua-driver, which cannot confirm its clicks, and the chat has read Calculator "
               "with a picture"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_CLICK_UNSTABLE="1", FAKE_CUA_TEXTEDIT="made_up_rows,closed")
        assert not launcher.call("get_window_state", include_screenshot=True, **CALCULATOR).get("isError")
    with when("the chat clicks a point of the window"):
        at_point = launcher.call("click", x=120, y=80, **CALCULATOR)
    with then("the click keeps the driver's answer, and hub reads nothing again, since a text read would take away "
              "the picture the next click by position needs"):
        assert_driver_answer_kept(at_point)
        assert len(reads_sent(home)) == 1, reads_sent(home)
    with when("the chat clicks another point"):
        again = launcher.call("click", x=140, y=80, **CALCULATOR)
    with then("the driver still has the picture, so the click goes to it and keeps its answer"):
        assert_driver_answer_kept(again)
        assert "screenshot_context_missing" not in json.dumps(again)
    with when("the chat presses Send in a TextEdit window hub never read"):
        unread = launcher.call("click", element_token="s00000009:91", **TEXTEDIT)
    with then("the click keeps the driver's answer, and hub reads nothing again, since it has no read to compare"):
        assert_driver_answer_kept(unread)
        assert len(reads_sent(home)) == 1, reads_sent(home)
    with when("the chat reads TextEdit, then presses Send, which closes the window, so hub's read again fails"):
        assert not launcher.call("get_window_state", **TEXTEDIT).get("isError")
        send = launcher.call("click", element_token="s00000009:91", **TEXTEDIT)
    with then("the chat sees the driver's failed answer, with nothing from hub's failed read"):
        assert_driver_answer_kept(send)
        assert "not a live window" not in text(send), text(send)
        assert len(reads_sent(home)) == 3, reads_sent(home)
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_a_second_click_from_the_same_read_keeps_the_driver_answer(home):
    with given("hub is installed with cua-driver, which confirms 2 but cannot confirm +, and the chat has read "
               "Calculator"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_CLICK_UNSTABLE="Add")
        assert not launcher.call("get_window_state", **CALCULATOR).get("isError")
    with when("the chat presses 2, which shows 2, then + from the same read, and + does nothing"):
        two = launcher.call("click", element_token=TWO, **CALCULATOR)
        add = launcher.call("click", element_token=ADD, **CALCULATOR)
    with then("2 reads as done, and + keeps the driver's answer, since 2 changed the window too"):
        assert not two.get("isError"), two
        assert_driver_answer_kept(add)
    with and_("hub read nothing again"):
        assert len(reads_sent(home)) == 1, reads_sent(home)
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_a_click_from_a_part_read_keeps_the_driver_answer_and_a_full_read_is_read_again_in_full(home):
    with given("hub is installed with cua-driver, which cannot confirm its clicks, and the chat has read TextEdit "
               "with a query, which brings only some rows"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_CLICK_UNSTABLE="1", FAKE_CUA_TEXTEDIT="query,read")
        part = launcher.call("get_window_state", query="Untitled", **TEXTEDIT)
        assert part["structuredContent"]["snapshot_id"] == "s0000000a", part
    with when("the chat presses a row of that read"):
        click = launcher.call("click", element_token="s0000000a:10", **TEXTEDIT)
    with then("the click keeps the driver's answer, since a whole read again would differ from the part read anyway"):
        assert_driver_answer_kept(click)
        assert len(reads_sent(home)) == 1, reads_sent(home)
    with when("the chat reads the window in full, then presses a row of that read"):
        full = launcher.call("get_window_state", full_output=True, **TEXTEDIT)
        snapshot = full["structuredContent"]["snapshot_id"]
        click = launcher.call("click", element_token=f"{snapshot}:10", **TEXTEDIT)
    with then("hub reads the window again in full too, and says it did not change"):
        assert reads_sent(home)[-1] == {**TEXTEDIT, "include_screenshot": False, "tree_format": "both",
                                        "full_output": True}, reads_sent(home)
        assert click.get("isError") is True and "did not change" in text(click), text(click)
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_a_click_that_changed_only_a_clock_row_probably_did_nothing(home):
    with given("hub is installed with cua-driver, which cannot confirm its clicks, and the chat has read Calculator, "
               "which shows a clock"):
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_CLICK_UNSTABLE="1", FAKE_CUA_CLOCK="1")
        assert not launcher.call("get_window_state", **CALCULATOR).get("isError")
    with when("the chat presses +, which changes nothing, while the clock moves on"):
        add = launcher.call("click", element_token=ADD, **CALCULATOR)
    with then("the click still reads as failed, and hub says it probably did nothing and names the clock row"):
        assert add.get("isError") is True, add
        said = text(add)
        assert "probably did nothing" in said and 'AXStaticText = "10:02"' in said and DRIVER_WORDS in said, said
        assert add["structuredContent"]["window_changed"] is False, add["structuredContent"]
    with when("the chat presses 2, which shows 2, while the clock moves on"):
        two = launcher.call("click", element_token=TWO, **CALCULATOR)
    with then("the click reads as done, and hub names the display row as the change, not the clock"):
        assert not two.get("isError"), two
        said = text(two)
        assert "The window changed" in said and 'AXStaticText = "\u200e2"' in said, said
        claim = said.split("hub read the window again")[0]
        assert "probably did nothing" not in claim and "10:03" not in claim, said
        assert two["structuredContent"]["window_changed"] is True
        assert launcher.end() == 0
        assert_nothing_left(home)


def test_a_window_read_reaches_the_chat_in_the_one_tree_form_it_asked_for(home):
    with given("hub is installed with cua-driver and the password block on"):
        home.switch_on(PASSWORD_FIELDS)
        home.install()
        fake_driver(home)
        launcher = started_launcher(home, FAKE_CUA_TEXTEDIT="secure_field")
    with when("the chat reads Calculator with no tree_format, then as markdown, elements and both, and in full"):
        plain = launcher.call("get_window_state", **CALCULATOR)
        markdown = launcher.call("get_window_state", tree_format="markdown", **CALCULATOR)
        elements = launcher.call("get_window_state", tree_format="elements", **CALCULATOR)
        both = launcher.call("get_window_state", tree_format="both", **CALCULATOR)
        full = launcher.call("get_window_state", full_output=True, **CALCULATOR)
    with then("hub still asks the driver for the tree and the elements every time"):
        assert all(sent["tree_format"] == "both" for sent in reads_sent(home)), reads_sent(home)
    with and_("a read that asks for no form, or for markdown, comes back with the tree and no elements"):
        for result in (plain, markdown):
            content = result["structuredContent"]
            assert "elements" not in content and "AXButton" in content["tree_markdown"], content.keys()
            assert content["tree_format"] == "markdown"
    with and_("a read for the elements comes back with the elements and no tree"):
        assert "tree_markdown" not in elements["structuredContent"] and elements["structuredContent"]["elements"]
    with and_("a read for both, or in full, comes back with both"):
        for result in (both, full):
            assert result["structuredContent"]["elements"] and result["structuredContent"]["tree_markdown"]
    with and_("the plain read is smaller than the read with both forms"):
        assert size(plain) < size(both), (size(plain), size(both))
    with when("the chat reads TextEdit, whose field row 11 is a password field only by its element's subrole, then "
              "types into it"):
        read = launcher.call("get_window_state", **TEXTEDIT)
        calls_before = len(records(home, "calls.jsonl"))
        typed = launcher.call("type_text", element_token="s0000000c:11", text="seed order")
    with then("the chat's read has no elements, yet hub used them and refuses the typing as a password field"):
        assert "elements" not in read["structuredContent"]
        assert_refused(typed, "password")
        assert len(records(home, "calls.jsonl")) == calls_before
        assert launcher.end() == 0
        assert_nothing_left(home)

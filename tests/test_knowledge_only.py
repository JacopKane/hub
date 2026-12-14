"""knowledge_only: a prompt that only shares material gets a reminder to explain, not act."""
import time

from dialogs import prompt
from steps import and_, given, then, when

PASTE = "<pasted_content>" + "The release moves to Thursday. " * 20 + "</pasted_content>"


def test_a_pasted_page_with_no_ask_gets_a_reminder_to_explain_not_act(home):
    with given("knowledge_only is on"):
        home.install()
        home.step("on", "knowledge_only")

    with when("Alex's prompt is mostly a pasted block, a link, or an image with \"fyi\""):
        pasted = prompt(home, "see " + PASTE)
        link = prompt(home, "https://example.com/release-notes")
        image = prompt(home, "fyi [Image #1]")
        marker = prompt(home, "btw the docs page moved, update your notes")
    with then("each prompt carries the reminder"):
        for result in (pasted, link, image, marker):
            assert "explain" in result.context.lower() and "knowledge_only" in result.context

    with when("Alex types an ask about the same page"):
        result = prompt(home, "Update the docs page from this: https://example.com/release-notes")
    with then("no reminder is added"):
        assert not result.context

    with when("Alex types other asks with a link, at the start of a sentence, after a lead-in or before it or that"):
        asks = {text: prompt(home, text).context for text in (
            "install this https://example.com/tool", "Open https://example.com/tool", "Deploy the app https://example.com/tool",
            "https://example.com/tool please deploy", "ok, use it https://example.com/tool",
            "Looks good. Publish https://example.com/post", "https://example.com/pr/4 go ahead", "yes do it https://example.com/pr/4",
            "can you open https://example.com/tool", "read and then close https://example.com/pr/4")}
    with then("none gets the reminder"):
        assert not any(asks.values()), asks
    with when("Alex shares articles whose titles hold the same words"):
        titles = {text: prompt(home, text).context for text in (
            "How we deploy on Fridays https://example.com/a", "Why people stop reading https://example.com/b",
            "Open source in numbers https://example.com/c", "Use cases for small models https://example.com/d",
            "Use Claude Code better, 10 tips https://example.com/g", "Open letter to AI labs https://example.com/h",
            "Nice read, post about agents https://example.com/i", "A reply to the critics https://example.com/e", "The app store set new rules https://example.com/f")}
    with then("each one still gets it"):
        assert all(titles.values()), titles

    with when("the prompt comes from the harness, another session or a slash command"):
        results = [prompt(home, "<task-notification>https://example.com/run/7</task-notification>"),
                   prompt(home, "Another Claude session sent a message: https://example.com/pr/4"),
                   prompt(home, "[Cross-session idle notice] WEB is idle: https://example.com/pr/4"),
                   prompt(home, "[Cross-session delivery notice] WEB missed https://example.com/pr/4"),
                   prompt(home, "/review https://example.com/pr/4")]
    with then("no reminder is added"):
        assert not any(result.context for result in results)

    with when("the user takes \"btw\" off the marker list"):
        home.step("set", "knowledge_only.detect_shared_material.markers", "fyi", "side info", "just notifying")
        result = prompt(home, "btw the docs page moved, update your notes")
    with then("an ask with that word gets no reminder"):
        assert not result.context
    with and_("a marker still on the list works"):
        assert prompt(home, "side info: the docs page moved").context

    with when("the user turns the reminder off"):
        home.step("off", "knowledge_only.reminder")
        result = prompt(home, "https://example.com/release-notes")
    with then("nothing is added"):
        assert not result.context


def test_thousands_of_blank_lines_in_a_prompt_do_not_hold_it_up(home):
    with given("knowledge_only is on"):
        home.install()
        home.step("on", "knowledge_only")
    for gap in ("\n" * 20000, " \t\r\n" * 5000):
        with when("Alex shares a link behind thousands of blank lines, and asks for a deploy the same way"):
            start = time.monotonic()
            shared = prompt(home, "see" + gap + "https://example.com/release-notes")
            asked = prompt(home, "https://example.com/app" + gap + "deploy the app")
            took = time.monotonic() - start
        with then("both get their answer at once, and it is the same as with one line break"):
            assert took < 10, took
            assert "knowledge_only" in shared.context and not asked.context

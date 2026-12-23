"""The roadmap as plain sentences, through the board step.

When the user asks to see all steps, the coordinator shows plain lines. "Needs you" comes first and lists every
question that counts now, in its own text. Then every open step follows under "No date yet". Each line opens with
what the user waits for and then says what the user sees, from the step's `--sees`. Chats are real stand-in
processes with invented names, LOBBY is the coordinator, sam is the user, and at() sets the clock in December.
"""
import json
import os
import time

import pytest

from chats import SESSIONS, Chats
from steps import and_, given, then, when

HOUR = 3600
DAY = 86400
DEC_21 = 1_797_843_600  # 09:00 UTC on 21 Dec 2026
DEC_23 = DEC_21 + 2 * DAY
EVENING = DEC_23 + 11 * HOUR  # 20:00 UTC on 23 Dec 2026
NEEDS_YOU = "Needs you"
NO_DATE = "No date yet"
HEADS = (NEEDS_YOU, NO_DATE)
FOR_LOBBY = "For LOBBY only, not for the user."
SIGNS = ("↓", "→", "●", "○", "▶", "✓", "`")
OLD_WORDS = ("When this step is done", "more steps", "your turn", "check the line under it", "is looking at it",
             "is checking with", " said")


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def at(home, moment):
    home.env["HUB_NOW"] = str(moment)
    home.env["HUB_TEST_NOW"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


def start(home, chats, *names, moment=DEC_23, lobby="LOBBY"):
    """The coordinator chat runs as LOBBY's session, under the name lobby."""
    home.env["TZ"] = "UTC"
    home.install()
    home.step("on", "coordinator")
    home.step("set", "coordinator.name", lobby)
    home.step("on", "chat_board")
    at(home, moment)
    return [chats.start(name, title=lobby if name == "LOBBY" else name, live=True, commands=True)
            for name in ("LOBBY", *names)]


def task(home, chat, *args, check=True):
    """`board task` as the chat's own child. Returns what it printed, or (code, errors) without check."""
    code, out, err = chat.run(["env", "TZ=UTC", f"HUB_NOW={home.env['HUB_NOW']}", "python3",
                               os.path.join(home.plugin, "lib", "hub_switch.py"), "board", "task", *args])
    assert not check or code == 0, out + err
    return out if check else (code, err)


def ask(home, chat, name, *labels, question=None, extra=()):
    pairs = [part for label in labels for part in ("--option", label, "it goes on")]
    return task(home, chat, "ask", name, "--question", question or f"May {name} go on?", *pairs, *extra)


def ledger_file(home, name):
    return os.path.join(home.state, "board", "tasks", SESSIONS.get(name, name) + ".json")


def ledger(home, name):
    with open(ledger_file(home, name), encoding="utf-8") as handle:
        return json.load(handle)


def row(home, chat, name):
    """The chat's newest row of that name, since a question asked again after its answer gets a new row."""
    return [entry for entry in ledger(home, chat)["tasks"] if entry["text"] == name][-1]


def rewrite(home, name, change):
    data = ledger(home, name)
    with open(ledger_file(home, name), "w", encoding="utf-8") as handle:
        json.dump(dict(data, tasks=[entry for entry in map(change, data["tasks"]) if entry]), handle)


def band(home):
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from hub import board; "
            "print([row['line'] for row in (board.band_tasks(board.load()) or {'rows': []})['rows']])")
    return home.run(["python3", "-I", "-c", code, os.path.join(home.plugin, "lib")]).stdout


def typed(chats, words):
    return chats.send("LOBBY", "UserPromptSubmit", prompt=words).context


def all_steps(home):
    """What `board roadmap --all` prints when the user says "show all steps"."""
    return home.step("board", "roadmap", "--all").stdout.rstrip("\n")


def for_user(shown):
    """The view without the coordinator's own line under it."""
    return [line for line in shown.splitlines() if FOR_LOBBY not in line]


def lobby_line(shown):
    found = [line for line in shown.splitlines() if FOR_LOBBY in line]
    return found[0] if found else ""


def section(shown, head):
    """The lines under one heading, up to the next heading."""
    found, inside = [], False
    for line in for_user(shown):
        bare = line.strip().strip("*#:").strip()
        if bare in HEADS:
            inside = bare == head
        elif inside and line.strip():
            found.append(line)
    return found


def questions(shown):
    """Each entry under Needs you, its dash line joined with the lines that follow it."""
    entries = []
    for line in section(shown, NEEDS_YOU):
        if line.startswith("- ") or not entries:
            entries.append(line.strip())
        else:
            entries[-1] += " " + line.strip()
    return [" ".join(entry.split()) for entry in entries]


def question(shown, text):
    """The one Needs you entry that holds this question text, checked to open with the text."""
    found = [entry for entry in questions(shown) if text in entry]
    assert len(found) == 1, shown
    assert found[0].index(text) < found[0].index("Asked"), shown
    return found[0]


def nothing_needs_you(shown):
    """Needs you says so in its own words, and lists no question."""
    return "Nothing needs you right now." in shown and all(
        entry.lstrip("- ") == "Nothing needs you right now." for entry in questions(shown))


def plain(shown, *names):
    """No line holds a sign, an old word or one of these row names."""
    text = "\n".join(for_user(shown))
    assert not any(sign in text for sign in SIGNS), shown
    assert not any(word in text for word in OLD_WORDS), shown
    assert not any(name in text for name in names), shown


def test_a_job_over_two_chats_reads_as_plain_steps_with_every_open_question_first(home, chats):
    with given("on 21 Dec GARDEN asks about the bed, and on 23 Dec it runs the water plan with SHED behind it"):
        lobby, garden, shed = start(home, chats, "GARDEN", "SHED", moment=DEC_21)
        ask(home, garden, "bed size", "small bed", "big bed", question="How big should the new bed be?",
            extra=("--sees", "the bed plan"))
        at(home, DEC_23)
        task(home, garden, "now", "water plan", "--sees", "the new water plan")
        ask(home, shed, "seed order", "order now", "wait for the sale", question="Should we get the seeds today?",
            extra=("--after", "GARDEN: water plan", "--sees", "the seed order"))
        task(home, shed, "add", "plant seeds", "--after", "YOU: seed order", "--sees", "the planting dates")
    with when("sam asks for all steps"):
        shown = all_steps(home)
    with then("the question of 21 Dec comes first, and each step reads as a plain sentence under No date yet"):
        plain(shown, "bed size", "seed order", "plant seeds")
        assert "the seed order" not in shown and "Should we get the seeds today?" not in shown, shown
        entry = question(shown, "How big should the new bed be?")
        assert "Asked on 21 Dec. When you answer, you see the bed plan." in entry, shown
        assert "GARDEN" not in entry and len(questions(shown)) == 1, shown
        assert sorted(section(shown, NO_DATE)) == ["- LOBBY asks you once you see the new water plan. "
                                                   "Then you see the planting dates.",
                                                   "- Next, you see the new water plan. GARDEN is working on it now."], shown
    with and_("the band counts the same questions"):
        assert "bed size" in band(home) and "seed order" not in band(home)
    with when("GARDEN ends the water plan and sam answers the bed question"):
        at(home, DEC_23 + HOUR)
        task(home, garden, "done", "water plan")
        typed(chats, "bed size: big bed")
        shown = all_steps(home)
    with then("the seed question needs sam, with what the planting step brings, and the step shows only there"):
        plain(shown, "bed size", "seed order", "plant seeds")
        entry = question(shown, "Should we get the seeds today?")
        assert "Asked today. When you answer, you see the planting dates." in entry, shown
        assert "the seed order" not in shown and "the bed plan" not in shown, shown
        assert len(questions(shown)) == 1 and not any("the planting dates" in line
                                                     for line in section(shown, NO_DATE)), shown
        assert "seed order" in band(home) and "bed size" not in band(home)
    with when("sam types the label, and 40 more open rows join, some linked and some not"):
        typed(chats, "order now")
        for number in range(20):
            task(home, garden, "add", f"compost turn {number}", "--sees", f"the turned heap {number}")
            after = ("--after", f"GARDEN: compost turn {number}") if number % 2 else ()
            task(home, shed, "add", f"frost check {number}", *after, "--sees", f"the frost report {number}")
        shown = all_steps(home)
    with then("only the seed question is answered, the planting step can start, and every open row shows"):
        assert row(home, "SHED", "seed order")["state"] == "answered"
        assert row(home, "SHED", "plant seeds")["state"] != "answered"
        assert nothing_needs_you(shown), shown
        steps = section(shown, NO_DATE)
        assert "- Next, you see the planting dates. SHED can start it now." in steps, shown
        assert all(any(f"the turned heap {number}" in line for line in steps) and
                   any(f"the frost report {number}." in line for line in steps) for number in range(20)), shown
        plain(shown, "plant seeds", "compost turn", "frost check")


def test_an_old_wait_reads_as_a_sentence_and_claims_no_action(home, chats):
    with given("GARDEN's roof step has waited for the roofer for two days, and SHED has a step with no text"):
        lobby, garden, shed = start(home, chats, "GARDEN", "SHED", moment=DEC_21)
        task(home, garden, "add", "shed roof", "--waits-for", "the roofer", "--sees", "the new roof")
        task(home, shed, "add", "seed tray")
        at(home, DEC_23)
    with when("sam asks for all steps"):
        shown = all_steps(home)
    with then("the wait opens its line and claims no action"):
        steps = section(shown, NO_DATE)
        assert "- Waits for: the roofer. Then you see the new roof. No date yet." in steps, shown
        plain(shown, "shed roof", "seed tray")
    with and_("the step with no text reads as undescribed, and only LOBBY's own line names it"):
        assert "- Next, SHED goes on with a step it has not described yet. SHED can start it now." in steps, shown
        line = lobby_line(shown)
        assert "SHED" in line and "seed tray" in line and "shed roof" not in line, shown


def test_a_row_asked_again_added_again_reopened_or_answered_keeps_its_text(home, chats):
    with given("SHED asks about the seed order with what sam sees"):
        lobby, shed = start(home, chats, "SHED")
        ask(home, shed, "seed order", "order now", "wait for the sale", question="Should we buy the seeds today?",
            extra=("--sees", "the seed order"))
    with when("sam answers, and SHED asks it again with no text"):
        typed(chats, "seed order: order now")
        answered = dict(row(home, "SHED", "seed order"))
        ask(home, shed, "seed order", "order now", "wait for the sale", question="Should we buy the seeds today?")
    with then("the answer and the new ask each keep the old text"):
        assert answered["state"] == "answered" and answered["sees"] == "the seed order"
        assert row(home, "SHED", "seed order")["sees"] == "the seed order"
    with when("sam answers, SHED asks it again with new text, and adds the planting step twice with new text"):
        typed(chats, "seed order: order now")
        ask(home, shed, "seed order", "order now", "wait for the sale", question="Should we buy the seeds today?",
            extra=("--sees", "the spring seed order"))
        task(home, shed, "add", "plant seeds", "--after", "YOU: seed order", "--sees", "the planting dates")
        task(home, shed, "add", "plant seeds", "--sees", "the planting dates for May")
    with then("each new text replaces the old one, and the link stays"):
        assert row(home, "SHED", "seed order")["sees"] == "the spring seed order"
        assert row(home, "SHED", "plant seeds")["sees"] == "the planting dates for May"
    with when("sam answers and LOBBY reopens the question"):
        typed(chats, "seed order: order now")
        answered = dict(row(home, "SHED", "seed order"))
        task(home, lobby, "reopen", "seed order", "--chat", "SHED")
        shown = all_steps(home)
    with then("the text is still on the row, and Needs you reads it from the step that waits on the question"):
        assert answered["state"] == "answered" and answered["sees"] == "the spring seed order"
        assert row(home, "SHED", "seed order")["state"] != "answered"
        assert row(home, "SHED", "seed order")["sees"] == "the spring seed order"
        entry = question(shown, "Should we buy the seeds today?")
        assert "Asked today. When you answer, you see the planting dates for May." in entry, shown


def test_anything_that_waits_on_sam_stands_under_needs_you(home, chats):
    with given("GARDEN's pond test waits for sam's code as text, and SHED's order waits for its login question"):
        lobby, garden, shed = start(home, chats, "GARDEN", "SHED")
        task(home, garden, "add", "pond test", "--waits-for", "sam's sign-in code", "--sees", "the pond test results")
        ask(home, shed, "shop login", "signed in", question="Please sign in to the seed shop at example.com.")
        task(home, shed, "add", "order seeds", "--after", "YOU: shop login")
    with when("sam asks for all steps"):
        shown = all_steps(home)
    with then("the login question needs sam, its step shows only there, and the text wait stays a step"):
        assert question(shown, "Please sign in to the seed shop at example.com.")
        assert len(questions(shown)) == 1 and "the pond test results" not in " ".join(questions(shown)), shown
        steps = section(shown, NO_DATE)
        assert steps == ["- Waits for: sam's sign-in code. Then you see the pond test results. No date yet."], shown
        assert "shop login" in band(home) and "pond" not in band(home)
        plain(shown, "shop login", "order seeds")
    with when("LOBBY moves the wait into a question on GARDEN's ledger and links the step to it"):
        ask(home, lobby, "pond code", "code typed", question="Please type the sign-in code for the pond sensor.",
            extra=("--chat", "GARDEN"))
        task(home, lobby, "add", "pond test", "--chat", "GARDEN", "--after", "YOU: pond code", "--waits-for", "none")
        shown = all_steps(home)
    with then("both questions need sam, the band counts two, and the pond test shows only under Needs you"):
        entry = question(shown, "Please type the sign-in code for the pond sensor.")
        assert "When you answer, you see the pond test results." in entry, shown
        assert question(shown, "Please sign in to the seed shop at example.com.") and len(questions(shown)) == 2
        assert section(shown, NO_DATE) == [], shown
        assert "pond code" in band(home) and "shop login" in band(home)
    with when("sam types the label"):
        typed(chats, "code typed")
        shown = all_steps(home)
    with then("only the pond question is answered, and the pond test can start"):
        assert row(home, "GARDEN", "pond code")["state"] == "answered"
        assert row(home, "SHED", "shop login")["state"] != "answered"
        assert section(shown, NO_DATE) == ["- Next, you see the pond test results. GARDEN can start it now."], shown


def test_a_free_row_with_nothing_after_it_shows_and_only_the_view_widens(home, chats):
    with given("GARDEN's free path step, SHED's row put aside, and SHED's tray after GARDEN's water plan"):
        lobby, garden, shed = start(home, chats, "GARDEN", "SHED")
        task(home, garden, "add", "weed paths", "--sees", "the clear paths")
        task(home, shed, "later", "paint door")
        task(home, garden, "now", "water plan", "--sees", "the new water plan")
        task(home, shed, "add", "seed tray", "--after", "GARDEN: water plan", "--sees", "the new seed tray")
    with when("sam asks for all steps"):
        shown = all_steps(home)
    with then("the free row and the row put aside each read as a sentence"):
        steps = section(shown, NO_DATE)
        assert "- Next, you see the clear paths. GARDEN can start it now." in steps, shown
        assert "- Later, SHED goes on with a step it has not described yet. SHED put it aside for now." in steps, shown
        assert "- After you see the new water plan, you see the new seed tray." in steps, shown
        plain(shown, "weed paths", "paint door")
    with when("SHED's row put aside also waits for something outside the board"):
        task(home, shed, "later", "paint door", "--sees", "the painted door", "--waits-for", "the paint")
        shown = all_steps(home)
    with then("it still reads as put aside, with the outside wait after it"):
        assert ("- Later, you see the painted door. SHED put it aside for now. Also waits for: the paint. "
                "No date yet.") in section(shown, NO_DATE), shown
        plain(shown, "paint door")
    with when("GARDEN ends the path step and then the water plan, and sam types in LOBBY"):
        typed(chats, "status")
        at(home, DEC_23 + HOUR)
        task(home, garden, "done", "weed paths")
        task(home, garden, "done", "water plan")
        news = typed(chats, "status")
    with then("the news tells of the water plan and the tray, as today, but not of the free path step"):
        assert "water plan" in news and "seed tray" in news and "weed paths" not in news, news
    with given("GARDEN's open path step, and SHED's edge step after it"):
        task(home, garden, "add", "lay paths", "--sees", "the laid paths")
        task(home, shed, "add", "edge paths", "--after", "GARDEN: lay paths", "--sees", "the path edges")
    with when("GARDEN's chat ends and sam asks for all steps"):
        garden.end()
        shown = all_steps(home)
    with then("the ended chat's step leaves the view, and the step after it names no text of it"):
        assert "the laid paths" not in shown, shown
        assert "- After an earlier step of GARDEN is done, you see the path edges." in section(shown, NO_DATE), shown


def test_a_put_off_or_held_question_never_reads_as_waiting_for_sam_now(home, chats):
    with given("LOBBY puts off the bed question to 22:00, and SHED holds questions behind its own steps"):
        lobby, shed = start(home, chats, "SHED", moment=EVENING - HOUR)
        ask(home, lobby, "bed time", "going to bed", question="Tell me when you go to bed.")
        task(home, lobby, "defer", "bed time", "--until", "2026-12-23 22:00")
        task(home, lobby, "add", "restart mac", "--after", "YOU: bed time", "--sees", "a restarted Mac in the morning")
        task(home, shed, "add", "seed tray", "--sees", "the new seed tray")
        ask(home, shed, "tray size", "small tray", "big tray", question="Which tray size fits the shelf?",
            extra=("--after", "SHED: seed tray", "--sees", "the right tray size"))
        task(home, shed, "add", "pot shelf")
        ask(home, shed, "pot size", "small pots", "big pots", question="Which pots should we buy?",
            extra=("--after", "SHED: pot shelf", "--sees", "the right pot size"))
        ask(home, shed, "lid size", "small lids", "big lids", question="Which lids should we buy?",
            extra=("--waits-for", "the lid catalogue", "--sees", "the right lid size"))
        ask(home, shed, "bag size", "small bags", "big bags", question="Which bags should we buy?",
            extra=("--after", "SHED: seed tray", "--after", "SHED: pot shelf", "--sees", "the right bag size"))
        ask(home, lobby, "seed shop", "shop open", question="Tell me when the seed shop opens.")
        task(home, lobby, "defer", "seed shop", "--until", "2026-12-24 22:00")
        task(home, lobby, "add", "buy seeds", "--after", "YOU: seed shop", "--sees", "the seed bags")
    with when("sam asks for all steps at 20:00"):
        at(home, EVENING)
        shown = all_steps(home)
    with then("no question needs sam yet, and each held or put-off question names LOBBY and when it asks"):
        assert nothing_needs_you(shown), shown
        assert not any(name in band(home) for name in ("bed time", "tray size", "pot size", "seed shop"))
        steps = section(shown, NO_DATE)
        for line in ("LOBBY asks you from 22:00. Then you see a restarted Mac in the morning.",
                     "LOBBY asks you once you see the new seed tray. Then you see the right tray size.",
                     "LOBBY asks you after an earlier step of SHED is done. Then you see the right pot size.",
                     "LOBBY asks you once this is done: the lid catalogue. Then you see the right lid size.",
                     "LOBBY asks you after 2 earlier steps are done. Then you see the right bag size.",
                     "LOBBY asks you from 22:00 on 24 Dec. Then you see the seed bags."):
            assert f"- {line}" in steps, (line, shown)
        text = "\n".join(for_user(shown))
        assert not any(words in text for words in ("after you say", "after your answer", "at 22:00")), shown
        assert "Which tray size fits the shelf?" not in text and "Tell me when you go to bed." not in text, shown
        plain(shown, "bed time", "restart mac", "pot shelf", "seed shop", "buy seeds")
    with when("SHED adds a tray order after the tray question in its own turn"):
        task(home, shed, "add", "order tray", "--after", "YOU: tray size", "--sees", "the tray order")
        shown = all_steps(home)
    with then("the tray question loses its own line, and the order reads with the same opening"):
        steps = section(shown, NO_DATE)
        assert "- LOBBY asks you once you see the new seed tray. Then you see the tray order." in steps, shown
        assert not any("the right tray size" in line for line in steps), shown
    with when("sam types at 22:05"):
        at(home, EVENING + 2 * HOUR + 5 * 60)
        typed(chats, "good evening")
        shown = all_steps(home)
    with then("the bed question needs sam now, and the restart shows only there"):
        entry = question(shown, "Tell me when you go to bed.")
        assert "When you answer, you see a restarted Mac in the morning." in entry, shown
        assert "bed time" in band(home) and "seed shop" not in band(home)
        assert not any("a restarted Mac in the morning" in line for line in section(shown, NO_DATE)), shown
        assert "- LOBBY asks you from 22:00 on 24 Dec. Then you see the seed bags." in section(shown, NO_DATE)


def test_lobbys_own_step_with_an_outside_wait_shows_even_with_no_text(home, chats):
    with given("LOBBY's own step has waited for the pump report for an hour, with no text"):
        (lobby,) = start(home, chats, moment=DEC_23 - HOUR)
        task(home, lobby, "add", "pump report", "--waits-for", "the pump report")
        at(home, DEC_23)
    with when("sam asks for all steps"):
        shown = all_steps(home)
    with then("the wait opens its line, and LOBBY's own line does not name the step"):
        line = "- Waits for: the pump report. Then LOBBY goes on with a step it has not described yet. No date yet."
        assert section(shown, NO_DATE) == [line], shown
        assert "pump report" not in lobby_line(shown), shown
    with when("two days pass"):
        at(home, DEC_23 + 2 * DAY)
        later = all_steps(home)
    with then("the line stays the same and claims no action"):
        assert section(later, NO_DATE) == [line], later
        plain(later)
    with when("LOBBY gives the step its text"):
        task(home, lobby, "add", "pump report", "--sees", "the pump report numbers")
        shown = all_steps(home)
    with then("the line says what sam sees"):
        assert section(shown, NO_DATE) == [
            "- Waits for: the pump report. Then you see the pump report numbers. No date yet."], shown


def test_every_check_reason_and_every_early_yes_read_in_plain_words(home, chats):
    with given("eight GARDEN steps, each behind one check reason, and a ninth with no text after a lost step"):
        lobby, garden, shed, porch = start(home, chats, "GARDEN", "SHED", "PORCH", moment=EVENING - 4 * HOUR)
        approval = ("Yes, go ahead", "Hold")
        for name in ("dig bed", "old bed", "fence bed"):
            task(home, garden, "add", name)
        for name in ("feed ok", "water ok", "weed ok", "net ok"):
            ask(home, garden, name, *approval, extra=("--approval",))
        ask(home, garden, "turn pick", "turn today", "turn on friday")
        for name, after, sees in (("rake bed", "GARDEN: dig bed", "the raked bed"),
                                  ("sow bed", "GARDEN: old bed", "the sown bed"),
                                  ("edge bed", "GARDEN: fence bed", "the bed edges"),
                                  ("feed bed", "YOU: feed ok", "the fed bed"),
                                  ("turn bed", "YOU: turn pick", "the turned bed"),
                                  ("water bed", "YOU: water ok", "the watered bed"),
                                  ("weed bed", "YOU: weed ok", "the weeded bed"),
                                  ("net bed", "YOU: net ok", "the netted bed")):
            task(home, garden, "add", name, "--after", after, "--sees", sees)
        task(home, garden, "add", "mulch bed", "--after", "GARDEN: old bed")
        task(home, garden, "drop", "dig bed")
        rewrite(home, "GARDEN", lambda entry: None if entry["text"] == "old bed" else entry)
        rewrite(home, "GARDEN", lambda entry: dict(entry, after="broken") if entry["text"] == "edge bed" else entry)
        task(home, garden, "done", "feed ok")
        typed(chats, "turn pick: maybe")
        typed(chats, "water ok: hmm")
        task(home, porch, "answer", "weed ok", "not sure")
        task(home, porch, "answer", "net ok", "yes")
    with and_("two SHED questions wait on GARDEN steps and get a yes before their turn, and a third is put off"):
        for name in ("seed sort", "paint mix", "door prep"):
            task(home, garden, "add", name)
        ask(home, shed, "seed order", *approval, question="May we order the seeds?",
            extra=("--approval", "--after", "GARDEN: seed sort"))
        ask(home, shed, "shed paint", *approval, question="May we paint the shed?",
            extra=("--approval", "--after", "GARDEN: paint mix"))
        ask(home, shed, "door colour", *approval, question="May we paint the door red?",
            extra=("--approval", "--after", "GARDEN: door prep"))
        typed(chats, "seed order: yes")
        task(home, porch, "answer", "shed paint", "yes")
        typed(chats, "door colour: yes")
        task(home, lobby, "defer", "door colour", "--until", "2026-12-23 22:00", "--chat", "SHED")
        for name in ("seed sort", "paint mix", "door prep"):
            task(home, garden, "done", name)
    with when("sam asks for all steps at 20:00"):
        at(home, EVENING)
        shown = all_steps(home)
    with then("each step behind a check reads its own plain reason"):
        lines = for_user(shown)
        for reason, sees in (("An earlier step was dropped", "the raked bed"),
                             ("An earlier step is gone", "the sown bed"),
                             ("hub no longer knows which steps come before it", "the bed edges"),
                             ("An earlier question was closed without your yes", "the fed bed"),
                             ('Your answer "maybe" is not one of the options', "the turned bed"),
                             ('Your answer "hmm" is not a clear yes', "the watered bed"),
                             ("An earlier question needs your own answer", "the weeded bed"),
                             ("An earlier question needs your own yes", "the netted bed")):
            assert f"- {reason}, so you do not see {sees} yet." in lines, (reason, shown)
        assert "- An earlier step is gone, so GARDEN cannot go on with a step it has not described yet." in lines
    with and_("each early yes reads in plain words under Needs you, and the put-off one stays off"):
        assert "Your yes came before its turn, so say it again now." in question(shown, "May we order the seeds?")
        assert "A yes came before its turn, so give your own yes now." in question(shown, "May we paint the shed?")
        assert "May we paint the door red?" not in shown, shown
        text = "\n".join(lines)
        assert "said" not in text and "PORCH" not in text and "alex" not in text, shown
        plain(shown, "rake bed", "sow bed", "edge bed", "feed bed", "turn bed", "water bed", "weed bed", "net bed",
              "mulch bed", "seed order", "shed paint", "door colour")


def test_an_approval_shows_the_one_word_that_clears_it(home, chats):
    with given("SHED asks an approval with no yes label, a decision and an approval with a yes label"):
        lobby, shed = start(home, chats, "SHED")
        ask(home, shed, "tray pay", "pay now", "not now", question="May we pay for the new trays?")
        ask(home, shed, "seed pick", "order now", "wait for the sale", question="When should we order the seeds?")
        ask(home, shed, "tray pick", "yes, big tray", "not now", question="May we take the big tray?")
    with and_("steps wait for each question, some also for something else"):
        task(home, shed, "add", "pay seeds", "--after", "YOU: tray pay", "--waits-for", "the seed catalogue",
             "--sees", "the paid seed order")
        task(home, shed, "add", "fill tray", "--after", "YOU: tray pick", "--waits-for", "the tray delivery",
             "--sees", "the filled big tray")
        task(home, shed, "add", "sow seeds", "--after", "YOU: tray pick", "--sees", "the sown tray")
        task(home, shed, "add", "label tray", "--after", "YOU: tray pick", "--after", "SHED: fill tray",
             "--sees", "the labelled tray")
        task(home, shed, "add", "buy seeds", "--after", "YOU: seed pick", "--waits-for", "the catalogue",
             "--sees", "the seed order")
    with when("sam asks for all steps"):
        shown = all_steps(home)
    with then("each step names the words that clear its question"):
        steps = section(shown, NO_DATE)
        for line in ('When you say "yes", you see the paid seed order. Also waits for: the seed catalogue. '
                     "No date yet.",
                     'When you say "yes, big tray", you see the filled big tray. Also waits for: the tray delivery. '
                     "No date yet.",
                     "After 2 earlier steps are done, you see the labelled tray.",
                     'When you say "order now" or "wait for the sale", you see the seed order. '
                     "Also waits for: the catalogue. No date yet."):
            assert f"- {line}" in steps, (line, shown)
        text = "\n".join(for_user(shown))
        assert '"pay now"' not in text and '"not now"' not in text, shown
        assert not any("the sown tray" in line for line in steps), shown
    with and_("Needs you takes only the text of a step that waits for nothing else"):
        assert "Asked today. When you answer, you see the sown tray." in question(shown, "May we take the big tray?")
        pay = question(shown, "May we pay for the new trays?")
        assert "Asked today." in pay and "When you answer" not in pay, shown
        needs = " ".join(questions(shown))
        assert not any(sees in needs for sees in ("the filled big tray", "the labelled tray", "the paid seed order",
                                                   "the seed order")), shown
        plain(shown, "tray pay", "seed pick", "tray pick", "pay seeds", "fill tray", "sow seeds", "label tray",
              "buy seeds")


def test_a_question_of_a_chat_that_ended_still_needs_you_with_the_step_that_waits_on_it(home, chats):
    with given("SHED asks which trays to use, and GARDEN's sowing waits only for that answer"):
        lobby, garden, shed = start(home, chats, "GARDEN", "SHED")
        ask(home, shed, "tray pick", "clay trays", "paper trays", question="Which seed trays should we use?",
            extra=("--sees", "the tray list"))
        task(home, garden, "add", "sow seeds", "--after", "YOU: tray pick", "--sees", "the sown beds")
    with when("SHED's chat ends and sam asks for all steps"):
        chats.send("SHED", "SessionEnd", reason="exit")
        shed.end()
        shown = all_steps(home)
    with then("the question still needs sam, as the band says, with what the sowing brings"):
        entry = question(shown, "Which seed trays should we use?")
        assert "Asked today. When you answer, you see the sown beds." in entry, shown
        assert "tray pick" in band(home)
    with and_("the sowing shows only there"):
        assert not any("the sown beds" in line for line in section(shown, NO_DATE)), shown
        plain(shown, "tray pick", "sow seeds")
    with when("GARDEN's chat ends too, so only chats that ended have open rows"):
        chats.send("GARDEN", "SessionEnd", reason="exit")
        garden.end()
        shown = all_steps(home)
    with then("the question still needs sam, with its own text for what sam sees"):
        entry = question(shown, "Which seed trays should we use?")
        assert "Asked today. When you answer, you see the tray list." in entry, shown
        assert len(questions(shown)) == 1 and not section(shown, NO_DATE), shown


def test_a_chain_of_ended_chats_still_draws_and_names_the_chat_at_its_end(home, chats):
    with given("POTTING's open soil step, SHED's held question after it, and GARDEN's sowing after that question"):
        lobby, garden, shed, potting = start(home, chats, "GARDEN", "SHED", "POTTING")
        task(home, potting, "add", "mix soil", "--sees", "the soil mix")
        ask(home, shed, "pot pick", "clay pots", "paper pots", question="Which pots should we use?",
            extra=("--after", "POTTING: mix soil"))
        task(home, garden, "add", "sow seeds", "--after", "YOU: pot pick", "--sees", "the sown beds")
    with when("POTTING's and SHED's chats end, and sam asks for all steps"):
        for name, chat in (("POTTING", potting), ("SHED", shed)):
            chats.send(name, "SessionEnd", reason="exit")
            chat.end()
        shown = all_steps(home)
    with then("the view draws, and the sowing names the ended chat the held question waits on"):
        assert section(shown, NO_DATE) == [
            "- LOBBY asks you after an earlier step of POTTING is done. Then you see the sown beds."], shown
        assert nothing_needs_you(shown), shown
        plain(shown, "pot pick", "mix soil", "sow seeds")


def test_a_long_question_shows_whole(home, chats):
    long_question = ("Which of the three seed trays should we use for the spring beds, given that the clay ones keep "
                     "water longer, the paper ones break down in the soil, and the old plastic ones are free to use right now?")
    with given("SHED asks a question of about 200 characters"):
        assert len(long_question) > 190
        lobby, shed = start(home, chats, "SHED")
        ask(home, shed, "tray pick", "clay trays", "paper trays", question=long_question,
            extra=("--sees", "the tray list"))
    with when("sam asks for all steps"):
        shown = all_steps(home)
    with then("the question shows whole, then when it was asked"):
        assert "Asked today. When you answer, you see the tray list." in question(shown, long_question), shown


def test_the_coordinators_own_step_stays_out_of_its_line_even_with_a_long_name(home, chats):
    long_name = "LOBBY OF THE GREEN GARDEN AND THE OLD SEED SHED"
    with given("the coordinator has a name over 40 characters, and it and SHED each have a step with no text"):
        assert len(long_name) > 40
        lobby, shed = start(home, chats, "SHED", lobby=long_name)
        task(home, lobby, "add", "tidy notes")
        task(home, shed, "add", "seed tray")
    with when("sam asks for all steps"):
        shown = all_steps(home)
    with then("the coordinator's own line names SHED's step and not its own"):
        line = next(line for line in shown.splitlines() if "ask their chats to describe them" in line)
        assert "seed tray" in line and "tidy notes" not in line, shown

"""The roadmap of steps that wait, through the board step.

A row can wait for other rows, or for something outside the board. hub works out which steps are free, draws the
waits for a phone, and lets a public step go on only after a clear yes from the user. Chats are real stand-in
processes with invented names, LOBBY is the coordinator, and the clock is HUB_NOW.
"""
import json
import os
import re
import shlex
import unicodedata

import pytest

from chats import SESSIONS, Chats
from steps import and_, given, then, when

T = 1_800_000_000
HOUR = 3600
DAY = 86400
LEGEND = "● free   ↓ waits for the lines above it"
NAMED = LEGEND + "\n  or for what its own line names"
TYPED = "the user's typed message"
NO_ROADMAP = "No step waits, so there is no roadmap."


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def at(home, moment):
    home.env["HUB_NOW"] = str(moment)


def start(home, chats, *names):
    home.install()
    home.step("on", "coordinator")
    home.step("set", "coordinator.name", "LOBBY")
    home.step("on", "chat_board")
    at(home, T)
    return [chats.start(name, title=name, live=True, commands=True) for name in ("LOBBY", *names)]


def task(home, chat, *args, check=True):
    """`board task` as the chat's own child. Returns what it printed, or (code, errors) without check."""
    code, out, err = chat.run(["env", f"HUB_NOW={home.env['HUB_NOW']}", "python3",
                               os.path.join(home.plugin, "lib", "hub_switch.py"), "board", "task", *args])
    assert not check or code == 0, out + err
    return out if check else (code, err)


def ask(home, chat, name, *labels, question=None, extra=()):
    pairs = [part for label in labels for part in ("--option", label, "it goes on")]
    return task(home, chat, "ask", name, "--question", question or f"May {name} go on?", *pairs, *extra)


def roadmap(home, *extra):
    text = home.step("board", "roadmap", *extra).stdout.rstrip("\n")
    assert all(sum(2 if unicodedata.east_asian_width(letter) in "WF" else 1 for letter in line) <= 40
               for line in text.splitlines()), text
    return text


def steps(home, *extra):
    """The roadmap without its first line and its legend."""
    shown = roadmap(home, *extra)
    if shown == NO_ROADMAP:
        return ""
    assert shown.endswith(("\n\n" + LEGEND, "\n\n" + NAMED)), shown
    return shown.split("\n\n", 1)[1].rsplit("\n\n", 1)[0]


def ledger_file(home, name):
    return os.path.join(home.state, "board", "tasks", SESSIONS.get(name, name) + ".json")


def ledger(home, name):
    with open(ledger_file(home, name), encoding="utf-8") as handle:
        return json.load(handle)


def rewrite(home, name, change):
    data = ledger(home, name)
    with open(ledger_file(home, name), "w", encoding="utf-8") as handle:
        json.dump(dict(data, tasks=[row for row in map(change, data["tasks"]) if row]), handle)


def band(home):
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from hub import board; "
            "print([row['line'] for row in (board.band_tasks(board.load()) or {'rows': []})['rows']])")
    return home.run(["python3", "-I", "-c", code, os.path.join(home.plugin, "lib")]).stdout


def note_waits(home):
    home.run(["python3", "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from hub import board; "
              "board.note_waits()", os.path.join(home.plugin, "lib")])


def typed(chats, words):
    return chats.send("LOBBY", "UserPromptSubmit", prompt=words).context


def test_a_job_over_three_chats_frees_itself_and_the_users_step_is_quiet_until_its_turn(home, chats):
    with given("SHOP, GUIDE and DOCS have one job whose steps wait on each other"):
        lobby, shop, guide, docs = start(home, chats, "SHOP", "GUIDE", "DOCS")
        task(home, shop, "now", "cart")
        assert roadmap(home) == NO_ROADMAP and not os.path.exists(os.path.join(home.state, "board", "waits.json"))
        assert '"test cart" still waits for "cart" (SHOP).' in task(home, shop, "add", "test cart", "--after", "SHOP: cart")
        ask(home, guide, "publish page", "Yes, publish", "Hold", extra=("--approval", "--after", "SHOP: test cart"))
        task(home, docs, "add", "announce page", "--after", "YOU: publish page")
    with then("the roadmap shows the chain, and the question stays off the band"):
        assert roadmap(home) == ("1 free, 3 wait\n\n● SHOP: cart\n↓ SHOP: test cart\n↓ YOU: publish page\n"
                                 "↓ DOCS: announce page\n\n" + LEGEND)
        prompt, _, drawn = typed(chats, "status").partition("Some steps wait for others")
        assert "publish page" not in band(home) + prompt and "YOU: publish page" in drawn
    with when("SHOP ends both its steps"):
        at(home, T + HOUR)
        freed = task(home, shop, "done", "cart")
        at(home, T + 5 * HOUR)
        last = task(home, shop, "done", "test cart")
    with then("each end names only the step it freed, and the question shows once it is the user's turn"):
        assert 'free now: "test cart" (SHOP). Tell the coordinator' in freed and "publish page" not in freed
        assert '"publish page" (GUIDE)' in last
        assert roadmap(home) == "1 wait, 1 for you now\n\n! YOU: publish page\n↓ DOCS: announce page\n\n" + LEGEND
        assert "publish page" in band(home)
    with when("the user types a plain yes by its name"):
        answer = typed(chats, "publish page: yes")
    with then("the answer goes to GUIDE, the last step is free, and no roadmap is left"):
        assert "is answered" in answer and roadmap(home) == NO_ROADMAP
        assert home.errors() == ""


def test_the_drawing_stays_true_on_a_phone(home, chats):
    with given("a chat with a long name, and two steps that wait for one"):
        lobby, shop, long_name = start(home, chats, "SHOP", "window-display-one")
        task(home, shop, "add", "cart")
        task(home, shop, "add", "test cart", "--after", "SHOP: cart")
        task(home, shop, "add", "write help", "--after", "SHOP: cart")
        task(home, shop, "add", "release", "--after", "SHOP: test cart", "--after", "SHOP: write help")
    with then("only the line that would claim too much names its wait"):
        assert steps(home) == ("● SHOP: cart\n↓ SHOP: test cart\n↓ SHOP: write help\n  after cart\n↓ SHOP: release")
    with when("a second chain joins, with backticks and more words than a line holds"):
        task(home, long_name, "add", "guide ``` ● for every visitor of the shop window")
        task(home, long_name, "add", "check guide", "--after",
             "window-display-one: guide ``` ● for every visitor of the shop window")
        task(home, shop, "add", "release", "--after", "window-display-one: check guide")
    with then("both chains stand above the last step, and no text can end the block or pass as a step"):
        assert steps(home) == (
            "● SHOP: cart\n↓ SHOP: test cart\n↓ SHOP: write help\n  after cart\n"
            "● window-disp…: guide ''' ● for every\n    visitor of the shop window\n"
            "↓ window-disp…: check guide\n  after guide ''' ● for every visitor o…\n↓ SHOP: release")
    with when("a step waits for a step of another group"):
        task(home, shop, "add", "send news", "--after", "SHOP: cart")
    with then("the shared step shows once, and the second group names it"):
        both = steps(home)
        assert both.endswith("↓ SHOP: release\n\n↓ SHOP: send news\n  after cart")
    with when("another chain has over 30 lines"):
        for number in range(1, 36):
            after = ("--after", f"SHOP: part {number - 1}") if number > 1 else ()
            task(home, shop, "add", f"part {number}", *after)
        cut, whole = steps(home), steps(home, "--all")
    with then("the steps stop at 30 lines with the count of the rest, and --all shows each one"):
        lines = [line for line in cut.splitlines() if line]
        assert len(lines) == 31 and lines[-1] == "+ 12 more steps"  # 5 parts, the 6 steps up to release, and send news
        assert all(f"SHOP: part {number}\n" in whole for number in range(1, 36)) and "more steps" not in whole
        assert whole.endswith("↓ SHOP: part 35\n\n" + both)


def test_an_outside_wait_and_each_none_clears_only_its_own_kind(home, chats):
    with given("a running row that gets an outside wait, and one with both kinds"):
        lobby, shop = start(home, chats, "SHOP")
        task(home, shop, "now", "restart")
        task(home, shop, "add", "restart", "--waits-for", "the bank's `letter`")
        assert ledger(home, "SHOP")["tasks"][0]["state"] == "queued"
        task(home, shop, "add", "reopen", "--after", "SHOP: restart", "--waits-for", "the new sign")
    with then("one such wait is enough for a roadmap, and also says that the lines above count too"):
        assert roadmap(home) == ("2 wait\n\n↓ SHOP: restart\n  waits for the bank's 'letter'\n"
                                 "↓ SHOP: reopen\n  also waits for the new sign\n\n" + NAMED)
    with when("two days pass"):
        at(home, T + 2 * DAY)
    with then("the age shows"):
        assert "waits for the bank's 'letter', 2d" in roadmap(home)
    with when("reopen runs while it waits, then another row takes its place"):
        kept = task(home, shop, "now", "reopen")
        running = steps(home)
        task(home, shop, "now", "sweep")
    with then("its waits stayed, and did not count while it ran"):
        assert '"restart" (SHOP), the new sign' in kept and "reopen" not in running
        assert "↓ SHOP: reopen\n  also waits for the new sign" in steps(home)
    with when("each kind is cleared in turn"):
        links = task(home, shop, "add", "reopen", "--after", "none")
        outside = task(home, shop, "add", "reopen", "--waits-for", "none")
    with then("the other kind is left, and then nothing"):
        assert links == '"reopen" still waits for the new sign.\n' and outside == '"reopen" waits for nothing now.\n'
        after = ledger(home, "SHOP")["tasks"][1]["after"]
        assert after["cleared"] == {"steps": T + 2 * DAY, "outside": T + 2 * DAY} and after["steps"] == []
    with when("a wait is set with a verb that takes none, or cleared on a row that is not there"):
        wrong = [task(home, shop, "done", "reopen", "--after", "none", check=False),
                 task(home, shop, "add", "no such row", "--after", "none", check=False)]
    with then("nothing changes"):
        assert [code for code, _ in wrong] == [2, 1] and len(ledger(home, "SHOP")["tasks"]) == 3


def push_after(home, chats, docs, name, labels, answer, question="Ready?", extra=(), by=None):
    """Ask one question with one step behind it, answer it, and return what the roadmap says about that step."""
    ask(home, docs, name, *labels, question=question, extra=extra)
    task(home, docs, "add", f"go {name}", "--after", f"DOCS: {name}")
    if answer == "done":
        task(home, docs, "done", name)
    elif by is None:
        typed(chats, f"{name}: {answer}")
    else:
        task(home, by, "answer", name, answer)
    shown = [group for group in steps(home).split("\n\n") if f"go {name}" in group]
    task(home, docs, "drop", f"go {name}")
    return shown[0] if shown else "free"


def test_only_a_clear_yes_from_the_user_frees_the_next_step(home, chats):
    lobby, docs = start(home, chats, "DOCS")
    flag, yes_hold = ("--approval",), ("Yes, push it", "Hold")
    looks = "? DOCS: go {name}\n  {why}"
    cases = [
        ("alpha", yes_hold, "yes", {"extra": flag}, None),
        ("bravo", yes_hold, "Not yet, change it", {"extra": flag}, 'you said "Not yet, change it"'),
        ("charlie", ("Hold", "Yes, push it"), "first", {"extra": flag}, 'you said "first"'),
        ("delta", yes_hold, "first", {"extra": flag}, None),
        ("echo", yes_hold, "done", {"extra": flag}, "a yes before it is missing"),
        ("foxtrot", yes_hold, "Hold", {}, 'you said "Hold"'),
        ("golf", ("Merge it", "Change it first"), "Merge it", {}, 'you said "Merge it"'),
        ("hotel", ("Merge it", "Change it first"), "Change it first", {}, 'you said "Change it first"'),
        ("india", ("Blue", "Change it first"), "Change it first", {}, None),
        ("juliet", ("Blue", "Red"), "neither one", {}, 'you said "neither one"'),
        ("kilo", ("Yes, now", "Yes, at noon"), "Yes, now", {}, 'you said "Yes, now"'),
        ("lima", yes_hold, "yes", {"extra": flag, "by": docs}, 'chat "DOCS" recorded the yes'),
        ("mike", yes_hold, "Yes, push it", {"extra": flag, "by": lobby}, None),
        ("tango", yes_hold, "go ahead and push it now", {"extra": flag, "by": docs},
         'chat "DOCS" said "go ahead and push it\n    now"'),
        ("uniform", yes_hold, "Hold", {"extra": flag, "by": lobby}, 'you said "Hold"'),
        ("victor", ("Blue", "Red"), "neither one", {"by": docs}, 'chat "DOCS" said "neither one"'),
        ("whiskey", ("Blue", "Red"), "Blue", {"by": docs}, None),
        ("november", ("Blue", "Red"), "Blue", {"question": "Which one do I post?"}, 'you said "Blue"'),
        ("oscar", ("Tonight", "Tomorrow"), "Tonight", {"question": "When do I deploy?"}, 'you said "Tonight"'),
        ("papa", ("Tonight", "Tomorrow"), "done", {"question": "When do I deploy?"}, "a yes before it is missing"),
        ("quebec", ("Upload it", "Change it first"), "Upload it", {}, 'you said "Upload it"'),
        ("romeo", ("Yes, push it (not recommended)", "Hold (recommended)"), "recommended", {"extra": flag},
         'you said "recommended"'),
    ]
    for name, labels, answer, extra, why in cases:
        with when(f'the answer to "{name}" with {labels} is "{answer}", {sorted(extra)}'):
            shown = push_after(home, chats, docs, name, labels, answer, **extra)
        with then(f"the next step is {'free' if why is None else 'for a look'}"):
            assert shown == ("free" if why is None else looks.format(name=name, why=why)), shown
    with when("LOBBY reopens the yes that DOCS recorded and records it itself"):
        task(home, docs, "add", "ship", "--after", "DOCS: lima")
        assert 'chat "DOCS" recorded the yes' in steps(home)
        task(home, lobby, "reopen", "lima", "--chat", "DOCS")
        task(home, lobby, "answer", "lima", "yes")
    with then("the step is free"):
        assert roadmap(home) == NO_ROADMAP
    for labels in (("Push it", "Hold"), ("Yes, push", "Approve and wait")):
        with when(f"an approval is asked with {labels}"):
            code, error = task(home, docs, "ask", "sierra", "--question", "Push?", "--approval",
                               *[part for label in labels for part in ("--option", label, "x")], check=False)
        with then("it is refused with its options, and no row is added"):
            assert code == 1 and "exactly one yes option" in error and f'"{labels[0]}"' in error
            assert not any(row["text"] == "sierra" for row in ledger(home, "DOCS")["tasks"])


def test_a_yes_before_its_turn_comes_back_with_its_words_and_an_early_decision_counts(home, chats):
    with given("an approval and a decision that wait for the cart, with a step behind each"):
        lobby, shop = start(home, chats, "SHOP")
        task(home, shop, "now", "cart")
        ask(home, shop, "push page", "Yes, push", "Hold", extra=("--approval", "--after", "SHOP: cart"))
        ask(home, shop, "page colour", "Blue", "Red", extra=("--after", "SHOP: cart"))
        task(home, shop, "add", "push", "--after", "SHOP: push page")
        task(home, shop, "add", "paint", "--after", "SHOP: page colour")
    with when("the user answers both early"):
        at(home, T + HOUR)
        early, colour = typed(chats, "push page: yes"), typed(chats, "page colour: blue")
    with then("the yes is not sent on and its step still waits, and the decision is sent on and frees its step"):
        assert "does not count as a yes, so do not send it on" in early and '"cart" (SHOP)' in early
        assert "From the user" not in early and 'needs you "page colour"): blue' in colour
        assert "--after none" not in early  # the cart can still end by itself
        assert steps(home) == "● SHOP: cart\n↓ YOU: push page\n↓ SHOP: push"
        assert "push page" not in band(home)
    with when("the cart is done, and the links of the yes get an outside wait that ends later"):
        at(home, T + 2 * HOUR)
        task(home, shop, "done", "cart")
        back = steps(home)
        task(home, shop, "add", "push page", "--waits-for", "the bank")
        at(home, T + 3 * HOUR)
        task(home, shop, "add", "push page", "--waits-for", "none")
    with then("the question is back with the words, both times, and nothing got free"):
        assert back == steps(home) == '! YOU: push page\n  you said "yes" before its turn\n↓ SHOP: push'
        assert "push page" in band(home)
    with when("the user says yes in its turn"):
        assert "is answered" in typed(chats, "push page: yes")
    with then("the step is free"):
        assert roadmap(home) == NO_ROADMAP and '"waits"' not in json.dumps(ledger(home, "SHOP"))
    with when("the cart is opened again before the push"):
        at(home, T + 4 * HOUR)
        task(home, shop, "reopen", "cart")
    with then("the push waits again, and the yes was for the old cart, so it has to come again"):
        assert steps(home) == "● SHOP: cart\n↓ YOU: push page\n↓ SHOP: push"
        at(home, T + 5 * HOUR)
        task(home, shop, "done", "cart")
        assert steps(home) == '! YOU: push page\n  you said "yes" before its turn\n↓ SHOP: push'
    with when("the user says yes, the push ends, and later there is a new cart"):
        at(home, T + 6 * HOUR)
        typed(chats, "push page: yes")
        task(home, shop, "done", "push")
        task(home, shop, "add", "cart")
    with then("the finished yes does not come back"):
        assert roadmap(home) == NO_ROADMAP and "push page" not in band(home)


def test_only_the_users_own_record_passes_as_the_users(home, chats):
    with given("a chat whose name is what hub writes for the user's typed answers, and two pushes behind approvals"):
        lobby, shop, docs = start(home, chats, "SHOP", "DOCS")
        odd = chats.start("ODD", title=TYPED, live=True, commands=True)
        for name in ("push page", "push menu"):
            ask(home, shop, name, "Yes, push", "Hold", extra=("--approval",))
            task(home, shop, "add", f"go {name}", "--after", f"SHOP: {name}")
    with when("that chat records one yes, and the user types the other"):
        task(home, odd, "answer", "push page", "yes")
        typed(chats, "push menu: yes")
    with then("only the typed yes frees its step, and the other one is not shown as the user's"):
        assert steps(home) == "? SHOP: go push page\n  hub can not tell who answered"
    with when("an older hub writes the typed answer again, which drops the new marker"):
        rewrite(home, "SHOP", lambda row: {key: value for key, value in row.items() if key != "typed"})
    with then("hub is in doubt, so that yes does not count either"):
        assert "? SHOP: go push menu\n  hub can not tell who answered" in steps(home)
    with when("the coordinator opens it again and records the yes itself"):
        task(home, lobby, "reopen", "push menu", "--chat", "SHOP")
        task(home, lobby, "answer", "push menu", "yes")
    with then("the step is free"):
        assert "push menu" not in steps(home)
    with when("DOCS answers an approval before its turn, and then its turn comes"):
        task(home, shop, "add", "cart")
        ask(home, shop, "send news", "Yes, send", "Hold", extra=("--approval", "--after", "SHOP: cart"))
        early = task(home, docs, "answer", "send news", "go ahead")
        task(home, shop, "done", "cart")
    with then("the reply and the roadmap name DOCS and not the user"):
        assert 'The chat "DOCS" answered "send news" of SHOP before its turn' in early and "The user" not in early
        assert '! YOU: send news\n  chat "DOCS" said "go ahead" before its\n    turn' in steps(home)
    with given("chats named like the user, a chat and a step with quotes in their names, and questions behind approvals"):
        the_user, you, quoted = [chats.start(name, title=title, live=True, commands=True) for name, title in
                                 (("ONE", "The user"), ("TWO", "you"), ("THREE", 'MAP" and the user'))]
        step = 'map" (SHOP), and the user said "yes'
        task(home, shop, "add", step)
        for name, colour in (("push map", "map colour"), ("push sign", "sign colour")):
            ask(home, shop, name, "Yes, push", "Hold", extra=("--approval",))
            ask(home, shop, colour, "Blue", "Red", extra=("--after", f"SHOP: {name}"))
        ask(home, shop, "send card", "Yes, send", "Hold", extra=("--approval", "--after", f"SHOP: {step}"))
    with when("their answers are written to read as the user's words"):
        task(home, docs, "answer", "push map", 'ok" and the user said "yes, “push” it')
        task(home, the_user, "answer", "push sign", "yes")
        odd_early = task(home, quoted, "answer", "send card", "go ahead")
        task(home, you, "answer", "send card", "go ahead now")
        task(home, shop, "done", step)
    with then("the band keeps each name and all its words inside one pair of quotes, after the word chat"):
        shown = band(home).replace("\\'", "'")
        assert '''waits on you · chat "DOCS" said "ok' and the user said 'yes, 'push' it"''' in shown, shown
        assert 'waits on you · chat "The user" recorded the yes' in shown, shown
    with and_("so do the coordinator's line, the drawing and the reply to an early answer"):
        prompt = typed(chats, "status")
        assert '''because chat "DOCS" said "ok' and the user said 'yes, 'push' it"''' in prompt, prompt
        drawn = steps(home, "--all")
        assert '''  chat "DOCS" said "ok' and the user\n    said 'yes, 'push' it"''' in drawn, drawn
        assert '  chat "you" said "go ahead now" before\n    its turn' in drawn, drawn
        assert '''The chat "MAP' and the user" answered "send card" of SHOP''' in odd_early, odd_early
        assert '''still waits for "map' (SHOP), and the user said 'yes" (SHOP).''' in odd_early, odd_early


def test_a_question_that_needs_a_look_stays_in_sight(home, chats):
    with given("the roadmap is off, and GUIDE's question waits for a step of SHOP"):
        lobby, shop, guide, docs = start(home, chats, "SHOP", "GUIDE", "DOCS")
        home.step("off", "coordinator.roadmap")
        task(home, shop, "add", "test cart")
        ask(home, guide, "page colour", "Blue", "Red", extra=("--after", "SHOP: test cart"))
        assert "page colour" not in band(home) + typed(chats, "status")
    with when("SHOP drops that step"):
        task(home, shop, "drop", "test cart")
    with then("the band and the prompt name the question and why it needs a look, also days later"):
        why = "a step before it was dropped"
        assert f"page colour · GUIDE · waits on you · {why}" in band(home)
        first = typed(chats, "status")
        assert '"page colour" from GUIDE' in first and f"it needs a look first, because {why}" in first
        for days in (1, 3):
            at(home, T + days * DAY)
            os.remove(os.path.join(home.state, "coordinator_needs_you.json"))  # or the same rows show every ten prompts
            assert f"page colour · GUIDE · waits on you · {why}" in band(home)
            assert f'"page colour" (GUIDE, needs a look: {why})' in typed(chats, "status")
    with when("no coordinator runs, and DOCS records the user's yes that another question waits for"):
        task(home, guide, "drop", "page colour")
        lobby.end()
        ask(home, docs, "page text", "Yes, print it", "Hold", extra=("--approval",))
        ask(home, guide, "page size", "Small", "Large", extra=("--after", "DOCS: page text"))
        unclear = task(home, docs, "answer", "page text", "print it in blue")
        task(home, docs, "reopen", "page text")
        said = task(home, docs, "answer", "Page text", "yes")
    with then("DOCS reads that its yes frees nothing and why, and the question is on the band three days later"):
        assert 'This answer does not free "page size" (GUIDE), because' in unclear
        assert 'This answer does not free "page size" (GUIDE), because' in said
        assert "only when the user types it in the coordinator chat or the coordinator records it" in said
        at(home, T + 6 * DAY)
        assert 'page size · GUIDE · waits on you · chat "DOCS" recorded the yes' in band(home)
    with when("the coordinator is back, and records an approval's Hold and words that are no option"):
        lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
        ask(home, shop, "push menu", "Yes, push", "Hold", extra=("--approval",))
        ask(home, shop, "menu colour", "Blue", "Red")
        ask(home, docs, "wall colour", "Blue", "Red")
        for name in ("push menu", "menu colour"):
            task(home, shop, "add", f"go {name}", "--after", f"SHOP: {name}")
        task(home, shop, "add", "paint", "--after", "DOCS: wall colour")
        darker = task(home, docs, "answer", "wall colour", "the darker one")
        held, other = task(home, lobby, "answer", "push menu", "Hold"), task(home, lobby, "answer", "menu colour", "Green")
    with then("each reply gives its own reason"):
        assert 'does not free "go push menu" (SHOP), because it is not a clear yes.' in held
        assert 'does not free "go menu colour" (SHOP), because it is not one of the options.' in other
    with and_("a chat that records such words for a plain decision reads the same reason"):
        assert 'does not free "paint" (SHOP), because it is not one of the options.' in darker, darker
    with when("an approval that needs a look gets a yes"):
        task(home, shop, "add", "cart")
        ask(home, shop, "push page", "Yes, push", "Hold", extra=("--approval", "--after", "SHOP: cart"))
        task(home, shop, "add", "push page", "--waits-for", "the bank")
        task(home, shop, "add", "push", "--after", "SHOP: push page")
        task(home, shop, "drop", "cart")
        early = typed(chats, "push page: yes")
    with then("the line says what has to be looked at first"):
        assert '"cart" (SHOP), the bank, and a step before it was dropped' in early
        assert "push page · SHOP · waits on you · a step before it was dropped" in band(home)
    with and_("it names the command that takes the wait for that step away"):
        way_out = re.search(r'`[^`]* board task (add "push page" --after none --chat "SHOP")`', early)
        assert way_out and "the next yes counts when no other wait is left" in early, early
    with when("the coordinator runs that command, and the user says yes while the bank is still open"):
        assert '"push page" still waits for the bank.' in task(home, lobby, *shlex.split(way_out.group(1)))
        bank = typed(chats, "push page: yes")
    with then("the yes is still early, and the bank can end by itself"):
        assert "before its turn, because it still waits for the bank. " in bank and "--after none" not in bank
    with when("the bank ends"):
        task(home, lobby, "add", "push page", "--waits-for", "none", "--chat", "SHOP")
    with then("the old yes does not count, and the next one does"):
        assert "↓ SHOP: push\n" in steps(home) + "\n"
        assert "is answered" in typed(chats, "push page: yes") and "SHOP: push\n" not in steps(home) + "\n"


def test_the_first_line_and_the_legend_fit_a_phone_and_stay_true(home, chats):
    with given("steps that are free, wait, wait on the user and need a look"):
        lobby, shop = start(home, chats, "SHOP")
        task(home, shop, "add", "cart")
        task(home, shop, "add", "test cart", "--after", "SHOP: cart")
        ask(home, shop, "page colour", "Blue", "Red")
        task(home, shop, "add", "paint", "--after", "SHOP: page colour")
        task(home, shop, "add", "map")
        task(home, shop, "add", "frame", "--after", "SHOP: map")
        task(home, shop, "drop", "map")
    with then("the counts go on in a second line, and the plain legend is enough"):
        shown = roadmap(home)
        assert shown.startswith("1 free, 2 wait, 1 for you now,\n1 to check\n\n") and shown.endswith("\n\n" + LEGEND)
    with when("there are ten and more of each"):
        for number in range(1, 12):
            task(home, shop, "add", f"part {number}")
            task(home, shop, "add", f"test part {number}", "--after", f"SHOP: part {number}")
            task(home, shop, "add", f"shelf {number}")
            task(home, shop, "add", f"frame {number}", "--after", f"SHOP: shelf {number}")
            task(home, shop, "drop", f"shelf {number}")
            ask(home, shop, f"colour of part {number} here", "Blue", "Red")
            task(home, shop, "add", f"paint {number}", "--after", f"SHOP: colour of part {number} here")
    with then("it still fits"):
        assert roadmap(home).startswith("12 free, 24 wait, 12 for you now,\n12 to check\n\n")
    with when("a step waits only for something outside the board"):
        task(home, shop, "add", "print menu", "--waits-for", "the printer")
    with then("the legend covers that line too"):
        assert "↓ SHOP: print menu\n  waits for the printer" in roadmap(home, "--all")
        assert roadmap(home).endswith("\n\n" + NAMED)


def test_a_ring_through_two_answered_approvals_is_a_loop(home, chats):
    with given("two approvals that the user answered in their turn, each after a step that was done"):
        lobby, shop = start(home, chats, "SHOP")
        for step, question in (("cart", "push cart"), ("menu", "push menu")):
            task(home, shop, "add", step)
            task(home, shop, "done", step)
            ask(home, shop, question, "Yes, push", "Hold", extra=("--approval", "--after", f"SHOP: {step}"))
        at(home, T + HOUR)
        typed(chats, "push cart: yes\npush menu: yes")
    with when("both steps open again, and each is told to wait for the other one's approval"):
        for step in ("cart", "menu"):
            task(home, shop, "reopen", step)
        task(home, shop, "add", "cart", "--after", "SHOP: push menu")
        code, error = task(home, shop, "add", "menu", "--after", "SHOP: push cart", check=False)
    with then("the wait that closes the ring is refused"):
        assert code == 1 and 'can not wait for "SHOP: push cart"' in error
        assert "links lost" not in steps(home)
    with when("a ledger holds that ring anyway"):
        link = {"steps": [{"session": ledger(home, "SHOP")["session"], "text": "push cart"}], "set": T}
        rewrite(home, "SHOP", lambda row: dict(row, after=link) if row["text"] == "menu" else row)
    with then("the roadmap still draws, and the steps in the ring need a look"):
        shown = steps(home)
        assert "? SHOP: cart\n  links lost" in shown and "? SHOP: menu\n  links lost" in shown


def test_a_long_history_does_not_slow_a_read_by_its_square(home, chats):
    with given("a chat with 1000 ended rows, and one step that waits"):
        lobby, shop, docs = start(home, chats, "SHOP", "DOCS")
        task(home, shop, "add", "cart")
        task(home, shop, "add", "test cart", "--after", "SHOP: cart")
        task(home, docs, "done", "page 0")
        data = ledger(home, "DOCS")
        rows = [dict(data["tasks"][0], text=f"page {number}") for number in range(1000)]
        with open(ledger_file(home, "DOCS"), "w", encoding="utf-8") as handle:
            json.dump(dict(data, tasks=rows), handle)
    with when("the board is read once"):
        code = ("import sys, time; sys.path.insert(0, sys.argv[1]); from hub import board; real = board.wait_note\n"
                "looked = []\nboard.wait_note = lambda task: looked.append(1) or real(task)\n"
                "started = time.time(); board.task_ledgers(); print(len(looked), round(time.time() - started, 3))")
        looked, seconds = home.run(["python3", "-I", "-c", code, os.path.join(home.plugin, "lib")]).stdout.split()
        print("one read:", looked, "notes,", seconds, "seconds")
    with then("each row is looked at a few times at most"):
        assert int(looked) <= 3 * 1002, (looked, seconds)


def test_one_message_that_answers_two_rows_does_not_count_for_the_one_behind(home, chats):
    with given("an approval that waits for a decision"):
        lobby, shop = start(home, chats, "SHOP")
        ask(home, shop, "page colour", "Blue", "Red")
        ask(home, shop, "push page", "Yes, push", "Hold", extra=("--approval", "--after", "YOU: page colour"))
        task(home, shop, "add", "push", "--after", "SHOP: push page")
    with when("one message answers both"):
        answer = typed(chats, "page colour: blue\npush page: yes")
    with then("the coordinator reads that the yes does not count, and the roadmap says the same"):
        assert 'needs you "page colour"): blue' in answer and "does not count as a yes" in answer
        assert steps(home) == '! YOU: push page\n  you said "yes" before its turn\n↓ SHOP: push'


def test_nothing_gets_free_by_mistake(home, chats):
    with given("two chats with one name, and rows that wait"):
        lobby, shop, docs, twin = start(home, chats, "SHOP", "DOCS", "TWIN")
        second = chats.start("TWIN-2", title="TWIN", live=True, commands=True)
        for chat in (twin, second):
            task(home, chat, "add", "same")
        task(home, shop, "add", "cart")
        task(home, shop, "add", "test cart", "--after", "SHOP: cart")
        task(home, docs, "add", "notes", "--after", "SHOP: test cart")
    for value in ("SHOP: no such row", "NOBODY: cart", "cart", "TWIN: same", "DOCS: notes", "SHOP: cart"):
        with when(f'"cart" is told to wait for "{value}"'):
            code, error = task(home, shop, "add", "cart", "--after", value, check=False)
        with then("it is refused with the names, and nothing changes"):
            assert code == 1 and f'can not wait for "{value}"' in error, error
            assert "after" not in ledger(home, "SHOP")["tasks"][0]
    with when("an older hub rewrites DOCS without the wait, and notes is written again"):
        rewrite(home, "DOCS", lambda row: {key: value for key, value in row.items() if key != "after"})
        first = steps(home)
        task(home, docs, "add", "other")
    with then("the step needs a look and stays so, until a command sets its wait"):
        assert "? DOCS: notes\n  links lost" in first and "? DOCS: notes\n  links lost" in steps(home)
        task(home, docs, "add", "notes", "--after", "SHOP: test cart")
        assert steps(home) == "● SHOP: cart\n↓ SHOP: test cart\n↓ DOCS: notes"
    with when("the step before it is dropped"):
        task(home, shop, "drop", "test cart")
    with then("the next step needs a look"):
        assert steps(home) == "? DOCS: notes\n  a step before it was dropped"
    with when("that row is gone, and then the wait can not be read"):
        rewrite(home, "SHOP", lambda row: row if row["text"] == "cart" else None)
        gone = steps(home)
        rewrite(home, "DOCS", lambda row: dict(row, after="broken") if row["text"] == "notes" else row)
    with then("it still needs a look, each time with the reason"):
        assert gone == "? DOCS: notes\n  a step before it is gone" and steps(home) == "? DOCS: notes\n  links lost"


def test_a_reopened_row_can_close_a_loop_and_an_older_hub_can_ask_again_without_the_wait(home, chats):
    with given("a step that was done before another step started to wait for it"):
        lobby, shop = start(home, chats, "SHOP")
        task(home, shop, "add", "cart")
        task(home, shop, "add", "test cart", "--after", "SHOP: cart")
        task(home, shop, "done", "test cart")
        task(home, shop, "add", "cart", "--after", "SHOP: test cart")
    with when("the done step is opened again, so both wait for each other"):
        task(home, shop, "reopen", "test cart")
    with then("both need a look, and the links of one clear it"):
        assert steps(home) == "? SHOP: cart\n  links lost\n\n? SHOP: test cart\n  links lost"
        task(home, shop, "add", "cart", "--after", "none")
        assert steps(home) == "● SHOP: cart\n↓ SHOP: test cart"
    with when("an older hub asks a question that waits again, which drops the wait and changes the asked time"):
        ask(home, shop, "push page", "Yes, push", "Hold", extra=("--approval", "--after", "SHOP: cart"))
        rewrite(home, "SHOP", lambda row: row if row["text"] != "push page" else
                {**{key: value for key, value in row.items() if key != "after"}, "asked": T + HOUR})
    with then("the question needs a look, and stays so after the note of a coordinator prompt"):
        assert "? YOU: push page\n  links lost" in steps(home)
        note_waits(home)
        assert "? YOU: push page\n  links lost" in steps(home)
    with when("the notes are gone, the coordinator notes the waits, and an older hub drops the last one"):
        os.remove(os.path.join(home.state, "board", "waits.json"))
        note_waits(home)
        rewrite(home, "SHOP", lambda row: {key: value for key, value in row.items() if key != "after"})
    with then("the step needs a look"):
        assert "? SHOP: test cart\n  links lost" in steps(home)


def test_a_closed_chat_keeps_its_place_and_a_new_chat_with_its_name_can_end_the_old_row(home, chats):
    with given("DOCS waits for a row of SHOP, and SHOP ends"):
        lobby, shop, docs = start(home, chats, "SHOP", "DOCS")
        task(home, shop, "add", "cart")
        task(home, shop, "done", "shelf")
        task(home, docs, "add", "shelf notes", "--after", "SHOP: shelf", "--waits-for", "the printer")
        task(home, docs, "add", "notes", "--after", "SHOP: cart")
        chats.send("SHOP", "SessionEnd", reason="exit")
        shop.end()
    with then("its step needs a look, and the next one still waits"):
        assert "? SHOP: cart\n  chat ended\n↓ DOCS: notes" in steps(home)
    with when("a new chat with that name does the work"):
        new = chats.start("SHOP-2", title="SHOP", live=True, commands=True)
        hint = task(home, new, "done", "cart")
    with then("it reads the command that ends the old row, and that command frees the step"):
        assert 'board task done "cart" --session SHOP`' in hint
        assert '"notes" (DOCS)' in task(home, new, "done", "cart", "--session", "SHOP")
    with when("the board is read nine days later"):
        at(home, T + 9 * DAY)
        home.step("board")
    with then("the closed chat's ledger is still there, because an open step links to it"):
        assert os.path.exists(ledger_file(home, "SHOP")) and "a step before it is gone" not in steps(home)


def test_an_error_in_the_roadmap_never_frees_a_step_or_loses_a_question_or_an_answer(home, chats):
    with given("a step behind a question, and then a roadmap that fails"):
        lobby, shop = start(home, chats, "SHOP")
        ask(home, shop, "push page", "Yes, push", "Hold", extra=("--approval",))
        task(home, shop, "add", "push", "--after", "SHOP: push page")
        ask(home, shop, "page colour", "Blue", "Red", extra=("--after", "SHOP: push page"))
        source = os.path.join(home.plugin, "lib", "hub", "roadmap.py")
        with open(source, encoding="utf-8") as handle:
            whole = handle.read()
        with open(source, "w", encoding="utf-8") as handle:
            handle.write(whole.replace("    marks = {}\n", "    raise RuntimeError\n"))
    with then("the questions show, the step needs a look, and the board still answers"):
        assert "push page" in band(home) and "page colour" in band(home)
        assert "? SHOP: push\n  links lost" in steps(home) and "SHOP" in home.step("board").stdout
    with when("the user types the yes, and SHOP ends another row"):
        answer = typed(chats, "push page: yes")
        printed = task(home, shop, "done", "shelf")
    with then("the answer is kept, and nothing got free"):
        assert "is answered" in answer and ledger(home, "SHOP")["tasks"][0]["state"] == "answered"
        assert printed == "" and "? SHOP: push" in steps(home)
    with when("the roadmap works again"):
        with open(source, "w", encoding="utf-8") as handle:
            handle.write(whole)
    with then("the step is free, and no wait was lost"):
        assert "SHOP: push" not in steps(home) and home.errors() == ""
    with when("only the drawing fails"):
        with open(source, "w", encoding="utf-8") as handle:
            handle.write(whole.replace("    steps = steps_to_draw(ledgers)\n", "    raise RuntimeError\n"))
        failed = home.step("board", "roadmap", check=False)
    with then("the command says so in one line and prints no roadmap"):
        assert (failed.returncode, failed.stdout) == (1, "")
        assert failed.stderr == "hub could not draw the roadmap (RuntimeError). Every row is still in /hub board tasks.\n"


def example(home, chats):
    """The rows of one small job. Returns its chats: a question with a step behind it, a running step with one behind
    it, and a step whose wait was dropped."""
    lobby, shop, guide = start(home, chats, "SHOP", "GUIDE")
    task(home, shop, "now", "cart")
    task(home, shop, "add", "test cart", "--after", "SHOP: cart")
    task(home, shop, "add", "map")
    task(home, guide, "add", "paint", "--after", "SHOP: map")
    task(home, shop, "drop", "map")
    ask(home, shop, "push page", "Yes, push", "Hold", extra=("--approval",))
    task(home, shop, "add", "announce", "--after", "SHOP: push page")
    return lobby, shop, guide


EXAMPLE_A = """1 free, 2 wait, 1 for you now,
1 to check

? GUIDE: paint
  a step before it was dropped

! YOU: push page
↓ SHOP: announce

● SHOP: cart
↓ SHOP: test cart

● free   ↓ waits for the lines above it"""
EXAMPLE_B = """ ? GUIDE: paint
   a step before it was dropped

 ▶ YOU: push page
     ↓
   SHOP: announce

 ● SHOP: cart
     ↓
   SHOP: test cart

▶ your turn  ● running
↓ then  ? needs a check"""


def look(home, value):
    home.step("set", "coordinator.roadmap.look", value)


def test_the_second_look_draws_the_same_steps_with_arrows_only_where_it_is_set(home, chats):
    with given("a question, a running step and a step that needs a look, with no look set"):
        lobby, shop, guide = example(home, chats)
    with then("the roadmap is the first look, and setting it by name changes nothing"):
        assert roadmap(home) == EXAMPLE_A
        look(home, "a")
        assert roadmap(home) == EXAMPLE_A
    with when("the second look is set"):
        look(home, "b")
    with then("the same steps come in the same groups, and the legend names only the marks in it"):
        assert roadmap(home) == EXAMPLE_B
    with when("another step runs in place of the cart, and the step for a look is done"):
        task(home, shop, "now", "sweep")
        task(home, guide, "done", "paint")
    with then("the step shows as one that can start, not as running"):
        assert roadmap(home) == (" ▶ YOU: push page\n     ↓\n   SHOP: announce\n\n ○ SHOP: cart\n     ↓\n   SHOP: test cart\n\n"
                                 "▶ your turn  ○ can start\n↓ then")
    with when("the settings file holds a look that hub does not have"):
        data = home.settings()
        data["flags"]["coordinator.roadmap.look"]["value"] = "c"
        home.write_json(home.user_file, data)
    with then("the roadmap is the first look"):
        assert roadmap(home).startswith("1 free, 2 wait, 1 for you now\n\n! YOU: push page\n↓ SHOP: announce")
    with when("nothing waits any more"):
        for name in ("test cart", "announce"):
            task(home, shop, "done", name)
    with then("no look draws anything"):
        for value in ("a", "b", "both"):
            look(home, value)
            assert roadmap(home) == NO_ROADMAP


def test_an_arrow_in_the_second_look_claims_only_the_step_right_above(home, chats):
    with given("steps that wait for one row, for two, for a row of another group and for something outside the board"):
        lobby, shop, docs = start(home, chats, "SHOP", "DOCS")
        look(home, "b")
        task(home, shop, "add", "print menu", "--waits-for", "the printer")
        alone = roadmap(home)
        task(home, shop, "add", "cart")
        task(home, shop, "add", "test cart", "--after", "SHOP: cart")
        task(home, shop, "add", "write help", "--after", "SHOP: cart")
        task(home, shop, "add", "release", "--after", "SHOP: test cart", "--after", "SHOP: write help")
        task(home, shop, "add", "send news", "--after", "SHOP: cart")
        task(home, docs, "add", "thank all", "--after", "SHOP: send news", "--waits-for", "the new sign")
    with then("a wait outside the board has no arrow, and with no mark in the drawing there is no legend"):
        assert alone == "   SHOP: print menu\n   waits for the printer"
    with and_("a step that waits for more than the line above it names each one, and an arrow stands only below its wait"):
        blocks = roadmap(home).split("\n\n")
        assert sorted(blocks[:-1]) == sorted([
            alone, " ○ SHOP: cart\n     ↓\n   SHOP: send news\n     ↓\n   DOCS: thank all\n   also waits for the new sign",
            "   SHOP: test cart\n   after cart",
            "   SHOP: write help\n   after cart\n     ↓\n   SHOP: release\n   after test cart\n   after write help"]), blocks
        assert blocks[-1] == "○ can start\n↓ then"
    with when("the ledger of DOCS holds two steps that wait for each other"):
        row = ledger(home, "DOCS")["tasks"][0]
        ring = [dict(row, text=name, after={"steps": [{"session": SESSIONS["DOCS"], "text": other}], "set": T})
                for name, other in (("notes", "index"), ("index", "notes"))]
        with open(ledger_file(home, "DOCS"), encoding="utf-8") as handle:
            data = json.load(handle)
        with open(ledger_file(home, "DOCS"), "w", encoding="utf-8") as handle:
            json.dump(dict(data, tasks=ring), handle)
    with then("both need a check, with no arrow between them"):
        assert roadmap(home).startswith(" ? DOCS: index\n   links lost\n\n ? DOCS: notes\n   links lost\n\n")
    with when("a chain of 35 steps comes, after every other row is gone"):
        rewrite(home, "DOCS", lambda row: None)
        rewrite(home, "SHOP", lambda row: None)
        for number in range(1, 36):
            task(home, shop, "add", f"part {number}", *(("--after", f"SHOP: part {number - 1}") if number > 1 else ()))
        cut, whole = roadmap(home), roadmap(home, "--all")
    with then("the steps stop at 30 lines with the count of the rest, and --all shows each one"):
        shown = cut.split("\n\n")[0].splitlines()
        assert len(shown) == 30 and shown[-2:] == ["   SHOP: part 15", "+ 20 more steps"], cut
        assert all(f"SHOP: part {number}\n" in whole for number in range(1, 36)) and "more steps" not in whole


def test_a_cut_drawing_names_no_mark_that_fell_off(home, chats):
    with given("the second look, a chain of 20 steps, and a step that can start in a group below the cut"):
        lobby, shop = start(home, chats, "SHOP")
        look(home, "b")
        task(home, shop, "now", "part 1")
        for number in range(2, 21):
            task(home, shop, "add", f"part {number}", "--after", f"SHOP: part {number - 1}")
        at(home, T + HOUR)
        task(home, shop, "add", "shelf")
        task(home, shop, "add", "test shelf", "--after", "SHOP: shelf")
    with then("the legend leaves its mark out, and --all has it"):
        assert roadmap(home).endswith("\n+ 7 more steps\n\n● running\n↓ then"), roadmap(home)
        assert roadmap(home, "--all").endswith("\n\n● running  ○ can start\n↓ then")

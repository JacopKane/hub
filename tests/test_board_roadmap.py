"""The roadmap of steps that wait, through the board step.

A row can wait for other rows, or for something outside the board. hub works out which steps are free, shows
each one as a plain sentence, and lets a public step go on only after a clear yes from the user. Chats are real stand-in
processes with invented names, LOBBY is the coordinator, and at() sets the clock.
"""
import json
import os
import re
import shlex
import time

import pytest

from chats import SESSIONS, Chats
from steps import and_, given, then, when
from test_roadmap_sentences import NO_DATE, for_user, nothing_needs_you, question, questions, section

T = 1_800_000_000
HOUR = 3600
DAY = 86400
TYPED = "the user's typed message"
WIDE = "看板を店の入口に置いて、写真を撮って、案内を書く"
NO_ROADMAP = "Nothing needs you, and no chat has an open step right now."


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def at(home, moment):
    home.env["HUB_NOW"] = str(moment)
    home.env["HUB_TEST_NOW"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


def start(home, chats, *names):
    home.env["TZ"] = "UTC"
    home.install()
    home.step("on", "coordinator")
    home.step("set", "coordinator.name", "LOBBY")
    home.step("on", "chat_board")
    at(home, T)
    return [chats.start(name, title=name, live=True, commands=True) for name in ("LOBBY", *names)]


def task(home, chat, *args, check=True):
    """`board task` as the chat's own child. Returns what it printed, or (code, errors) without check."""
    code, out, err = chat.run(["env", "TZ=UTC", f"HUB_NOW={home.env['HUB_NOW']}", "python3",
                               os.path.join(home.plugin, "lib", "hub_switch.py"), "board", "task", *args])
    assert not check or code == 0, out + err
    return out if check else (code, err)


def ask(home, chat, name, *labels, question=None, extra=()):
    pairs = [part for label in labels for part in ("--option", label, "it goes on")]
    return task(home, chat, "ask", name, "--question", question or f"May {name} go on?", *pairs, *extra)


def roadmap(home, *extra):
    """What `board roadmap` prints: the view the coordinator shows when the user asks for all steps."""
    return home.step("board", "roadmap", *extra).stdout.rstrip("\n")


def steps(home, *extra):
    """The sentences under No date yet, each without its dash."""
    return [line[2:] for line in section(roadmap(home, *extra), NO_DATE)]


def in_order(lines, *expected):
    """Whether the lines hold each expected line once, in this order."""
    places = [lines.index(line) if lines.count(line) == 1 else -1 for line in expected]
    return -1 not in places and places == sorted(places)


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
        task(home, shop, "now", "cart", "--sees", "the new cart")
        assert steps(home) == ["Next, you see the new cart. SHOP is working on it now."] and nothing_needs_you(roadmap(home))
        assert not os.path.exists(os.path.join(home.state, "board", "waits.json"))
        assert '"test cart" still waits for "cart" (SHOP).' in task(home, shop, "add", "test cart", "--after", "SHOP: cart",
                                                                    "--sees", "the tested cart")
        ask(home, guide, "publish page", "Yes, publish", "Hold", extra=("--approval", "--after", "SHOP: test cart"))
        task(home, docs, "add", "announce page", "--after", "YOU: publish page", "--sees", "the page news")
    with then("the steps read in their order, the question is asked only after the test, and it stays off the band"):
        assert steps(home) == ["Next, you see the new cart. SHOP is working on it now.",
                               "After you see the new cart, you see the tested cart.",
                               "LOBBY asks you once you see the tested cart. Then you see the page news."]
        assert nothing_needs_you(roadmap(home))
        prompt = typed(chats, "status")
        assert "publish page" not in band(home) + prompt and "Some steps wait for others" not in prompt
    with when("SHOP ends both its steps"):
        at(home, T + HOUR)
        freed = task(home, shop, "done", "cart")
        at(home, T + 5 * HOUR)
        last = task(home, shop, "done", "test cart")
    with then("each end names only the step it freed, and the question shows once it is the user's turn"):
        assert 'free now: "test cart" (SHOP). Tell the coordinator' in freed and "publish page" not in freed
        assert '"publish page" (GUIDE)' in last
        shown = roadmap(home)
        assert questions(shown) == ["- May publish page go on? Asked today. When you answer, you see the page news."]
        assert section(shown, NO_DATE) == [] and "publish page" in band(home)
    with when("the user types a plain yes by its name"):
        answer = typed(chats, "publish page: yes")
    with then("the answer goes to GUIDE, the last step is free, and no roadmap is left"):
        assert "is answered" in answer and nothing_needs_you(roadmap(home))
        assert steps(home) == ["Next, you see the page news. DOCS can start it now."]
        assert home.errors() == ""


def test_every_open_step_shows_once_below_the_steps_it_waits_for_and_odd_text_stays_in_its_line(home, chats):
    cart, tested, help_page = ("Next, you see the cart. SHOP can start it now.",
                               "After you see the cart, you see the tested cart.",
                               "After you see the cart, you see the help page.")
    guide = "the guide ''' for every - visitor of the shop window"
    with given("a chat with a long name, and two steps that wait for one"):
        lobby, shop, long_name = start(home, chats, "SHOP", "window-display-one")
        task(home, shop, "add", "cart", "--sees", "the cart")
        task(home, shop, "add", "test cart", "--after", "SHOP: cart", "--sees", "the tested cart")
        task(home, shop, "add", "write help", "--after", "SHOP: cart", "--sees", "the help page")
        task(home, shop, "add", "release", "--after", "SHOP: test cart", "--after", "SHOP: write help",
             "--sees", "the release")
    with then("each step stands below the steps it waits for, and a step that waits for two names both"):
        assert steps(home) == [cart, tested, help_page,
                               "After you see the tested cart and the help page, you see the release."]
    with when("a second chain joins, with backticks and a line break in what the user sees"):
        task(home, long_name, "add", "guide", "--sees", "the guide ``` for every\n- visitor of the shop window")
        task(home, long_name, "add", "check guide", "--after", "window-display-one: guide", "--sees", "the checked guide")
        task(home, shop, "add", "release", "--after", "window-display-one: check guide")
    with then("the release now counts three steps, and no text can end the block or pass as a step"):
        lines, release = steps(home), "After 3 earlier steps are done, you see the release."
        first, checked = (f"Next, you see {guide}. window-display-one can start it now.",
                          f"After you see {guide}, you see the checked guide.")
        assert in_order(lines, cart, tested, help_page, release) and in_order(lines, first, checked, release), lines
        assert len(lines) == 6 and "`" not in roadmap(home)
    with when("a step waits for two steps of two groups"):
        task(home, shop, "add", "send news", "--after", "SHOP: cart", "--after", "window-display-one: guide",
             "--sees", "the shop news")
    with then("the shared steps show once, and the new step names both"):
        both = steps(home)
        assert in_order(both, cart, f"After you see the cart and {guide}, you see the shop news.") and len(both) == 7
    with when("another chain has 35 steps"):
        for number in range(1, 36):
            after = ("--after", f"SHOP: part {number - 1}") if number > 1 else ()
            task(home, shop, "add", f"part {number}", *after, "--sees", f"shelf {number}")
        shown, whole = steps(home), steps(home, "--all")
    with then("every step shows, with --all and without, each once and in its order"):
        chain = ["Next, you see shelf 1. SHOP can start it now.",
                 *(f"After you see shelf {number - 1}, you see shelf {number}." for number in range(2, 36))]
        assert shown == whole and len(shown) == 42 and in_order(shown, *chain) and set(both) <= set(shown), shown
        assert "more steps" not in roadmap(home)


def test_an_outside_wait_and_each_none_clears_only_its_own_kind(home, chats):
    with given("a running row that gets an outside wait, and one with both kinds"):
        lobby, shop = start(home, chats, "SHOP")
        task(home, shop, "now", "restart", "--sees", "the restarted till")
        task(home, shop, "add", "restart", "--waits-for", "the bank's `letter`")
        assert ledger(home, "SHOP")["tasks"][0]["state"] == "queued"
        task(home, shop, "add", "reopen", "--after", "SHOP: restart", "--waits-for", "the new sign",
             "--sees", "the reopened shop")
    with then("the outside wait opens its line, and the step behind it also names its own outside wait"):
        waiting = "After you see the restarted till, you see the reopened shop. Also waits for: the new sign. No date yet."
        assert steps(home) == ["Waits for: the bank's 'letter'. Then you see the restarted till. No date yet.", waiting]
    with when("two days pass, reopen runs while it waits, and then another row takes its place"):
        at(home, T + 2 * DAY)
        kept = task(home, shop, "now", "reopen")
        running = steps(home)
        task(home, shop, "now", "sweep")
    with then("its waits stayed, and did not count while it ran"):
        assert '"restart" (SHOP), the new sign' in kept
        assert "Next, you see the reopened shop. SHOP is working on it now." in running and waiting in steps(home)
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
    """Ask one question with one step behind it, answer it, and return the view's line about that step."""
    ask(home, docs, name, *labels, question=question, extra=extra)
    task(home, docs, "add", f"go {name}", "--after", f"DOCS: {name}", "--sees", f"the {name} push")
    if answer == "done":
        task(home, docs, "done", name)
    elif by is None:
        typed(chats, f"{name}: {answer}")
    else:
        task(home, by, "answer", name, answer)
    shown = [line for line in steps(home) if f"the {name} push" in line]
    task(home, docs, "drop", f"go {name}")
    return shown[0] if len(shown) == 1 else shown


def test_only_a_clear_yes_from_the_user_frees_the_next_step(home, chats):
    lobby, docs = start(home, chats, "DOCS")
    flag, yes_hold = ("--approval",), ("Yes, push it", "Hold")
    not_yes, not_option = 'Your answer "{}" is not a clear yes', 'Your answer "{}" is not one of the options'
    own_answer, own_yes = "An earlier question needs your own answer", "An earlier question needs your own yes"
    closed = "An earlier question was closed without your yes"
    cases = [
        ("alpha", yes_hold, "yes", {"extra": flag}, None),
        ("bravo", yes_hold, "Not yet, change it", {"extra": flag}, not_yes.format("Not yet, change it")),
        ("charlie", ("Hold", "Yes, push it"), "first", {"extra": flag}, not_yes.format("first")),
        ("delta", yes_hold, "first", {"extra": flag}, None),
        ("echo", yes_hold, "done", {"extra": flag}, closed),
        ("foxtrot", yes_hold, "Hold", {}, not_yes.format("Hold")),
        ("golf", ("Merge it", "Change it first"), "Merge it", {}, not_yes.format("Merge it")),
        ("hotel", ("Merge it", "Change it first"), "Change it first", {}, not_yes.format("Change it first")),
        ("india", ("Blue", "Change it first"), "Change it first", {}, None),
        ("juliet", ("Blue", "Red"), "neither one", {}, not_option.format("neither one")),
        ("kilo", ("Yes, now", "Yes, at noon"), "Yes, now", {}, not_yes.format("Yes, now")),
        ("lima", yes_hold, "yes", {"extra": flag, "by": docs}, own_yes),
        ("mike", yes_hold, "Yes, push it", {"extra": flag, "by": lobby}, None),
        ("tango", yes_hold, "go ahead and push it now", {"extra": flag, "by": docs}, own_answer),
        ("uniform", yes_hold, "Hold", {"extra": flag, "by": lobby}, not_yes.format("Hold")),
        ("victor", ("Blue", "Red"), "neither one", {"by": docs}, own_answer),
        ("whiskey", ("Blue", "Red"), "Blue", {"by": docs}, None),
        ("november", ("Blue", "Red"), "Blue", {"question": "Which one do I post?"}, not_yes.format("Blue")),
        ("oscar", ("Tonight", "Tomorrow"), "Tonight", {"question": "When do I deploy?"}, not_yes.format("Tonight")),
        ("papa", ("Tonight", "Tomorrow"), "done", {"question": "When do I deploy?"}, closed),
        ("quebec", ("Upload it", "Change it first"), "Upload it", {}, not_yes.format("Upload it")),
        ("romeo", ("Yes, push it (not recommended)", "Hold (recommended)"), "recommended", {"extra": flag},
         not_yes.format("recommended")),
    ]
    for name, labels, answer, extra, why in cases:
        with when(f'the answer to "{name}" with {labels} is "{answer}", {sorted(extra)}'):
            shown = push_after(home, chats, docs, name, labels, answer, **extra)
        with then(f"the next step is {'free' if why is None else 'for a look'}"):
            assert shown == (f"Next, you see the {name} push. DOCS can start it now." if why is None else
                             f"{why}, so you do not see the {name} push yet."), shown
    with when("LOBBY reopens the yes that DOCS recorded and records it itself"):
        task(home, docs, "add", "ship", "--after", "DOCS: lima", "--sees", "the shipped docs")
        assert f"{own_yes}, so you do not see the shipped docs yet." in steps(home)
        task(home, lobby, "reopen", "lima", "--chat", "DOCS")
        task(home, lobby, "answer", "lima", "yes")
    with then("the step is free"):
        assert steps(home) == ["Next, you see the shipped docs. DOCS can start it now."]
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
        task(home, shop, "now", "cart", "--sees", "the new cart")
        ask(home, shop, "push page", "Yes, push", "Hold", extra=("--approval", "--after", "SHOP: cart"))
        ask(home, shop, "page colour", "Blue", "Red", extra=("--after", "SHOP: cart"))
        task(home, shop, "add", "push", "--after", "SHOP: push page", "--sees", "the pushed page")
        task(home, shop, "add", "paint", "--after", "SHOP: page colour", "--sees", "the painted page")
        running, held = ("Next, you see the new cart. SHOP is working on it now.",
                         "LOBBY asks you once you see the new cart. Then you see the pushed page.")
        paint, push = ("Next, you see the painted page. SHOP can start it now.",
                       "Next, you see the pushed page. SHOP can start it now.")
        again = ("- May push page go on? Asked today. When you answer, you see the pushed page. "
                 "Your yes came before its turn, so say it again now.")
    with when("the user answers both early"):
        at(home, T + HOUR)
        early, colour = typed(chats, "push page: yes"), typed(chats, "page colour: blue")
    with then("the yes is not sent on and its step still waits, and the decision is sent on and frees its step"):
        assert "does not count as a yes, so do not send it on" in early and '"cart" (SHOP)' in early
        assert "From the user" not in early and 'needs you "page colour"): blue' in colour
        assert "--after none" not in early  # the cart can still end by itself
        assert sorted(steps(home)) == sorted([running, held, paint]) and in_order(steps(home), running, held)
        assert nothing_needs_you(roadmap(home)) and "push page" not in band(home)
    with when("the cart is done, and the links of the yes get an outside wait that ends later"):
        at(home, T + 2 * HOUR)
        task(home, shop, "done", "cart")
        back = roadmap(home)
        task(home, shop, "add", "push page", "--waits-for", "the bank")
        at(home, T + 3 * HOUR)
        task(home, shop, "add", "push page", "--waits-for", "none")
    with then("the question is back with the words, both times, and nothing got free"):
        assert back == roadmap(home) and questions(back) == [again] and section(back, NO_DATE) == [f"- {paint}"]
        assert "push page" in band(home)
    with when("the user says yes in its turn"):
        assert "is answered" in typed(chats, "push page: yes")
    with then("the step is free"):
        assert sorted(steps(home)) == sorted([paint, push]) and nothing_needs_you(roadmap(home))
        assert '"waits"' not in json.dumps(ledger(home, "SHOP"))
    with when("the cart is opened again before the push"):
        at(home, T + 4 * HOUR)
        task(home, shop, "reopen", "cart")
    with then("the push waits again, and the yes was for the old cart, so it has to come again"):
        assert in_order(steps(home), running, held) and nothing_needs_you(roadmap(home))
        at(home, T + 5 * HOUR)
        task(home, shop, "done", "cart")
        assert questions(roadmap(home)) == [again]
    with when("the user says yes, the push ends, and later there is a new cart"):
        at(home, T + 6 * HOUR)
        typed(chats, "push page: yes")
        task(home, shop, "done", "push")
        task(home, shop, "add", "cart")
    with then("the finished yes does not come back"):
        assert nothing_needs_you(roadmap(home)) and "push page" not in band(home)
        assert not any("the pushed page" in line for line in steps(home))


def test_only_the_users_own_record_passes_as_the_users(home, chats):
    with given("a chat whose name is what hub writes for the user's typed answers, and two pushes behind approvals"):
        lobby, shop, docs = start(home, chats, "SHOP", "DOCS")
        odd = chats.start("ODD", title=TYPED, live=True, commands=True)
        for name in ("push page", "push menu"):
            ask(home, shop, name, "Yes, push", "Hold", extra=("--approval",))
            task(home, shop, "add", f"go {name}", "--after", f"SHOP: {name}", "--sees", f"the {name.split()[1]} push")
    with when("that chat records one yes, and the user types the other"):
        task(home, odd, "answer", "push page", "yes")
        typed(chats, "push menu: yes")
    with then("only the typed yes frees its step, and the other one is not shown as the user's"):
        own = "An earlier question needs your own answer, so you do not see the {} push yet."
        assert sorted(steps(home)) == sorted([own.format("page"), "Next, you see the menu push. SHOP can start it now."])
    with when("an older hub writes the typed answer again, which drops the new marker"):
        rewrite(home, "SHOP", lambda row: {key: value for key, value in row.items() if key != "typed"})
    with then("hub is in doubt, so that yes does not count either"):
        assert own.format("menu") in steps(home)
    with when("the coordinator opens it again and records the yes itself"):
        task(home, lobby, "reopen", "push menu", "--chat", "SHOP")
        task(home, lobby, "answer", "push menu", "yes")
    with then("the step is free"):
        assert "Next, you see the menu push. SHOP can start it now." in steps(home)
    with when("DOCS answers an approval before its turn, and then its turn comes"):
        task(home, shop, "add", "cart")
        ask(home, shop, "send news", "Yes, send", "Hold", extra=("--approval", "--after", "SHOP: cart"))
        early = task(home, docs, "answer", "send news", "go ahead")
        task(home, shop, "done", "cart")
    with then("the reply names DOCS and not the user, and the view asks for the user's own yes"):
        assert 'The chat "DOCS" answered "send news" of SHOP before its turn' in early and "The user" not in early
        shown = roadmap(home)
        assert question(shown, "May send news go on?") == ("- May send news go on? Asked today. "
                                                           "A yes came before its turn, so give your own yes now.")
        assert "DOCS" not in "\n".join(for_user(shown))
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
    with and_("so do the coordinator's line and the reply to an early answer, and the view names no chat"):
        prompt = typed(chats, "status")
        assert '''because chat "DOCS" said "ok' and the user said 'yes, 'push' it"''' in prompt, prompt
        shown = roadmap(home, "--all")
        lines, text = steps(home, "--all"), "\n".join(for_user(shown))
        assert question(shown, "May map colour go on?") == (
            "- May map colour go on? Asked today. An earlier question needs your own answer, so SHOP cannot go on "
            "with a step it has not described yet."), shown
        assert question(shown, "May sign colour go on?") == (
            "- May sign colour go on? Asked today. An earlier question needs your own yes, so SHOP cannot go on "
            "with a step it has not described yet."), shown
        assert not any("colour" in line or "cannot go on" in line for line in lines), shown
        assert "A yes came before its turn, so give your own yes now." in question(shown, "May send card go on?")
        assert not any(name in text for name in ("DOCS", "The user", '"you"', "MAP", "said")), shown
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
        why = "an earlier step was dropped, check it"
        assert f"page colour · GUIDE · waits on you · {why}" in band(home)
        for days in (0, 1, 3):  # on the later days the user is back after a long silence, so the prompt names it again
            at(home, T + days * DAY)
            prompt = typed(chats, "status")
            assert f"page colour · GUIDE · waits on you · {why}" in band(home)
            assert '"page colour" from GUIDE' in prompt and f"it needs a look first, because {why}" in prompt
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
    with and_("the view keeps the question under Needs you, says there why it waits, and does not list it again"):
        shown = roadmap(home)
        assert question(shown, "May page size go on?") == (
            "- May page size go on? Asked on 18 Jan. An earlier question needs your own yes, so GUIDE cannot go on "
            "with a step it has not described yet."), shown
        assert not any("GUIDE" in line for line in steps(home)), shown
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
        task(home, shop, "add", "push", "--after", "SHOP: push page", "--sees", "the pushed page")
        task(home, shop, "drop", "cart")
        early = typed(chats, "push page: yes")
    with then("the line says what has to be looked at first"):
        assert '"cart" (SHOP), the bank, and an earlier step was dropped, check it' in early
        assert "push page · SHOP · waits on you · an earlier step was dropped, check it" in band(home)
    with and_("it names the command that takes the wait for that step away"):
        way_out = re.search(r"`[^`]* board task (add 'push page' --after none --chat=SHOP)`", early)
        assert way_out and "the next yes counts when no other wait is left" in early, early
    with when("the coordinator runs that command, and the user says yes while the bank is still open"):
        assert '"push page" still waits for the bank.' in task(home, lobby, *shlex.split(way_out.group(1)))
        bank = typed(chats, "push page: yes")
    with then("the yes is still early, and the bank can end by itself"):
        assert "before its turn, because it still waits for the bank. " in bank and "--after none" not in bank
    with when("the bank ends"):
        task(home, lobby, "add", "push page", "--waits-for", "none", "--chat", "SHOP")
    with then("the old yes does not count, and the next one does"):
        assert "When you answer, you see the pushed page." in question(roadmap(home), "May push page go on?")
        assert not any("the pushed page" in line for line in steps(home))
        assert "is answered" in typed(chats, "push page: yes")
        assert "Next, you see the pushed page. SHOP can start it now." in steps(home)


def test_a_ring_through_two_answered_approvals_is_a_loop(home, chats):
    with given("two approvals that the user answered in their turn, each after a step that was done"):
        lobby, shop = start(home, chats, "SHOP")
        for step, question in (("cart", "push cart"), ("menu", "push menu")):
            task(home, shop, "add", step, "--sees", f"the {step}")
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
        assert "hub no longer knows" not in roadmap(home)
    with when("a ledger holds that ring anyway"):
        link = {"steps": [{"session": ledger(home, "SHOP")["session"], "text": "push cart"}], "set": T}
        rewrite(home, "SHOP", lambda row: dict(row, after=link) if row["text"] == "menu" else row)
    with then("the roadmap still shows, and the steps in the ring need a look"):
        lost = "hub no longer knows which steps come before it, so you do not see the {} yet."
        assert sorted(steps(home)) == [lost.format("cart"), lost.format("menu")]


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
        task(home, shop, "add", "push", "--after", "SHOP: push page", "--sees", "the pushed page")
    with when("one message answers both"):
        answer = typed(chats, "page colour: blue\npush page: yes")
    with then("the coordinator reads that the yes does not count, and the roadmap says the same"):
        assert 'needs you "page colour"): blue' in answer and "does not count as a yes" in answer
        shown = roadmap(home)
        assert questions(shown) == ["- May push page go on? Asked today. When you answer, you see the pushed page. "
                                    "Your yes came before its turn, so say it again now."]
        assert section(shown, NO_DATE) == []


def test_nothing_gets_free_by_mistake(home, chats):
    with given("two chats with one name, and rows that wait"):
        lobby, shop, docs, twin = start(home, chats, "SHOP", "DOCS", "TWIN")
        second = chats.start("TWIN-2", title="TWIN", live=True, commands=True)
        for chat in (twin, second):
            task(home, chat, "add", "same")
        task(home, shop, "add", "cart", "--sees", "the cart")
        task(home, shop, "add", "test cart", "--after", "SHOP: cart", "--sees", "the tested cart")
        task(home, docs, "add", "notes", "--after", "SHOP: test cart", "--sees", "the notes")
        lost, dropped, gone_line = (f"{reason}, so you do not see the notes yet." for reason in (
            "hub no longer knows which steps come before it", "An earlier step was dropped", "An earlier step is gone"))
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
        assert lost in first and lost in steps(home)
        task(home, docs, "add", "notes", "--after", "SHOP: test cart")
        assert in_order(steps(home), "Next, you see the cart. SHOP can start it now.",
                        "After you see the cart, you see the tested cart.", "After you see the tested cart, you see the notes.")
    with when("the step before it is dropped"):
        task(home, shop, "drop", "test cart")
    with then("the next step needs a look"):
        assert dropped in steps(home) and not any("the tested cart" in line for line in steps(home))
    with when("that row is gone, and then the wait can not be read"):
        rewrite(home, "SHOP", lambda row: row if row["text"] == "cart" else None)
        gone = steps(home)
        rewrite(home, "DOCS", lambda row: dict(row, after="broken") if row["text"] == "notes" else row)
    with then("it still needs a look, each time with the reason"):
        assert gone_line in gone and lost in steps(home)


def test_a_reopened_row_can_close_a_loop_and_an_older_hub_can_ask_again_without_the_wait(home, chats):
    lost = "hub no longer knows which steps come before it, so you do not see {} yet."
    with given("a step that was done before another step started to wait for it"):
        lobby, shop = start(home, chats, "SHOP")
        task(home, shop, "add", "cart", "--sees", "the cart")
        task(home, shop, "add", "test cart", "--after", "SHOP: cart", "--sees", "the tested cart")
        task(home, shop, "done", "test cart")
        task(home, shop, "add", "cart", "--after", "SHOP: test cart")
    with when("the done step is opened again, so both wait for each other"):
        task(home, shop, "reopen", "test cart")
    with then("both need a look, and the links of one clear it"):
        assert sorted(steps(home)) == sorted([lost.format("the cart"), lost.format("the tested cart")])
        task(home, shop, "add", "cart", "--after", "none")
        assert steps(home) == ["Next, you see the cart. SHOP can start it now.",
                               "After you see the cart, you see the tested cart."]
    with when("an older hub asks a question that waits again, which drops the wait and changes the asked time"):
        ask(home, shop, "push page", "Yes, push", "Hold", extra=("--approval", "--after", "SHOP: cart", "--sees",
                                                                  "the pushed page"))
        rewrite(home, "SHOP", lambda row: row if row["text"] != "push page" else
                {**{key: value for key, value in row.items() if key != "after"}, "asked": T + HOUR})
    with then("the question needs a look under Needs you, which says why, and stays so after the note of a "
              "coordinator prompt"):
        entry = f"- May push page go on? Asked today. {lost.format('the pushed page')}"
        assert question(roadmap(home), "May push page go on?") == entry
        assert not any("the pushed page" in line for line in steps(home))
        note_waits(home)
        assert question(roadmap(home), "May push page go on?") == entry
    with when("the notes are gone, the coordinator notes the waits, and an older hub drops the last one"):
        os.remove(os.path.join(home.state, "board", "waits.json"))
        note_waits(home)
        rewrite(home, "SHOP", lambda row: {key: value for key, value in row.items() if key != "after"})
    with then("the step needs a look"):
        assert lost.format("the tested cart") in steps(home)


def test_a_row_name_with_shell_signs_never_runs_when_a_chat_copies_the_command_that_ends_an_old_row(home, chats):
    odd_row = "cart's $(touch owned) `touch owned`"
    with given("a step waits for a row of SHOP whose name holds a quote, a substitution and backticks, and SHOP ends"):
        lobby, shop, docs = start(home, chats, "SHOP", "DOCS")
        task(home, shop, "add", odd_row)
        task(home, docs, "add", "notes", "--after", f"SHOP: {odd_row}")
        chats.send("SHOP", "SessionEnd", reason="exit")
        shop.end()
    with when("a new chat with that name does the work and runs the suggested command in a shell as it stands"):
        new = chats.start("SHOP-2", title="SHOP", live=True, commands=True)
        hint = task(home, new, "done", odd_row)
        command = re.search(r"`(python3 .* board task done .* --session SHOP)`", hint).group(1)
        code, out, err = new.run(["env", f"HUB_NOW={home.env['HUB_NOW']}", "bash", "-c", f"cd '{home.root}'; {command}"])
    with then("the old row ends and frees the step, and nothing in the name ran"):
        assert code == 0 and '"notes" (DOCS)' in out, out + err
        assert not os.path.exists(os.path.join(home.root, "owned"))


def test_a_closed_chat_keeps_its_place_and_a_new_chat_with_its_name_can_end_the_old_row(home, chats):
    with given("DOCS waits for a row of SHOP, and SHOP ends"):
        lobby, shop, docs = start(home, chats, "SHOP", "DOCS")
        task(home, shop, "add", "cart", "--sees", "the cart")
        task(home, shop, "done", "shelf")
        task(home, docs, "add", "shelf notes", "--after", "SHOP: shelf", "--waits-for", "the printer")
        task(home, docs, "add", "notes", "--after", "SHOP: cart", "--sees", "the notes")
        chats.send("SHOP", "SessionEnd", reason="exit")
        shop.end()
    with then("its step leaves the view, and the next one still waits for an earlier step of SHOP"):
        drawn = steps(home)
        assert "After an earlier step of SHOP is done, you see the notes." in drawn, drawn
        assert not any("the cart" in line for line in drawn), drawn
    with when("a new chat with that name does the work"):
        new = chats.start("SHOP-2", title="SHOP", live=True, commands=True)
        hint = task(home, new, "done", "cart")
    with then("it reads the command that ends the old row, and that command frees the step"):
        assert "board task done cart --session SHOP`" in hint
        assert '"notes" (DOCS)' in task(home, new, "done", "cart", "--session", "SHOP")
    with when("the board is read nine days later"):
        at(home, T + 9 * DAY)
        home.step("board")
    with then("the closed chat's ledger is still there, because an open step links to it"):
        assert os.path.exists(ledger_file(home, "SHOP")) and "An earlier step is gone" not in roadmap(home)


def test_an_error_in_the_roadmap_never_frees_a_step_or_loses_a_question_or_an_answer(home, chats):
    with given("a step behind a question, and then a roadmap that fails"):
        lobby, shop = start(home, chats, "SHOP")
        ask(home, shop, "push page", "Yes, push", "Hold", extra=("--approval",))
        task(home, shop, "add", "push", "--after", "SHOP: push page", "--sees", "the pushed page")
        task(home, shop, "add", "shelf")
        lost = "hub no longer knows which steps come before it, so you do not see the pushed page yet."
        ask(home, shop, "page colour", "Blue", "Red", extra=("--after", "SHOP: push page"))
        source = os.path.join(home.plugin, "lib", "hub", "roadmap.py")
        with open(source, encoding="utf-8") as handle:
            whole = handle.read()
        with open(source, "w", encoding="utf-8") as handle:
            handle.write(whole.replace("    marks = {}\n", "    raise RuntimeError\n"))
    with then("the questions show, the step needs a look, and the board still answers"):
        assert "push page" in band(home) and "page colour" in band(home)
        assert lost in steps(home) and "SHOP" in home.step("board").stdout
    with when("the user types the yes, and SHOP ends another row"):
        answer = typed(chats, "push page: yes")
        printed = task(home, shop, "done", "shelf")
    with then("the answer is kept, and nothing got free"):
        assert "is answered" in answer and ledger(home, "SHOP")["tasks"][0]["state"] == "answered"
        assert printed == "" and lost in steps(home)
    with when("the roadmap works again"):
        with open(source, "w", encoding="utf-8") as handle:
            handle.write(whole)
    with then("the step is free, and no wait was lost"):
        assert "Next, you see the pushed page. SHOP can start it now." in steps(home) and home.errors() == ""
    with when("only the drawing fails"):
        with open(source, "w", encoding="utf-8") as handle:
            handle.write(whole.replace("    steps = view_steps(ledgers, ended)\n", "    raise RuntimeError\n"))
        failed = home.step("board", "roadmap", check=False)
    with then("the command says so in one line and prints no roadmap"):
        assert (failed.returncode, failed.stdout) == (1, "")
        assert failed.stderr == "hub could not draw the roadmap (RuntimeError). Every row is still in /hub board tasks.\n"


def test_the_roadmap_still_draws_with_the_default_coordinator_name_when_resolving_the_flags_fails(home, chats):
    with given("SHOP has a step with nothing for the user, and the coordinator is named LOBBY"):
        lobby, shop = start(home, chats, "SHOP")
        task(home, shop, "add", "shelf")
        assert "For LOBBY only, not for the user." in roadmap(home)
    with when("resolving the flags fails while the roadmap is drawn"):
        source = os.path.join(home.plugin, "lib", "hub", "resolve.py")
        with open(source, encoding="utf-8") as handle:
            whole = handle.read()
        with open(source, "w", encoding="utf-8") as handle:
            handle.write(whole.replace('    """The resolved data for a working folder.\n',
                                       '    raise OSError\n    """The resolved data for a working folder.\n'))
        drawn = home.step("board", "roadmap", check=False)
    with then("it still draws, and the line for the coordinator uses the default name"):
        assert (drawn.returncode, drawn.stderr) == (0, "")
        assert "For HUB only, not for the user." in drawn.stdout and "SHOP: shelf" in drawn.stdout


def example(home, chats):
    """The rows of one small job. Returns its chats: a question with a step behind it, a running step with one behind
    it, and a step whose wait was dropped."""
    lobby, shop, guide = start(home, chats, "SHOP", "GUIDE")
    task(home, shop, "now", "cart", "--sees", "the new cart")
    task(home, shop, "add", "test cart", "--after", "SHOP: cart", "--sees", "the tested cart")
    task(home, shop, "add", "map")
    task(home, guide, "add", "paint", "--after", "SHOP: map", "--sees", "the painted sign")
    task(home, shop, "drop", "map")
    ask(home, shop, "push page", "Yes, push", "Hold", extra=("--approval",))
    task(home, shop, "add", "announce", "--after", "SHOP: push page", "--sees", "the shop news")
    return lobby, shop, guide


EXAMPLE = """Needs you
- May push page go on? Asked today. When you answer, you see the shop news.

No date yet
- An earlier step was dropped, so you do not see the painted sign yet.
- Next, you see the new cart. SHOP is working on it now.
- After you see the new cart, you see the tested cart."""


def test_the_view_puts_what_needs_the_user_first_and_tells_each_step_in_one_sentence(home, chats):
    with given("a question, a running step and a step that needs a look"):
        lobby, shop, guide = example(home, chats)
    with then("the question comes first, the step behind it shows only there, and each other step has its sentence"):
        assert roadmap(home) == EXAMPLE
    with when("another step runs in place of the cart, and the step for a look is done"):
        task(home, shop, "now", "sweep", "--sees", "the swept floor")
        task(home, guide, "done", "paint")
    with then("the cart shows as one that can start, not as running"):
        shown = roadmap(home)
        assert questions(shown) == ["- May push page go on? Asked today. When you answer, you see the shop news."]
        assert in_order(steps(home), "Next, you see the new cart. SHOP can start it now.",
                        "After you see the new cart, you see the tested cart."), shown
        assert "Next, you see the swept floor. SHOP is working on it now." in steps(home), shown
        assert not any("the painted sign" in line for line in steps(home)), shown
    with when("every row is closed"):
        for verb, name in (("done", "test cart"), ("done", "announce"), ("done", "cart"), ("done", "sweep"),
                           ("drop", "push page")):
            task(home, shop, verb, name)
    with then("there is no roadmap"):
        assert roadmap(home) == NO_ROADMAP


def test_each_step_names_only_its_own_waits(home, chats):
    with given("steps that wait for one row, for two, for a row of another chat and for something outside the board"):
        lobby, shop, docs = start(home, chats, "SHOP", "DOCS")
        task(home, shop, "add", "print menu", "--waits-for", "the printer", "--sees", "the printed menu")
        alone = roadmap(home)
        task(home, shop, "add", "cart", "--sees", "the cart")
        task(home, shop, "add", "test cart", "--after", "SHOP: cart", "--sees", "the tested cart")
        task(home, shop, "add", "write help", "--after", "SHOP: cart", "--sees", "the help page")
        task(home, shop, "add", "release", "--after", "SHOP: test cart", "--after", "SHOP: write help",
             "--sees", "the release")
        task(home, shop, "add", "send news", "--after", "SHOP: cart", "--sees", "the news")
        task(home, docs, "add", "thank all", "--after", "SHOP: send news", "--waits-for", "the new sign",
             "--sees", "the thank-you note")
        printer = "Waits for: the printer. Then you see the printed menu. No date yet."
    with then("a wait outside the board reads as its own sentence, and nothing needs the user"):
        assert section(alone, NO_DATE) == [f"- {printer}"] and nothing_needs_you(alone), alone
    with and_("a step that waits for more than one step names each one, and each step names only its own waits"):
        lines = steps(home)
        assert sorted(lines) == sorted([
            printer, "Next, you see the cart. SHOP can start it now.",
            "After you see the cart, you see the tested cart.", "After you see the cart, you see the help page.",
            "After you see the tested cart and the help page, you see the release.",
            "After you see the cart, you see the news.",
            "After you see the news, you see the thank-you note. Also waits for: the new sign. No date yet."]), lines
        assert in_order(lines, "Next, you see the cart. SHOP can start it now.",
                        "After you see the cart, you see the news.",
                        "After you see the news, you see the thank-you note. Also waits for: the new sign. No date yet.")
    with when("the ledger of DOCS holds two steps that wait for each other"):
        row = ledger(home, "DOCS")["tasks"][0]
        ring = [dict(row, text=name, sees=f"the {name}",
                     after={"steps": [{"session": SESSIONS["DOCS"], "text": other}], "set": T})
                for name, other in (("notes", "index"), ("index", "notes"))]
        with open(ledger_file(home, "DOCS"), encoding="utf-8") as handle:
            data = json.load(handle)
        with open(ledger_file(home, "DOCS"), "w", encoding="utf-8") as handle:
            json.dump(dict(data, tasks=ring), handle)
    with then("both need a check, which comes first, and neither names the other as a step it waits for"):
        lost = "hub no longer knows which steps come before it, so you do not see the {} yet."
        assert steps(home)[:2] == [lost.format("index"), lost.format("notes")], steps(home)
    with when("a step with wide letters and no space joins"):
        task(home, shop, "add", WIDE, "--waits-for", "the painter", "--sees", WIDE)
    with then("its words stay whole in its sentence, with no letter lost"):
        assert f"Waits for: the painter. Then you see {WIDE}. No date yet." in steps(home, "--all")

"""The roadmap of steps that wait, through the board step.

A row can wait for other rows, or for something outside the board. hub works out which steps are free, draws the
waits for a phone, and lets a public step go on only after a clear yes from the user. Chats are real stand-in
processes with invented names, LOBBY is the coordinator, and the clock is HUB_NOW.
"""
import json
import os
import unicodedata

import pytest

from chats import SESSIONS, Chats
from steps import and_, given, then, when

T = 1_800_000_000
HOUR = 3600
DAY = 86400
LEGEND = "● free   ↓ waits for the lines above it"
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
    assert shown == NO_ROADMAP or shown.endswith("\n\n" + LEGEND), shown
    return shown.split("\n\n", 1)[1][:-len(LEGEND)].rstrip("\n") if shown != NO_ROADMAP else ""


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
        assert "publish page" not in band(home) and '"publish page" from GUIDE' not in typed(chats, "status")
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
                                 "↓ SHOP: reopen\n  also waits for the new sign\n\n" + LEGEND)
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
        ("lima", yes_hold, "yes", {"extra": flag, "by": docs}, "DOCS recorded the yes"),
        ("mike", yes_hold, "Yes, push it", {"extra": flag, "by": lobby}, None),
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
        assert "DOCS recorded the yes" in steps(home)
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

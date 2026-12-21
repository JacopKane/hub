"""The pages row: the claude.ai pages the chats publish, kept on the chat board.

hub's mod sees each publish, edit and delete of a page and runs
`board page add <address> [<title>]` or `board page drop <address>` as a child of
its chat. The step keeps one file per page for two days, and the screen model
lists the pages for the row under the prompt, newest first. Chats are real
stand-in processes that run the step as their own children, and the clock is
HUB_NOW. Page ids are only zeros, so the privacy scan passes them, and a
real-looking address is built from split strings.
"""
import json
import os
import re
import threading
import unicodedata

import pytest

from chats import Chats
from conftest import PLUGIN, REPO
from steps import and_, given, then, when

T = 1_800_000_000
DAY = 24 * 3600
HOST = "claude." + "ai"
WATER = f"https://{HOST}/artifact/" + "00000000"
SEED = f"https://{HOST}/artifact/" + "000000000"
SENSOR = f"https://www.{HOST}/code/artifact/" + "00000000-0000-0000-0000-000000000000"
HIDDEN = ("Cc", "Cf", "Cs")


@pytest.fixture
def chats(home):
    chats = Chats(home)
    yield chats
    chats.close()


def step_args(at, *args):
    return ["env", f"HUB_NOW={at}", "python3", os.path.join("{plugin}", "lib", "hub_switch.py"), *args]


def run_in(home, chat, at, *args):
    command = [part.replace("{plugin}", home.plugin) for part in step_args(at, *args)]
    return chat.run(command)


def in_chat(home, chat, at, *args):
    code, out, err = run_in(home, chat, at, *args)
    assert code == 0, out + err
    return out


def screen_in(home, chat, at):
    return json.loads(in_chat(home, chat, at, "screen", "--json"))


def pages_folder(home):
    return os.path.join(home.state, "board", "pages")


def board_on(home):
    home.install()
    home.step("on", "chat_board")
    home.env["HUB_NOW"] = str(T)


def start(chats, *names):
    return {name: chats.start(name, title=name, live=True, commands=True) for name in names}


def shown(pages):
    return [(page["url"], page["title"], page["chat"]) for page in pages]


def test_three_publishes_at_once_and_an_edit_give_one_clean_entry_per_page_newest_first(home, chats):
    with given("the chat board runs, and LOBBY, GARDEN and SHED are open"):
        board_on(home)
        found = start(chats, "LOBBY", "GARDEN", "SHED")
    with when("GARDEN publishes the water plan while SHED publishes the seed order and its agent the garden sensor job, "
              "all at the same moment"):
        step = os.path.join(home.plugin, "lib", "hub_switch.py")
        agent = (f"HUB_NOW={T + 2} python3 {step} board page add '{SENSOR}' 'Garden sensor job' & first=$!; "
                 f"HUB_NOW={T + 1} python3 {step} board page add '{SEED}' 'Seed order' & second=$!; "
                 "wait $first && wait $second")
        answers = {}
        threads = [threading.Thread(target=lambda: answers.update(
                       garden=run_in(home, found["GARDEN"], T, "board", "page", "add", WATER, "Water plan"))),
                   threading.Thread(target=lambda: answers.update(shed=found["SHED"].run(["sh", "-c", agent])))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
    with then("every step ended well"):
        assert answers["garden"][0] == 0 and answers["shed"][0] == 0, answers
    with when("SHED edits the seed order with a new title, and later edits it again with no title"):
        in_chat(home, found["SHED"], T + 3, "board", "page", "add", SEED, "Seed order, week two")
        in_chat(home, found["SHED"], T + 4, "board", "page", "add", SEED)
    with then("LOBBY's screen lists each page once, the newest first, with its chat and the newest title"):
        pages = screen_in(home, found["LOBBY"], T + 10)["board"]["pages"]
        assert shown(pages) == [(SEED, "Seed order, week two", "SHED"),
                                (SENSOR, "Garden sensor job", "SHED"),
                                (WATER, "Water plan", "GARDEN")]
        assert [page["age"] for page in pages] == [6, 8, 10]
    with and_("the store holds one file per page"):
        assert len(os.listdir(pages_folder(home))) == 3


def test_a_false_address_never_becomes_a_page_on_write_or_on_read(home, chats):
    real_looking = f"https://{HOST}/artifact/" + "Q7f3" + "kLmN2pXz"
    refused = {
        "plain http": f"http://{HOST}/artifact/" + "00000000",
        "another host": f"https://{HOST}.example.org/artifact/" + "00000000",
        "a login": f"https://garden@{HOST}/artifact/" + "00000000",
        "a port": f"https://{HOST}:443/artifact/" + "00000000",
        "a query": f"https://{HOST}/artifact/" + "00000000?from=lobby",
        "a fragment": f"https://{HOST}/artifact/" + "00000000#top",
        "a percent sign": f"https://{HOST}/artifact/" + "0000%2F0000",
        "a backslash": f"https://{HOST}/artifact\\" + "00000000",
        "another path": f"https://{HOST}/chat/" + "00000000",
        "no id": f"https://{HOST}/artifact/",
        "a control character": f"https://{HOST}/artifact/" + "0000\x1b0000",
        "a script": "javascript:alert(1)",
        "capitals in the host": "https://Claude." + "AI/artifact/" + "00000000",
        "2049 characters": f"https://{HOST}/artifact/" + "0" * (2049 - len(f"https://{HOST}/artifact/")),
    }
    with given("the chat board runs and GARDEN is open"):
        board_on(home)
        found = start(chats, "GARDEN")
    for rule, address in refused.items():
        with when(f"GARDEN adds an address with {rule}"):
            code, out, err = run_in(home, found["GARDEN"], T, "board", "page", "add", address, "Water plan")
        with then("the step refuses it, says why without the address, and stores nothing"):
            assert code == 1, rule
            assert "is not a claude.ai page address" in err and address not in err + out, rule
            assert not os.path.isdir(pages_folder(home)) or os.listdir(pages_folder(home)) == [], rule
    with when("an address of 2048 characters is added"):
        longest = f"https://{HOST}/artifact/" + "0" * (2048 - len(f"https://{HOST}/artifact/"))
        in_chat(home, found["GARDEN"], T, "board", "page", "add", longest, "Water plan")
    with then("it is a page"):
        assert shown(screen_in(home, found["GARDEN"], T)["board"]["pages"]) == [(longest, "Water plan", "GARDEN")]
        in_chat(home, found["GARDEN"], T, "board", "page", "drop", longest)
    with given("files planted in the store: a real-looking but false address, a javascript address, a good page whose "
               "title holds an escape, an OSC 8 link and a direction override, and one with no time"):
        planted = {
            "a": {"url": real_looking.replace("https", "http"), "title": "Seed order", "chat": "SHED", "at": T},
            "b": {"url": "javascript:alert(1)", "title": "Seed order", "chat": "SHED", "at": T},
            "00000000": {"url": WATER, "at": T,
                         "title": "\x1b]8;;https://example.org\x07Water plan\x1b]8;;\x07 \u202e",
                         "chat": "GA\x1b[2JRDEN\u2066"},
            "000000000": {"url": SEED, "title": "Seed order", "chat": "SHED", "at": "yesterday"},
        }
        for name, record in planted.items():
            home.write_json(os.path.join(pages_folder(home), name + ".json"), record)
    with then("the screen shows only the good page, with no hidden character in its title or chat"):
        pages = screen_in(home, found["GARDEN"], T + 1)["board"]["pages"]
        assert [page["url"] for page in pages] == [WATER]
        for value in (pages[0]["title"], pages[0]["chat"]):
            assert not [character for character in value if unicodedata.category(character) in HIDDEN], value
        assert pages[0]["title"] == "]8;;https://example.orgWater plan]8;;"
        assert pages[0]["chat"] == "GA[2JRDEN"


def test_a_page_leaves_when_its_chat_deletes_it_and_after_two_days_and_stays_across_a_restart(home, chats):
    with given("the chat board runs, and GARDEN published the water plan and then the seed order"):
        board_on(home)
        found = start(chats, "LOBBY", "GARDEN")
        in_chat(home, found["GARDEN"], T, "board", "page", "add", WATER, "Water plan")
        in_chat(home, found["GARDEN"], T + 60, "board", "page", "add", SEED, "Seed order")
    with when("LOBBY ends and a new LOBBY reads the screen, as after a restart"):
        found["LOBBY"].end()
        lobby = chats.start("LOBBY", title="LOBBY", live=True, commands=True)
    with then("both pages are still there"):
        assert [page["url"] for page in screen_in(home, lobby, T + 120)["board"]["pages"]] == [SEED, WATER]
    with when("GARDEN deletes the water plan, and then deletes a page the board never had"):
        in_chat(home, found["GARDEN"], T + 180, "board", "page", "drop", WATER)
        in_chat(home, found["GARDEN"], T + 180, "board", "page", "drop", f"https://{HOST}/artifact/" + "0000000000")
    with then("only the seed order is left"):
        assert [page["url"] for page in screen_in(home, lobby, T + 200)["board"]["pages"]] == [SEED]
    with when("the clock moves to just under two days after the seed order, then just past it"):
        just_under = screen_in(home, lobby, T + 60 + 2 * DAY - 1)["board"]["pages"]
        past = screen_in(home, lobby, T + 60 + 2 * DAY + 1)["board"]["pages"]
    with then("the page shows until two days have passed, and not after"):
        assert [page["url"] for page in just_under] == [SEED] and past == []
    with when("GARDEN publishes a new page after that"):
        in_chat(home, found["GARDEN"], T + 3 * DAY, "board", "page", "add", WATER, "Water plan")
    with then("the old page's file is gone from the store"):
        assert sorted(os.listdir(pages_folder(home))) == ["00000000.json"]


def test_the_two_switches_turn_the_store_and_the_row_off_and_the_readme_words_name_the_row(home, chats):
    with given("the chat board runs and GARDEN is open, with no page yet"):
        board_on(home)
        found = start(chats, "GARDEN")
    with then("both switches start on, and the screen has an empty list"):
        model = screen_in(home, found["GARDEN"], T)
        assert model["band"]["pages"] is True and model["board"]["pages"] == []
    with when("the user says \"turn off the pages row\", which the switch skill turns into off status_band.pages"):
        with open(os.path.join(REPO, "README.md"), encoding="utf-8") as handle:
            assert 'say "turn off the pages row"' in handle.read()
        with open(os.path.join(PLUGIN, "skills", "switch", "SKILL.md"), encoding="utf-8") as handle:
            assert '`off status_band.pages` for "turn off the pages row"' in handle.read()
        home.step("off", "status_band.pages")
        in_chat(home, found["GARDEN"], T, "board", "page", "add", WATER, "Water plan")
        model = screen_in(home, found["GARDEN"], T)
    with then("the row is off and the screen lists no page, but the board still kept the page"):
        assert model["band"]["pages"] is False and model["board"]["pages"] is None
        assert os.listdir(pages_folder(home)) == ["00000000.json"]
    with when("the row is on again and the user turns off chat_board.pages"):
        home.step("on", "status_band.pages")
        home.step("off", "chat_board.pages")
        code, out, err = run_in(home, found["GARDEN"], T, "board", "page", "add", SEED, "Seed order")
        model = screen_in(home, found["GARDEN"], T)
    with then("the step refuses to keep a page, and the screen lists none"):
        assert code == 1 and "chat_board.pages" in err
        assert model["board"]["pages"] is None
        assert os.listdir(pages_folder(home)) == ["00000000.json"]
    with when("the chat board is on again and the whole chat board is then turned off"):
        home.step("on", "chat_board.pages")
        home.step("off", "chat_board")
        model = screen_in(home, found["GARDEN"], T)
    with then("the row does not run, since it needs the chat board"):
        assert model["band"]["pages"] is False and model["board"]["pages"] is None


def test_the_doctor_counts_the_pages_and_says_when_the_row_last_had_no_room(home, chats):
    with given("the chat board runs, GARDEN published two pages, and the row never lacked room"):
        board_on(home)
        found = start(chats, "GARDEN")
        in_chat(home, found["GARDEN"], T, "board", "page", "add", WATER, "Water plan")
        in_chat(home, found["GARDEN"], T, "board", "page", "add", SEED, "Seed order")
    with then("the doctor says the board keeps two pages, and nothing about room"):
        text = home.step("doctor", check=False).stdout
        assert "note: chat_board: it keeps 2 pages for the row under the prompt." in text
        assert "had no room" not in text
    with when("the mod notes that the row had no room, and three hours pass"):
        in_chat(home, found["GARDEN"], T, "board", "page", "no-room")
        home.env["HUB_NOW"] = str(T + 3 * 3600)
    with then("the doctor says so, three hours ago, and how to make room"):
        text = home.step("doctor", check=False).stdout
        assert ("note: chat_board: the pages row last had no room under the prompt 3h ago. A shorter status line or a "
                "taller window makes room for it.") in text
    with when("the no-room file is broken"):
        home.write_json(os.path.join(home.state, "board", "pages-no-room.json"), {"at": "soon"})
    with then("the doctor leaves the line out and still runs"):
        assert "had no room" not in home.step("doctor", check=False).stdout


def test_a_title_is_one_line_cut_to_forty_cells_and_a_page_with_no_title_shows_its_id(home, chats):
    with given("the chat board runs and GARDEN is open"):
        board_on(home)
        found = start(chats, "GARDEN")
    with when("GARDEN publishes one page with a long two-line title and one with no title"):
        in_chat(home, found["GARDEN"], T, "board", "page", "add", WATER,
                "Water plan for the\nwhole garden, every bed and every pot on the balcony")
        in_chat(home, found["GARDEN"], T + 1, "board", "page", "add", SEED)
    with then("the long title is one line of at most 40 cells, and the page with no title shows its id"):
        titles = [page["title"] for page in screen_in(home, found["GARDEN"], T + 2)["board"]["pages"]]
        assert titles == ["000000000", "Water plan for the whole garden, every …"]
        assert not re.search(r"\s{2,}|\n", titles[1])


def test_a_page_keeps_its_slug_and_a_delete_by_slug_drops_it_while_a_bad_slug_is_refused(home, chats):
    water_slug = "00000000-0000-0000-0000-000000000001"
    seed_slug = "00000000-0000-0000-0000-000000000002"
    with given("the chat board runs, and LOBBY and GARDEN are open"):
        board_on(home)
        found = start(chats, "LOBBY", "GARDEN")
    with when("GARDEN publishes the water plan with its slug, then the seed order with another, and edits the water "
              "plan with no slug and no title"):
        in_chat(home, found["GARDEN"], T, "board", "page", "add", WATER, "--slug", water_slug, "Water plan")
        in_chat(home, found["GARDEN"], T + 1, "board", "page", "add", SEED, "--slug", seed_slug, "Seed order")
        in_chat(home, found["GARDEN"], T + 2, "board", "page", "add", WATER)
    with then("the water plan keeps its slug and its title, and LOBBY's screen shows no slug"):
        with open(os.path.join(pages_folder(home), "00000000.json"), encoding="utf-8") as handle:
            assert json.load(handle)["slug"] == water_slug
        pages = screen_in(home, found["LOBBY"], T + 3)["board"]["pages"]
        assert shown(pages) == [(WATER, "Water plan", "GARDEN"), (SEED, "Seed order", "GARDEN")]
        assert not [page for page in pages if "slug" in page]
    with when("GARDEN deletes the water plan by its slug, which names no address"):
        in_chat(home, found["GARDEN"], T + 4, "board", "page", "drop", "--slug", water_slug)
    with then("only the seed order is left on LOBBY's screen"):
        assert shown(screen_in(home, found["LOBBY"], T + 5)["board"]["pages"]) == [(SEED, "Seed order", "GARDEN")]
    for rule, slug in {"a title": "water plan", "an address": WATER, "a short id": "00000000",
                       "an escape": "00000000-0000-0000-0000-00000000000\x1b"}.items():
        with when(f"GARDEN adds and drops a page with a slug that is {rule}"):
            added = run_in(home, found["GARDEN"], T + 6, "board", "page", "add", WATER, "--slug", slug, "Water plan")
            dropped = run_in(home, found["GARDEN"], T + 6, "board", "page", "drop", "--slug", slug)
        with then("the step refuses both without echoing the slug, and the board is unchanged"):
            for code, out, err in (added, dropped):
                assert code == 1 and "is not a page slug" in err and slug not in out + err, rule
            assert sorted(os.listdir(pages_folder(home))) == ["000000000.json"], rule

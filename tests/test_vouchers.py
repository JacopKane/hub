"""The date watch's vouchers: a voucher, coupon, credit or gift balance in a message the watch reads is kept only for a
shop the owner orders from or left a checkout at, and hub tells it once, at the moment the watch picks.

LOBBY is the coordinator chat and PORCH the small chat that runs the watch. Moss Market, Seed Run and Fern Feed are
shops the owner uses, and Moon Rover one the owner never ordered from. The schedule, mail, the state files and the
dispatcher are real. Only the hook input, the chat listing and the test clock are stand-ins, and the messages are what
PORCH's record says it read. A checkout fact written to learned.json stands in for a later source such as Chrome
history.
"""
import datetime
import json
import os
import re

from steps import and_, given, then, when
from test_date_watch import (TEXTS, a_date_watch, a_dated_record, added, format_for, newest_note, state_text,
                             texts_read)
from test_leave_time import its_run, prompt
from test_reply_watch import INBOX, done, read, record, started, sweep, sweep_folder, user_notes
from test_schedule import alarms, at, chats, stamp, utc

assert chats  # the fixture, used by name

MOSS_CODE = "MOSS-BDAY10"
PICTURE_CODE = "MOSS-PIC5"
VOUCHER_RULES = "Voucher rules."
FIRST_LOOK = "No 90-day look for receipts has run for this watch yet"
GO_ON = "Go on with the 90-day look from "
CANNOT_SEE = "hub cannot see credit or codes kept inside an app, only codes in the messages it reads."
HELD_LINE = re.compile(r"Held voucher (v[0-9a-f]{6}), a ([a-z ]+) at ([^:]+): ([^,]+),")
MONTH_COUNT = re.compile(r"\b\d{4}-\d{2}: (\d+)")
BRANDS = ("Seed Run", "Fern Feed", "Moss Market", "Pine Post", "Twig Toys", "Leaf Lane", "Root Rack", "Bark Box",
          "Petal Press")


# the clock

def run_day(home, days=0):
    """The run's day where the owner lives, as the record gives days, moved by some days."""
    moment = datetime.datetime.fromtimestamp(utc(home.env["HUB_TEST_NOW"])) + datetime.timedelta(days=days)
    return moment.strftime("%Y-%m-%d")


# the records

def site_of(brand):
    return brand.casefold().replace(" ", "") + ".example.com"


def a_voucher(brand, folder=INBOX, **terms):
    """A new voucher as the record gives it, with "not given" for each term the message leaves out."""
    voucher = {"place": folder["place"], "folder": folder["folder"], "who": brand, "brand": brand,
               "site": site_of(brand), "kind": "code", "value": "not given", "minimum": "not given",
               "customers": "existing", "region": "not given", "uses": "1", "conditions": "not given"}
    voucher.update(terms)
    return voucher


def not_kept(brand, reason, folder=TEXTS, who="alex"):
    return {"place": folder["place"], "folder": folder["folder"], "who": who, "brand": brand, "reason": reason}


def by_id(voucher_id, **given_fields):
    return dict({"id": voucher_id}, **given_fields)


def told(voucher_id, moment, why):
    return by_id(voucher_id, tell=True, moment=moment, why=why)


def a_purchase(brand, orders):
    return {"source": "messages", "kind": "purchase", "brand": brand, "text": f"Orders at {brand}",
            "sites": [site_of(brand)], "orders": list(orders)}


def a_voucher_record(fire, vouchers=(), facts=(), dates=(), **extra):
    record_data = dict(a_dated_record(fire, [texts_read(1, "2026-12-07T20:40"), read(INBOX, 2, empty=False)], dates),
                       vouchers=list(vouchers), facts=list(facts))
    record_data.update(extra)
    return record_data


# the steps

def learned_path(home):
    return os.path.join(sweep_folder(home), "learned.json")


def a_checkout_seen(home, brand, day, source="browser"):
    """A checkout the owner left at a shop, as a later source such as Chrome history would add it to learned.json."""
    os.makedirs(sweep_folder(home), mode=0o700, exist_ok=True)
    data = {"version": 1, "salt": "a1" * 16, "facts": [
        {"key": f"checkout-{brand}", "source": source, "kind": "checkout", "brand": brand,
         "sites": [site_of(brand)], "last": day, "seen": day}]}
    with open(learned_path(home), "w") as handle:
        json.dump(data, handle)
    os.chmod(learned_path(home), 0o600)


def learned_facts(home):
    with open(learned_path(home)) as handle:
        return json.load(handle)["facts"]


def the_job(home):
    [job] = json.loads(state_text(home))["jobs"].values()
    return job


def held(printed):
    """{(brand, value): id} for each held voucher that `sweep format` names."""
    return {(brand, value): voucher_id for voucher_id, _, brand, value in HELD_LINE.findall(printed)}


def sent_ok(home, porch, data):
    sent = record(home, porch, data)
    assert sent.returncode == 0, sent.stderr
    return sent


def orders_counted(printed):
    """The orders that the brand lines of `sweep format` count, all brands together."""
    return sum(int(count) for line in printed.splitlines() if "orders per month" in line
               for count in MONTH_COUNT.findall(line))


def everything_shown(home, lobby, bodies=True):
    """Each note, alarm and status line hub shows, as one text. Without bodies, only the notes' titles, which can
    show on a locked screen."""
    notes = user_notes(home) if bodies else [note["title"] for note in user_notes(home)]
    return json.dumps([notes, [alarm["text"] for alarm in alarms(home)],
                       sweep(home, lobby, "status").stdout, sweep(home, lobby, "status", "--json").stdout])


def learned_lines(printed):
    """The brand and held voucher lines of `sweep format`, without its rules and examples."""
    return [line for line in printed.splitlines()
            if line.startswith("Held voucher ") or "orders per month" in line or "checkout left on" in line]


# scenario 1

def test_a_voucher_for_a_shop_with_a_checkout_is_held_quietly_and_told_once_with_its_code_and_terms(home, chats):
    with given("a date watch for PORCH that the owner Added, and a checkout the owner left at Moss Market yesterday"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        a_checkout_seen(home, "Moss Market", run_day(home, -1))

    with when("PORCH's first run reads a Moss Market birthday code in the mail, the same code in a text, and a Moss "
              "Market voucher in a picture that PORCH sends with a code anyway"):
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        ends = run_day(home, 3)
        mailed = a_voucher("Moss Market", code=MOSS_CODE, value="10 EUR off", minimum="40 EUR", ends=ends,
                           ref="<m1@example.com>")
        texted = dict(a_voucher("Moss Market", TEXTS, code=MOSS_CODE, value="10 EUR off", minimum="40 EUR",
                                ends=ends), who="Moss Market texts")
        pictured = a_voucher("Moss Market", code=PICTURE_CODE, value="5 EUR off", ends=ends, from_picture=True)
        sent_ok(home, porch, a_voucher_record(run["fire"], [mailed, texted, pictured]))
        done(home, porch, run["fire"])
    with then("the format had the voucher rules, the first note names no voucher and no code, and only state.json "
              "holds the code, once, while the picture's code was never kept"):
        assert VOUCHER_RULES in rules and FIRST_LOOK in rules, rules
        [note] = user_notes(home)
        assert "voucher" not in note["title"].lower(), note
        assert MOSS_CODE not in everything_shown(home, lobby)
        assert state_text(home).count(MOSS_CODE) == 1
        assert PICTURE_CODE not in state_text(home) + json.dumps(learned_facts(home))
        assert len(the_job(home)["vouchers"]) == 2

    with when("the next run's format names both held vouchers by id, and PORCH tells the code because it ends soon"):
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        ids = held(rules)
        why = "it ends in 3 days, after a checkout left at Moss Market"
        sent_ok(home, porch, a_voucher_record(run["fire"], [told(ids[("Moss Market", "10 EUR off")], "ends_soon",
                                                                 why)]))
        done(home, porch, run["fire"])
    with then("the format named no code, and one note tells the code with its terms, end and why, and what hub "
              "cannot see, under the title 1 voucher to use"):
        assert set(ids) == {("Moss Market", "10 EUR off"), ("Moss Market", "5 EUR off")}, rules
        assert MOSS_CODE not in rules and PICTURE_CODE not in rules
        assert len(user_notes(home)) == 2
        note = newest_note(home)
        assert note["title"] == "1 voucher to use", note
        for words in (f"Moss Market code {MOSS_CODE}, 10 EUR off, minimum order 40 EUR, ends {ends}",
                      f"Told now because {why}", CANNOT_SEE, "Entering a code and ordering stay with you."):
            assert words in note["body"], (words, note["body"])
        assert "://" not in note["body"]

    with when("a later run tells nothing"):
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        sent_ok(home, porch, a_voucher_record(run["fire"]))
        done(home, porch, run["fire"])
    with then("no note comes, the told code is gone from the state, and only the picture voucher is still held"):
        assert len(user_notes(home)) == 2
        assert MOSS_CODE not in state_text(home) + everything_shown(home, lobby, bodies=False)
        assert set(held(rules)) == {("Moss Market", "5 EUR off")}, rules
        assert MOSS_CODE not in rules
        assert home.errors() == ""


# scenario 2

def test_a_referral_a_lure_another_account_a_linked_code_and_a_shop_never_used_keep_nothing_and_the_rest_is_kept(
        home, chats):
    with given("a date watch for PORCH that the owner Added"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        run = its_run(home, lobby, porch, watch)
    with when("PORCH's record gives a date, a Moss Market receipt with its code, five vouchers not kept by their "
              "reason only, and a Moon Rover code with its terms, though the owner never ordered there"):
        party = added("alex", "Birthday at the shed", run_day(home, 5), "evt-shed-1", time="15:00",
                      ref="<t1@example.com>")
        moss = a_voucher("Moss Market", code=MOSS_CODE, value="10 EUR off", ends=run_day(home, 20))
        reasons = [not_kept("Moon Rover", "referral"), not_kept("Moss Market", "phishing_like", INBOX, "Moss Prize"),
                   not_kept("Fern Feed", "other_account", INBOX, "Fern Feed"),
                   not_kept("Seed Run", "behind_link", INBOX, "Seed Run"),
                   not_kept("Moon Rover", "never_ordered", INBOX, "Moon Rover")]
        rover = a_voucher("Moon Rover", code="ROVER-20", value="20 EUR off", ends=run_day(home, 10))
        sent_ok(home, porch, a_voucher_record(
            run["fire"], [moss, *reasons, rover], [a_purchase("Moss Market", [{"day": run_day(home, -2)}])],
            [party]))
        done(home, porch, run["fire"])
    with then("the date and the Moss Market code are kept, and no note, state or learned fact names Moon Rover, "
              "its code or a reason"):
        [note] = user_notes(home)
        assert "Birthday at the shed" in note["body"], note
        assert MOSS_CODE in state_text(home) and len(the_job(home)["vouchers"]) == 1
        shown = everything_shown(home, lobby) + state_text(home) + json.dumps(learned_facts(home))
        for words in ("Moon Rover", "ROVER-20", "Moss Prize", "invite or share code", "another account", "a lure",
                      "behind a link"):
            assert words not in shown, words

    with when("the next run asks for the format"):
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
    with then("it holds only the Moss Market code, and names Moss Market's one order"):
        assert set(held(rules)) == {("Moss Market", "10 EUR off")}, rules
        assert "Moss Market (mossmarket.example.com): orders per month" in rules, rules
        assert "Moon Rover" not in json.dumps(learned_lines(rules)) and MOSS_CODE not in rules, rules
        done(home, porch, run["fire"])
        assert home.errors() == ""


# scenario 3

def test_the_90_day_look_runs_once_a_receipt_counts_once_a_credit_is_told_at_its_rhythm_and_an_ended_or_used_code_goes(  # noqa: E501
        home, chats):
    with given("a date watch for PORCH that the owner Added"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        run = its_run(home, lobby, porch, watch)
        first_rules = format_for(home, porch)
    with when("PORCH's first run gives three Seed Run receipts, one with no ref on the day of another, a credit, a "
              "code that ends tomorrow and a welcome code, and no look_from"):
        receipts = [{"day": run_day(home, -2), "ref": "<r1@example.com>"}, {"day": run_day(home, -1)},
                    {"day": run_day(home, -1), "ref": "<r2@example.com>"}]
        credit = a_voucher("Seed Run", kind="credit", value="8 EUR", ends_after_days=30)
        weekly = a_voucher("Seed Run", code="SEED-WEEK5", value="5 EUR off", ends=run_day(home, 1))
        welcome = a_voucher("Seed Run", code="SEED-FIRST15", value="15 EUR off", ends=run_day(home, 40))
        sent_ok(home, porch, a_voucher_record(run["fire"], [credit, weekly, welcome],
                                              [a_purchase("Seed Run", receipts)]))
        done(home, porch, run["fire"])
    with then("the first format asked for the 90-day look first, and the record ends it"):
        assert FIRST_LOOK in first_rules, first_rules
        assert the_job(home)["looked_back"] == run_day(home)
        assert "look_from" not in the_job(home)

    with when("the next run reads the first receipt again, tells the credit at the owner's order rhythm and says the "
              "welcome code was used"):
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        ids = held(rules)
        why = "the owner orders at Seed Run about every three days"
        sent_ok(home, porch, a_voucher_record(run["fire"], [
            told(ids[("Seed Run", "8 EUR")], "order_rhythm", why), by_id(ids[("Seed Run", "15 EUR off")],
                                                                          reason="used")],
            [a_purchase("Seed Run", receipts[:1])]))
        done(home, porch, run["fire"])
    with then("the format had no look line and counted three orders, and one note tells the credit"):
        assert FIRST_LOOK not in rules and GO_ON not in rules, rules
        assert orders_counted(rules) == 3, rules
        assert set(ids) == {("Seed Run", "8 EUR"), ("Seed Run", "5 EUR off"), ("Seed Run", "15 EUR off")}, rules
        note = newest_note(home)
        assert note["title"] == "1 voucher to use", note
        assert "Seed Run credit, 8 EUR, minimum order not given, ends 30 days after you add it" in note["body"], note
        assert f"Told now because {why}" in note["body"]

    with when("a later run reads the same receipt and the used welcome code again"):
        run = its_run(home, lobby, porch, watch)
        sent_ok(home, porch, a_voucher_record(run["fire"], [welcome], [a_purchase("Seed Run", receipts[:1])]))
        rules_after = format_for(home, porch)
        done(home, porch, run["fire"])
    with then("the used code is not kept again, the receipt still counts once, and only the weekly code is held"):
        assert "SEED-FIRST15" not in state_text(home)
        assert orders_counted(rules_after) == 3, rules_after
        assert set(held(rules_after)) == {("Seed Run", "5 EUR off")}, rules_after

    with when("two days later the owner writes to LOBBY, after the weekly code ended"):
        at(home, stamp(utc(home.env["HUB_TEST_NOW"]) + 2 * 86400))
        prompt(chats)
    with then("the ended code is gone from the state at that prompt"):
        assert "SEED-WEEK5" not in state_text(home)
        assert "SEED-WEEK5" not in everything_shown(home, lobby)
        assert home.errors() == ""


# scenario 4

def test_the_owner_turns_vouchers_off_from_the_coordinator_chat_and_on_again(home, chats):
    with given("a date watch for PORCH that the owner Added, a checkout seen at Moss Market, and a first run that "
               "kept a Fern Feed receipt and code, with a 90-day look that goes on from that receipt's day"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        a_checkout_seen(home, "Moss Market", run_day(home, -1))
        run = its_run(home, lobby, porch, watch)
        fern = a_voucher("Fern Feed", code="FERN-TEN", value="10 EUR off", ends=run_day(home, 30))
        sent_ok(home, porch, a_voucher_record(run["fire"], [fern],
                                              [a_purchase("Fern Feed", [{"day": run_day(home, -3)}])],
                                              look_from=run_day(home, -3)))
        done(home, porch, run["fire"])
        assert {fact["brand"] for fact in learned_facts(home)} == {"Moss Market", "Fern Feed"}
        assert the_job(home)["look_from"] == run_day(home, -3)

    with when("the owner turns vouchers off, and PORCH's run asks for the format and records a voucher and a "
              "receipt"):
        home.step("set", "sweep.vouchers", "off")
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        other = a_voucher("Fern Feed", code="FERN-FIVE", value="5 EUR off", ends=run_day(home, 30))
        sent = sent_ok(home, porch, a_voucher_record(run["fire"], [other],
                                                     [a_purchase("Fern Feed", [{"day": run_day(home)}])]))
        done(home, porch, run["fire"])
    with then("there is no voucher rule, the record is kept, the new voucher is not, the receipts the messages "
              "gave are gone while the checkout from the other source stays, and the 90-day look is forgotten"):
        assert VOUCHER_RULES not in rules and FIRST_LOOK not in rules and "Held voucher" not in rules, rules
        assert sent.returncode == 0
        assert "look_from" not in the_job(home) and "looked_back" not in the_job(home)
        assert "FERN-FIVE" not in state_text(home)
        assert [fact["brand"] for fact in learned_facts(home)] == ["Moss Market"]
        assert "voucher" not in json.dumps(user_notes(home)).lower()

    with when("the owner turns vouchers on again, and PORCH records the receipt and the voucher again"):
        home.step("set", "sweep.vouchers", "on")
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        sent_ok(home, porch, a_voucher_record(run["fire"], [other],
                                              [a_purchase("Fern Feed", [{"day": run_day(home)}])]))
        done(home, porch, run["fire"])
    with then("the rules are back with a new 90-day look from the start, and the voucher is held for Fern Feed"):
        assert VOUCHER_RULES in rules and FIRST_LOOK in rules and GO_ON not in rules, rules
        assert "FERN-FIVE" in state_text(home)
        assert {fact["brand"] for fact in learned_facts(home)} == {"Moss Market", "Fern Feed"}
        assert home.errors() == ""


# scenario 5

def many_orders(home):
    """450 receipts at nine brands over the last 84 days, oldest first, and 46 more from four months ago."""
    first = datetime.date.fromisoformat(run_day(home, -84))
    recent = [(BRANDS[number % 9], {"day": (first + datetime.timedelta(days=number // 6)).isoformat(),
                                    "ref": f"<o{number}@example.com>"}) for number in range(450)]
    old_first = datetime.date.fromisoformat(run_day(home, -125))
    old = [(BRANDS[number % 9], {"day": (old_first + datetime.timedelta(days=number // 10)).isoformat(),
                                 "ref": f"<old{number}@example.com>"}) for number in range(46)]
    return recent, old


def by_brand(orders):
    grouped = {}
    for brand, order in orders:
        grouped.setdefault(brand, []).append(order)
    return [a_purchase(brand, brand_orders) for brand, brand_orders in grouped.items()]


def test_a_90_day_look_too_long_for_one_record_goes_on_from_its_last_day_and_counts_each_receipt_once(home, chats):
    with given("a date watch for PORCH that the owner Added, and 450 receipts in the last 90 days at nine brands"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        recent, old = many_orders(home)
        # each record holds 100 orders and starts again at the last one of the record before it
        parts = [recent[0:100], recent[99:199], recent[198:298], recent[297:397]]

    with when("PORCH's first four runs each give 100 receipts and the day of the last one as look_from"):
        looks = []
        for part in parts:
            run = its_run(home, lobby, porch, watch)
            looks.append(format_for(home, porch))
            data = a_voucher_record(run["fire"], facts=by_brand(part), look_from=part[-1][1]["day"])
            assert len(part) == 100 and len(json.dumps(data).encode()) < 64 * 1024
            sent_ok(home, porch, data)
            done(home, porch, run["fire"])
    with then("the first format asked for the look, and each later one goes on from the last record's day"):
        assert FIRST_LOOK in looks[0], looks[0]
        for printed, part in zip(looks[1:], parts):
            assert f"{GO_ON}{part[-1][1]['day']}, oldest first." in printed, printed
            assert FIRST_LOOK not in printed
        assert the_job(home)["look_from"] == parts[-1][-1][1]["day"]

    with when("the fifth run first sends a 70 KB record, then the last 54 receipts and 46 older than 90 days, "
              "with no look_from"):
        run = its_run(home, lobby, porch, watch)
        fifth = format_for(home, porch)
        records_before = the_job(home)["records"]
        too_large = record(home, porch, json.dumps(a_voucher_record(run["fire"])) + " " * (70 * 1024))
        refused_state = state_text(home)
        assert len(recent[396:]) == 54 and len(recent[396:] + old) == 100
        sent_ok(home, porch, a_voucher_record(run["fire"], facts=by_brand(recent[396:] + old)))
        done(home, porch, run["fire"])
    with then("the large record is refused and keeps nothing, the smaller one ends the look, and the brand lines "
              "count each of the 450 receipts once"):
        assert f"{GO_ON}{parts[-1][-1][1]['day']}" in fifth, fifth
        assert too_large.returncode == 1 and "larger than 64 KB" in too_large.stderr, too_large.stderr
        assert json.loads(refused_state)["jobs"][watch]["records"] == records_before
        assert the_job(home)["looked_back"] and "look_from" not in the_job(home)
        run = its_run(home, lobby, porch, watch)
        sixth = format_for(home, porch)
        assert FIRST_LOOK not in sixth and GO_ON not in sixth, sixth
        assert orders_counted(sixth) == 450, sixth
        assert sum(1 for line in sixth.splitlines() if "orders per month" in line) == 9
        done(home, porch, run["fire"])
        assert home.errors() == ""


# scenario 6

def test_a_first_run_with_no_receipt_ends_the_90_day_look_and_turning_vouchers_off_and_on_starts_it_again(home, chats):
    with given("a date watch for PORCH that the owner Added"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
    with when("PORCH's first run asks for the format and records no receipt, no voucher and no look_from"):
        run = its_run(home, lobby, porch, watch)
        first_rules = format_for(home, porch)
        sent_ok(home, porch, a_voucher_record(run["fire"]))
        done(home, porch, run["fire"])
    with then("the first format asked for the look, the record ends it on the run's day, and no learned file is "
              "made for a mailbox with no receipt"):
        assert FIRST_LOOK in first_rules, first_rules
        assert the_job(home)["looked_back"] == run_day(home) and "look_from" not in the_job(home)
        assert not os.path.exists(learned_path(home))

    with when("the next run asks for the format"):
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        sent_ok(home, porch, a_voucher_record(run["fire"]))
        done(home, porch, run["fire"])
    with then("it asks for no look again"):
        assert VOUCHER_RULES in rules and FIRST_LOOK not in rules and GO_ON not in rules, rules

    with when("the owner turns vouchers off for a run, then on again"):
        home.step("set", "sweep.vouchers", "off")
        run = its_run(home, lobby, porch, watch)
        sent_ok(home, porch, a_voucher_record(run["fire"]))
        done(home, porch, run["fire"])
        looked_while_off = "looked_back" in the_job(home)
        home.step("set", "sweep.vouchers", "on")
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        done(home, porch, run["fire"])
    with then("the run while off forgot the look, so the next format asks for the 90-day look again"):
        assert not looked_while_off
        assert FIRST_LOOK in rules, rules
        assert home.errors() == ""


# scenario 7

def test_a_new_voucher_that_already_ended_and_a_fact_that_may_hold_a_number_or_an_address_are_dropped_alone(
        home, chats):
    with given("a date watch for PORCH that the owner Added"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        run = its_run(home, lobby, porch, watch)
    with when("PORCH's record gives a date, a Bark Box receipt, a Bark Box code that ended yesterday and one that "
              "still runs, and receipts with an order number, a question, an address or another source"):
        party = added("alex", "Birthday at the shed", run_day(home, 5), "evt-shed-2", time="15:00",
                      ref="<t2@example.com>")
        ended = a_voucher("Bark Box", code="BARK-OLD", value="5 EUR off", ends=run_day(home, -1), tell=True,
                          moment="ends_soon", why="it ends today")
        running = a_voucher("Bark Box", code="BARK-NEW", value="10 EUR off", ends=run_day(home, 10))
        pine = a_voucher("Pine Post", code="PINE-FIVE", value="5 EUR off", ends=run_day(home, 10))
        facts = [a_purchase("Bark Box", [{"day": run_day(home, -2)}]),
                 dict(a_purchase("Pine Post", [{"day": run_day(home, -2)}]), text="Order 123456 at Pine Post"),
                 dict(a_purchase("Leaf Lane", [{"day": run_day(home, -2)}]), text="Where is my Leaf Lane order?"),
                 dict(a_purchase("Root Rack", [{"day": run_day(home, -2)}]), sites=["robin@example.com"]),
                 dict(a_purchase("Twig Toys", [{"day": run_day(home, -2)}]), source="browser")]
        sent_ok(home, porch, a_voucher_record(run["fire"], [ended, running, pine], facts, [party]))
        done(home, porch, run["fire"])
    with then("the date, the Bark Box receipt and the running code are kept, and nothing of the ended code or of "
              "the other receipts is"):
        [note] = user_notes(home)
        assert "Birthday at the shed" in note["body"] and "voucher" not in note["title"].lower(), note
        assert [fact["brand"] for fact in learned_facts(home)] == ["Bark Box"]
        assert "BARK-NEW" in state_text(home) and len(the_job(home)["vouchers"]) == 1
        kept = state_text(home) + json.dumps(learned_facts(home)) + everything_shown(home, lobby)
        for words in ("BARK-OLD", "PINE-FIVE", "123456", "robin@", "Where is my"):
            assert words not in kept, words

    with when("the next run asks for the format"):
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        done(home, porch, run["fire"])
    with then("it names Bark Box's one order and its running code, and no other brand"):
        assert set(held(rules)) == {("Bark Box", "10 EUR off")}, rules
        assert orders_counted(rules) == 1, rules
        lines = json.dumps(learned_lines(rules))
        assert "Bark Box" in lines and not any(brand in lines for brand in ("Pine Post", "Leaf Lane", "Root Rack",
                                                                             "Twig Toys")), lines
        assert home.errors() == ""


# scenario 8

def state_now(home):
    """The state file's text, or None before hub wrote one."""
    return state_text(home) if os.path.exists(os.path.join(sweep_folder(home), "state.json")) else None


def test_a_voucher_record_of_the_wrong_shape_is_refused_whole_and_the_fixed_one_is_kept(home, chats):
    with given("a date watch for PORCH that the owner Added, and a checkout the owner left at Moss Market"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        a_checkout_seen(home, "Moss Market", run_day(home, -1))
        run = its_run(home, lobby, porch, watch)
        good = a_voucher("Moss Market", code=MOSS_CODE, value="10 EUR off", ends=run_day(home, 10))
        seed = [{"day": run_day(home, -1), "ref": f"<s{number}@example.com>"} for number in range(101)]
        wrong = {
            "code of voucher 1 is missing": [{name: value for name, value in good.items() if name != "code"}],
            "ends_after_days of voucher 1 is not in the format": [dict(good, ends_after_days=14)],
            "why of voucher 1 is missing": [dict(good, tell=True, moment="ends_soon")],
            "moment of voucher 1 is not one of ends_soon, unfinished_checkout, order_rhythm or special_date":
                [dict(good, tell=True, moment="soon", why="it ends soon")],
            "voucher 1 is in a folder that the record does not mark as read": [dict(good, folder="spam")],
        }
    with when("PORCH sends a record for each wrong shape, then one with 101 orders, then the fixed record"):
        before = state_now(home)
        refused = {why: record(home, porch, a_voucher_record(run["fire"], vouchers)) for why, vouchers in wrong.items()}
        too_many = record(home, porch, a_voucher_record(run["fire"], [good], [a_purchase("Seed Run", seed)]))
        refused_state = state_now(home)
        sent_ok(home, porch, a_voucher_record(run["fire"], [good], [a_purchase("Seed Run", seed[:100])]))
        done(home, porch, run["fire"])
    with then("each wrong record is refused with its reason and keeps nothing, and the fixed one is kept with its "
              "code and its 100 orders"):
        for why, sent in refused.items():
            assert sent.returncode == 1 and f"hub kept nothing from this record, because {why}." in sent.stderr, (
                why, sent.stderr)
        assert too_many.returncode == 1, too_many.stdout
        assert "orders is not a list of 0 to 100 entries" in too_many.stderr, too_many.stderr
        assert refused_state == before
        assert MOSS_CODE in state_text(home) and len(the_job(home)["vouchers"]) == 1
        [seed_run] = [fact for fact in learned_facts(home) if fact["brand"] == "Seed Run"]
        assert len(seed_run["orders"]) == 100
        assert home.errors() == ""


# scenario 9

def a_long_voucher(home, number):
    """A Moss Market code told at once, whose terms fill their fields, so its note line is as long as one can be."""
    filler = " and more words" * 10
    return a_voucher("Moss Market", code=f"MOSS-TELL-{number:02d}", value=f"{number} EUR off{filler}",
                     minimum=f"{number} EUR{filler}", conditions=f"app only{filler}", ends=run_day(home, 20),
                     tell=True, moment="unfinished_checkout", why=f"a checkout was left at Moss Market{filler}")


def test_thirty_vouchers_told_in_one_run_give_ten_whole_lines_in_the_note_and_the_rest_stay_held_with_their_codes(
        home, chats):
    with given("a date watch for PORCH that the owner Added, and a checkout the owner left at Moss Market"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        a_checkout_seen(home, "Moss Market", run_day(home, -1))
        codes = [f"MOSS-TELL-{number:02d}" for number in range(1, 31)]
    with when("PORCH's first run tells thirty new Moss Market codes with long terms at once"):
        run = its_run(home, lobby, porch, watch)
        data = a_voucher_record(run["fire"], [a_long_voucher(home, number) for number in range(1, 31)])
        assert len(json.dumps(data).encode()) < 64 * 1024
        sent_ok(home, porch, data)
        done(home, porch, run["fire"])
    with then("the note tells the first ten, each with its code and terms, and ends with the line on what hub "
              "cannot see, while the other twenty codes are still held"):
        note = newest_note(home)
        assert "10 vouchers to use" in note["title"], note["title"]
        assert len(note["body"]) <= 8000
        assert [code for code in codes if code in note["body"]] == codes[:10], note["body"]
        assert CANNOT_SEE in note["body"], note["body"]
        state = state_text(home)
        assert [code for code in codes if code in state] == codes[10:]
        assert len(the_job(home)["vouchers"]) == 30

    with when("the next run's format names the twenty held codes by id, and PORCH tells all of them"):
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        ids = list(held(rules).values())
        sent_ok(home, porch, a_voucher_record(run["fire"], [
            told(voucher_id, "unfinished_checkout", "a checkout was left at Moss Market") for voucher_id in ids]))
        done(home, porch, run["fire"])
    with then("the next note tells ten more with their codes, and the last ten stay held for a later note"):
        assert len(HELD_LINE.findall(rules)) == 20 and not any(code in rules for code in codes), rules
        note = newest_note(home)
        assert note["title"] == "10 vouchers to use", note["title"]
        told_now = {code for code in codes if code in note["body"]}
        assert len(told_now) == 10 and told_now <= set(codes[10:]), note["body"]
        assert {code for code in codes if code in state_text(home)} == set(codes[10:]) - told_now
        assert home.errors() == ""


# scenario 10

def a_long_date(home, number):
    """A date added to the calendar that clashes with another event and has a voice line, each name as long as the
    note shows, so its two note lines are as long as they can be."""
    filler = " and more words" * 5
    return added(f"alex{filler}", f"Party number {number:02d} at the shed{filler}", run_day(home, number),
                 f"evt-long-{number:02d}", time="15:00", ref=f"<long{number}@example.com>",
                 overlaps=f"Dinner number {number:02d} at the porch{filler}", voice_after=True)


def test_ten_long_dates_and_ten_long_vouchers_cut_the_note_and_each_code_it_leaves_out_stays_held_for_the_next(
        home, chats):
    with given("a date watch for PORCH that the owner Added, and a checkout the owner left at Moss Market"):
        lobby, porch, _ = started(home, chats)
        watch = a_date_watch(home, lobby)
        a_checkout_seen(home, "Moss Market", run_day(home, -1))
        codes = [f"MOSS-TELL-{number:02d}-{'LONG' * 6}XYZ" for number in range(1, 11)]
        assert {len(code) for code in codes} == {40}
    with when("PORCH's first run adds ten dates with long names and tells ten long Moss Market codes with long "
              "terms"):
        run = its_run(home, lobby, porch, watch)
        vouchers = [dict(a_long_voucher(home, number), code=code) for number, code in enumerate(codes, 1)]
        sent_ok(home, porch, a_voucher_record(run["fire"], vouchers,
                                              dates=[a_long_date(home, number) for number in range(1, 11)]))
        done(home, porch, run["fire"])
    with then("the note is cut before the last codes, and each code it left out is still held"):
        note = newest_note(home)
        assert len(note["body"]) <= 8000
        told_first = [code for code in codes if code in note["body"]]
        assert 0 < len(told_first) < len(codes) and told_first == codes[:len(told_first)], note["body"]
        assert [code for code in codes if code in state_text(home)] == codes[len(told_first):]
        assert f"{len(told_first)} vouchers to use" in note["title"], note["title"]

    with when("the next run's format names the held codes by id, and PORCH tells all of them"):
        run = its_run(home, lobby, porch, watch)
        rules = format_for(home, porch)
        ids = list(held(rules).values())
        sent_ok(home, porch, a_voucher_record(run["fire"], [
            told(voucher_id, "unfinished_checkout", "a checkout was left at Moss Market") for voucher_id in ids]))
        done(home, porch, run["fire"])
    with then("the next note tells the rest with their codes, so every code reached the owner once"):
        assert len(ids) == len(codes) - len(told_first), rules
        note = newest_note(home)
        assert [code for code in codes if code in note["body"]] == codes[len(told_first):], note["body"]
        assert not any(code in state_text(home) for code in codes)
        assert home.errors() == ""

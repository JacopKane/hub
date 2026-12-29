"""What the date watch learned about the shops the owner uses, so a voucher is kept only for a brand the owner
orders from or left a checkout at.

    <state>/sweep/learned.json  version 1, a salt of its own and the facts. A purchase fact holds a salted key, its
                                source and kind, the brand, its text, at most three sites, the day it was last seen
                                and each order as a salted key with its day. A checkout fact holds its last day in
                                place of orders.

The file is 0600 and sits in the sweep folder. Facts come from the messages a run reads, and later from other
sources such as Chrome history, which give the same shape with their own source. A fact or an order older than 90
days is dropped. Nothing here takes a lock: the reply watch calls it inside its own state lock, which is not
re-entrant.
"""
import datetime
import os
import secrets

from . import files, replies

FOLDER = "sweep"
LEARNED_NAME = "learned.json"
DAMAGED_NAME = "learned.damaged.json"
MESSAGES = "messages"
PURCHASE, CHECKOUT = "purchase", "checkout"
KEEP_DAYS = 90
RECENT_DAYS = 7
SITES_LIMIT = replies.SITES_LIMIT


def learned_file():
    return os.path.join(files.state_path(FOLDER), LEARNED_NAME)


def new_learned():
    return {"version": 1, "salt": secrets.token_hex(16), "facts": []}


def is_sound(data):
    return (isinstance(data, dict) and data.get("version") == 1 and set(data) == {"version", "salt", "facts"}
            and isinstance(data["salt"], str) and isinstance(data["facts"], list)
            and all(isinstance(fact, dict) and all(isinstance(fact.get(name), str)
                                                   for name in ("key", "source", "kind", "brand", "seen"))
                    for fact in data["facts"]))


def peek():
    """The learned facts for a look that changes nothing. A missing or unsound file counts as nothing learned."""
    try:
        data = files.read_json(learned_file())
    except ValueError:
        return new_learned()
    return data if is_sound(data) else new_learned()


def load():
    """The learned facts. An unsound file is kept under another name and a new one starts, so the worst it costs is
    a voucher not kept until the brand's next receipt."""
    try:
        data = files.read_json(learned_file())
    except ValueError:
        data = False
    if data is None:
        return new_learned()
    if is_sound(data):
        return data
    os.replace(learned_file(), os.path.join(files.state_path(FOLDER), DAMAGED_NAME))
    return new_learned()


def save(data):
    os.makedirs(files.state_path(FOLDER), mode=0o700, exist_ok=True)
    files.write_json(learned_file(), data)
    os.chmod(learned_file(), 0o600)


def exists():
    return os.path.exists(learned_file())


# the pure rules

def fact_key(salt, kind, brand):
    return replies.salted(salt, kind, replies.brand_key(brand))


def order_key(salt, brand, order):
    """An order's salted hash: its message's ref, or its day when the record gives no ref."""
    if order.get("ref"):
        return replies.salted(salt, "order", replies.brand_key(brand), order["ref"])
    return replies.salted(salt, "day", replies.brand_key(brand), order["day"])


def clean_sites(sites):
    shown = [replies.shown_site(site) for site in sites]
    return list(dict.fromkeys(site for site in shown if site != "(removed)"))[:SITES_LIMIT]


def as_kept(salt, fact, run_day):
    """A record's fact as learned.json keeps it, with each ref salted at once."""
    return {"key": fact_key(salt, fact["kind"], fact["brand"]), "source": fact["source"], "kind": fact["kind"],
            "brand": files.one_line(fact["brand"]), "text": files.one_line(fact["text"]),
            "sites": clean_sites(fact["sites"]), "seen": run_day,
            "orders": {order_key(salt, fact["brand"], order): order["day"] for order in fact["orders"]}}


def joined(old, new):
    return dict(old, seen=max(old["seen"], new["seen"]), sites=clean_sites(old.get("sites", []) + new["sites"]),
                orders=dict(old.get("orders", {}), **new["orders"]))


def merged(data, facts, run_day):
    """data with the record's facts added. A fact with the same kind and brand joins the kept one."""
    kept = {fact["key"]: fact for fact in data["facts"]}
    for fact in (as_kept(data["salt"], found, run_day) for found in facts):
        kept[fact["key"]] = joined(kept[fact["key"]], fact) if fact["key"] in kept else fact
    return dict(data, facts=list(kept.values()))


def oldest_day(today):
    return (datetime.date.fromisoformat(today) - datetime.timedelta(days=KEEP_DAYS)).isoformat()


def aged(data, today):
    """data without the facts last seen and the orders made more than 90 days before today."""
    oldest = oldest_day(today)

    def recent_orders(fact):
        if "orders" not in fact:
            return fact
        return dict(fact, orders={key: day for key, day in fact["orders"].items() if day >= oldest})
    return dict(data, facts=[recent_orders(fact) for fact in data["facts"] if fact["seen"] >= oldest])


def drop_source(data, source):
    return dict(data, facts=[fact for fact in data["facts"] if fact["source"] != source])


def same_site(one, other):
    return one == other or one.endswith("." + other) or other.endswith("." + one)


def brand_known(data, brand, site):
    """Whether the owner ordered from this brand or left a checkout there, by its brand or its site."""
    wanted = replies.brand_key(brand)
    site = replies.shown_site(site) if site else None

    def matches(fact):
        return replies.brand_key(fact["brand"]) == wanted or bool(
            site and site != "(removed)" and any(same_site(site, known) for known in fact.get("sites", [])))
    return any(matches(fact) for fact in data["facts"]
               if (fact["kind"] == PURCHASE and fact.get("orders")) or fact["kind"] == CHECKOUT)


def first_site(fact):
    return fact["sites"][0] if fact.get("sites") else "not given"


def months_of(days):
    counted = {}
    for day in sorted(days):
        counted[day[:7]] = counted.get(day[:7], 0) + 1
    return ", ".join(f"{month}: {count}" for month, count in counted.items())


def order_line(fact, today):
    days = list(fact["orders"].values())
    recent = (datetime.date.fromisoformat(today) - datetime.timedelta(days=RECENT_DAYS)).isoformat()
    return replies.table_row("voucher_brand_line", "orders", brand=replies.shown_name(fact["brand"]),
                             site=first_site(fact), months=months_of(days),
                             recent=sum(1 for day in days if day >= recent), last=max(days))


def checkout_open(fact, purchases):
    """Whether no order at that brand came on or after the checkout's day."""
    brand = replies.brand_key(fact["brand"])
    return not any(day >= fact["last"] for kept in purchases if replies.brand_key(kept["brand"]) == brand
                   for day in kept["orders"].values())


def brand_lines(data, today):
    """The brand lines that `sweep format` prints: each brand's orders per month, then each open checkout."""
    facts = aged(data, today)["facts"]
    purchases = [fact for fact in facts if fact["kind"] == PURCHASE and fact.get("orders")]
    checkouts = [fact for fact in facts if fact["kind"] == CHECKOUT and isinstance(fact.get("last"), str)
                 and checkout_open(fact, purchases)]
    return [order_line(fact, today) for fact in purchases] + [
        replies.table_row("voucher_brand_line", "checkout", brand=replies.shown_name(fact["brand"]),
                          site=first_site(fact), day=fact["last"]) for fact in checkouts]

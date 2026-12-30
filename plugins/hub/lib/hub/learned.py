"""What the date watch learned about the owner: the shops the owner uses, so a voucher is kept only for a brand the
owner orders from or left a checkout at, and short facts from each browser profile it finds on this computer.

    <state>/sweep/learned.json    version 1, a salt of its own and the facts. A fact holds a salted key, its source
                                  and kind, the brand ("" when none), its text, at most three sites, the day it was
                                  last seen, and the first and last day, the days and the devices when the record gave
                                  them. A purchase fact holds each order as a salted key with its day.
    <state>/sweep/forgotten.json  version 1, a salt of its own and each site the owner made hub forget, as a salted
                                  key with its day. hub learns nothing from such a site for 90 days.

Facts come from the messages a run reads, with the source messages, and from the found browser sources, with a source
such as chrome-default/browser_history. A fact or an order older than 90 days is dropped. Both files are 0600 and
sit in the sweep folder. Nothing here takes a lock: the reply watch calls it inside its own state lock, which is not
re-entrant.
"""
import datetime
import os
import secrets

from . import files, replies

FOLDER = "sweep"
LEARNED_NAME = "learned.json"
DAMAGED_NAME = "learned.damaged.json"
FORGOTTEN_NAME = "forgotten.json"
FORGOTTEN_DAMAGED_NAME = "forgotten.damaged.json"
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

def fact_key(salt, kind, brand, sites=(), text=""):
    """A fact's salted key: by its brand, else by its first site, else by its text."""
    if brand:
        return replies.salted(salt, kind, replies.brand_key(brand))
    if sites:
        return replies.salted(salt, kind, "site", sites[0])
    return replies.salted(salt, kind, "text", files.one_line(text).casefold())


def order_key(salt, brand, order):
    """An order's salted hash: its message's ref, or its day when the record gives no ref."""
    if order.get("ref"):
        return replies.salted(salt, "order", replies.brand_key(brand), order["ref"])
    return replies.salted(salt, "day", replies.brand_key(brand), order["day"])


def clean_sites(sites):
    shown = [replies.shown_site(site) for site in sites]
    return list(dict.fromkeys(site for site in shown if site != "(removed)"))[:SITES_LIMIT]


KEPT_IF_GIVEN = ("first", "last", "days", "devices", "for")
DEVICES = ("this computer", "synced")


def as_kept(salt, fact, run_day):
    """A record's fact as learned.json keeps it, with each ref salted at once."""
    brand, sites = files.one_line(fact.get("brand", "")), clean_sites(fact.get("sites", []))
    return {"key": fact_key(salt, fact["kind"], brand, sites, fact["text"]), "source": fact["source"],
            "kind": fact["kind"], "brand": brand, "text": files.one_line(fact["text"]), "sites": sites,
            "seen": run_day, "orders": {order_key(salt, brand, order): order["day"] for order in fact.get("orders", [])},
            **{name: fact[name] for name in KEPT_IF_GIVEN if name in fact}}


def joined(old, new):
    """The kept fact joined with a newer one of the same key. Text and brand stay, and the source, dates, days and
    devices move on."""
    days = [fact["first"] for fact in (old, new) if "first" in fact]
    lasts = [fact["last"] for fact in (old, new) if "last" in fact]
    devices = set(old.get("devices", [])) | set(new.get("devices", []))
    return dict(old, source=new["source"], seen=max(old["seen"], new["seen"]),
                sites=clean_sites(old.get("sites", []) + new["sites"]),
                orders=dict(old.get("orders", {}), **new["orders"]),
                **({"first": min(days)} if days else {}), **({"last": max(lasts)} if lasts else {}),
                **({"days": old.get("days", 0) + new.get("days", 0)} if "days" in old or "days" in new else {}),
                **({"devices": [device for device in DEVICES if device in devices]} if devices else {}),
                **({"for": new["for"]} if "for" in new else {}))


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


def of_source(fact, name, entry_ids=()):
    """Whether the fact came from this source: its whole source, the found source before the /, the kind after it,
    or the entry the found source belongs to, such as chrome for chrome-default."""
    found, _, kind = fact["source"].partition("/")
    return name in (fact["source"], found, kind) or bool(
        kind and name in entry_ids and found.startswith(name.replace("_", "-") + "-"))


def drop_source(data, name, entry_ids=()):
    return dict(data, facts=[fact for fact in data["facts"] if not of_source(fact, name, entry_ids)])


def drop_gone(data, found_names, present):
    """data without the facts of a found source that is gone, and without each fact whose sites the source no longer
    has a visit to. present is {found name: sites}. A fact of messages is never touched here."""
    def gone(fact):
        found, slash, _ = fact["source"].partition("/")
        if not slash:
            return False
        if found not in found_names:
            return True
        return bool(fact.get("sites")) and found in present and not any(
            same_site(site, known) for site in fact["sites"] for known in present[found])
    return dict(data, facts=[fact for fact in data["facts"] if not gone(fact)])


def load_order(facts):
    """The facts seen last first, then the ones seen on the most days."""
    return sorted(facts, key=lambda fact: (fact["seen"], fact.get("days", 0), fact["key"]), reverse=True)


def forget(data, key=None, site=None, source=None, entry_ids=()):
    """(data without the facts that match, how many went). Give one of key, site or source."""
    def matches(fact):
        if key is not None:
            return fact["key"] == key
        if site is not None:
            wanted = replies.shown_site(site)
            return any(known == wanted or known.endswith("." + wanted) for known in fact.get("sites", []))
        return of_source(fact, source, entry_ids)
    kept = [fact for fact in data["facts"] if not matches(fact)]
    return dict(data, facts=kept), len(data["facts"]) - len(kept)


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


# the forgotten sites

def forgotten_file():
    return os.path.join(files.state_path(FOLDER), FORGOTTEN_NAME)


def new_forgotten():
    return {"version": 1, "salt": secrets.token_hex(16), "sites": {}}


def is_forgotten_sound(data):
    return (isinstance(data, dict) and data.get("version") == 1 and set(data) == {"version", "salt", "sites"}
            and isinstance(data["salt"], str) and isinstance(data["sites"], dict)
            and all(isinstance(key, str) and isinstance(day, str) for key, day in data["sites"].items()))


def load_forgotten():
    """The forgotten sites. An unsound file is kept under another name and a new one starts."""
    try:
        data = files.read_json(forgotten_file())
    except ValueError:
        data = False
    if data is None:
        return new_forgotten()
    if is_forgotten_sound(data):
        return data
    os.replace(forgotten_file(), os.path.join(files.state_path(FOLDER), FORGOTTEN_DAMAGED_NAME))
    return new_forgotten()


def save_forgotten(data):
    os.makedirs(files.state_path(FOLDER), mode=0o700, exist_ok=True)
    files.write_json(forgotten_file(), data)
    os.chmod(forgotten_file(), 0o600)


def site_keys(salt, site):
    """The salted keys of a site and of each domain it sits under, so forgetting example.com also forgets
    shop.example.com."""
    parts = replies.shown_site(site).split(".")
    return [replies.salted(salt, "site", ".".join(parts[start:])) for start in range(len(parts) - 1)]


def forgotten_aged(data, today):
    oldest = oldest_day(today)
    return dict(data, sites={key: day for key, day in data["sites"].items() if day >= oldest})


def forget_site(data, site, today):
    data, keys = forgotten_aged(data, today), site_keys(data["salt"], site)
    return dict(data, sites=dict(data["sites"], **{keys[0]: today})) if keys else data


def is_forgotten(data, site, today):
    """Whether the owner made hub forget this site, or a domain it sits under, in the last 90 days."""
    oldest = oldest_day(today)
    return any(data["sites"].get(key, "") >= oldest for key in site_keys(data["salt"], site))

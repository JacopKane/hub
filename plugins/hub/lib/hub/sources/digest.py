"""The digest of what the found sources hold since the last run, as short data lines for the date watch.

A visit keeps only its site, its title and a mark for a cart, checkout or order page. Its path, query and fragment
never leave this file. A page on this computer or the local network, a sign-in page and a forgotten site are left
out. Each source gets an even share of the 8 KB, and a share one source does not use goes to the next.
"""
import functools
import ipaddress
import re
from urllib.parse import urlsplit

from .. import replies

BUDGET = 8 * 1024
TITLE_LIMIT = 80
WEB_SCHEMES = ("http", "https")
LOCAL_HOSTS = re.compile(r"(?:\A|\.)(?:localhost|local)\Z")


def words(*choices):
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(choices) + r")(?![a-z0-9])")


SIGN_IN = words(r"log[-_ ]?in", r"sign[-_ ]?in", r"sign[-_ ]?up", "account", "password", "passwd", "reset",
                "verify", "verification", "auth", "oauth", "2fa", "otp", "magic", "token", "session")
MARKS = (("order", words("confirmation", "thank-you", "thankyou", "success", "order-complete")),
         ("checkout", words("checkout", "payment", "pay")),
         ("cart", words("cart", "basket", "bag")))
SIX_DIGITS = re.compile(r"\d{6}")  # a code, an account or an order number, as the notes bridge holds back too
SEARCH_UNSAFE = re.compile(SIX_DIGITS.pattern + "|@")
DEVICE_WORDS = {(True, False): "this computer", (False, True): "synced", (True, True): "this computer and synced"}


def is_local(host):
    if LOCAL_HOSTS.search(host):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if address.version == 4:
        return address.is_private or address.is_loopback or address.is_link_local
    return address.is_loopback or address.is_link_local


@functools.lru_cache(maxsize=4096)
def web_site(scheme, netloc):
    """The site of an address with this scheme and host part, or None when it is not on the web or it is on this
    computer or the local network. Many pages share a host, so each host is checked once."""
    host = urlsplit(f"//{netloc}").hostname or ""
    if scheme.casefold() not in WEB_SCHEMES or not host or is_local(host):
        return None
    site = replies.shown_site(f"{scheme}://{netloc}")
    return None if site == "(removed)" else site


def clean_visit(url, title, forgotten=lambda site: False):
    """{"site", "title", "mark"} of a visit, or None to leave it out."""
    try:
        parts = urlsplit(url)
        site = web_site(parts.scheme, parts.netloc)
    except ValueError:
        return None
    path = parts.path.casefold()
    if site is None or SIGN_IN.search(path) or SIGN_IN.search((title or "").casefold()) or forgotten(site):
        return None
    mark = next((name for name, pattern in MARKS if pattern.search(path)), "")
    return {"site": site, "title": replies.shown_name(title or "", TITLE_LIMIT), "mark": mark}


def visit_groups(visits, forgotten=lambda site: False):
    """{(site, title, mark): {"visits", "days", "here", "synced"}} of the read pages, in one pass."""
    groups, forgotten_sites = {}, {}

    def is_forgotten(site):
        if site not in forgotten_sites:
            forgotten_sites[site] = forgotten(site)
        return forgotten_sites[site]
    for url, title, count, days, here, synced in visits:
        found = clean_visit(url, title, is_forgotten) if days else None
        if found is None:
            continue
        group = groups.setdefault((found["site"], found["title"], found["mark"]),
                                  {"visits": 0, "days": set(), "here": False, "synced": False})
        group["visits"] += count
        group["days"].update(days)
        group["here"] = group["here"] or here
        group["synced"] = group["synced"] or synced
    return groups


def visit_lines(groups):
    """One line per site, title and mark, the ones seen on the most days first, then the most visits."""
    ordered = sorted(groups.items(), key=lambda item: (-len(item[1]["days"]), -item[1]["visits"], item[0]))
    return [f'{site} | "{title}" | {group["visits"]} visits on {len(group["days"])} days | '
            f'{DEVICE_WORDS[group["here"], group["synced"]]} | {min(group["days"])} to {max(group["days"])}'
            + (f" | {mark}" if mark else "")
            for (site, title, mark), group in ordered]


def search_lines(searches):
    """One line per search term with no code or address in it, the most searched first."""
    groups = {}
    for raw, day in searches:
        term = replies.shown_name(raw, TITLE_LIMIT)
        if SEARCH_UNSAFE.search(raw) or SEARCH_UNSAFE.search(term):
            continue
        groups.setdefault(term, []).append(day)
    ordered = sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
    return [f'search | "{term}" | {len(days)} times | {min(days)} to {max(days)}' for term, days in ordered]


def digest(blocks, budget=BUDGET):
    """The blocks' lines joined, each block cut to its share of budget bytes, whole lines only."""
    kept, spare = [], 0
    for block in blocks:
        allowed, used = budget // max(len(blocks), 1) + spare, 0
        for line in block:
            size = len(line.encode("utf-8")) + 1
            if used + size > allowed:
                break
            kept.append(line)
            used += size
        spare = allowed - used
    return "\n".join(kept)

"""The browser profiles in use on this computer, from the entries of sources.json.

An entry names its reader, the kinds of data it gives and, for each system, where its file sits, with <profile> in
place of the profile folder. Each folder there that holds the file is a profile, and one whose file changed in the
last 90 days is in use. Each profile in use gets a source name such as chrome-default, which is also its folder in
the record. Nothing here opens a History file.
"""
import json
import os
import re
import sys

from .. import files, learned, replies

TEST_ENTRIES = "HUB_TEST_SOURCES"  # a test's own entries file
PROFILE = "<profile>"
NAME_LIMIT = 24
DAY = 24 * 60 * 60
ENV_NAME = re.compile(r"%([A-Za-z_][A-Za-z0-9_]*)%")


def entries():
    path = os.environ.get(TEST_ENTRIES) or os.path.join(files.PARTS_DIR, "sweep", "sources.json")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["entries"]


def system():
    return "macos" if sys.platform == "darwin" else "windows" if sys.platform == "win32" else "linux"


def expanded(pattern):
    """The pattern with ~ and each %NAME% filled in, or None when a %NAME% is not set."""
    names = ENV_NAME.findall(pattern)
    if any(not os.environ.get(name) for name in names):
        return None
    return os.path.expanduser(ENV_NAME.sub(lambda found: os.environ[found.group(1)], pattern))


def places(entry):
    """(profile, path) for each profile folder of the entry that holds its file, in name order."""
    path = expanded(entry.get("where", {}).get(system(), "") or "")
    if not path or PROFILE not in path:
        return []
    parent, after = path.split(PROFILE, 1)
    try:
        children = sorted(os.listdir(parent))
    except OSError:
        return []
    return [(child, os.path.join(parent, child, after.lstrip("/\\"))) for child in children
            if os.path.isfile(os.path.join(parent, child, after.lstrip("/\\")))]


def in_use(path, now):
    try:
        return os.stat(path).st_mtime >= now - learned.KEEP_DAYS * DAY
    except OSError:
        return False


def cut(name, limit=NAME_LIMIT):
    return name[:limit].rstrip("-")


def source_name(entry_id, profile, taken=()):
    """The profile's source name, such as chrome-default or chrome-profile-1, with -2, -3 when an earlier one took
    it."""
    base = cut(re.sub(r"[^a-z0-9]+", "-", f"{entry_id}-{profile}".casefold()).strip("-"))
    name, number = base, 1
    while name in taken:
        number += 1
        name = cut(base, NAME_LIMIT - len(f"-{number}")) + f"-{number}"
    return name


def named(found_entries):
    """Every profile of every entry with its source name, used or not, so a name stays the same when another
    profile stops being used."""
    sources = []
    for entry in found_entries:
        for profile, path in places(entry):
            name = source_name(entry["id"], profile, {source["name"] for source in sources})
            if replies.NAME.match(name):
                sources.append({"name": name, "entry": entry["id"], "reader": entry["reader"],
                                "gives": list(entry.get("gives", [])), "path": path, "profile": profile})
    return sources


def is_off(off, name, entry_id, kind=None):
    """Whether the owner turned off this source as a whole or, when kind is given, that kind of data in it."""
    return name in off or entry_id in off or kind is not None and (kind in off or f"{name}/{kind}" in off)


def read_kinds(source, off=()):
    """The kinds hub reads from the source now that are not off."""
    return [kind for kind in source["gives"]
            if kind in replies.READ_KINDS and not is_off(off, source["name"], source["entry"], kind)]


def is_source_off(off, source):
    return is_off(off, source["name"], source["entry"]) or not read_kinds(source, off)


def found(now, off=()):
    """Each profile in use whose source is not off, by name."""
    return sorted((source for source in named(entries()) if in_use(source["path"], now)
                   and not is_source_off(off, source)), key=lambda source: source["name"])


def valid_names(found_sources):
    """The names the owner can turn off: each found source, each entry, each kind and each source's kind."""
    every = entries()
    return set([source["name"] for source in found_sources] + [entry["id"] for entry in every]
               + [kind for entry in every for kind in entry.get("gives", [])]
               + [f"{source['name']}/{kind}" for source in found_sources for kind in source["gives"]])
